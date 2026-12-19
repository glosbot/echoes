"""echoes_families - find family models, load them, cache their schemas.

A *families root* is a folder of families; a family is a folder with
``01_components/`` and ``02_models/``; every ``02_models/<id>_model.py`` is a model whose
id is the filename minus ``_model.py``. Family code imports its helpers by bare module
name, so the family's folders and the driver's ``ops`` folder are put on ``sys.path``
(flat), and the family's already-imported modules are reloaded when a source file under
them changed (Fusion caches Python aggressively; without this edits silently do not run).

This module has no Fusion dependency at import time, so it is testable offline and
shared by the HTTP server, the add-in palette and the CLI.
"""

import ast
import importlib
import inspect
import os
import re
import sys

_ID_RE = re.compile(r"^[A-Za-z0-9_]+$")
#: Request keys that are transport / control flags, never model parameters.
CONTROL_KEYS = ("model_id", "wait", "timeout", "clear_before_gen")


class ApiError(Exception):
    """An error with an HTTP status; raised by validation and inside jobs."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def _family_models(root, family):
    """Model ids defined by ``<root>/<family>/02_models/*_model.py`` -> [(id, path)]."""
    models_dir = os.path.join(root, family, "02_models")
    if not os.path.isdir(models_dir):
        return []
    out = []
    for fname in sorted(os.listdir(models_dir)):
        if not fname.endswith("_model.py") or fname.startswith("_") or fname == "base_model.py":
            continue
        out.append((fname[:-len("_model.py")], os.path.join(models_dir, fname)))
    return out


def normalize_libraries(libraries):
    """Clean the ``libraries`` config value -> [{"root": abs path, "families": [names]}].

    A library is a families root of which only the listed families are shown. Libraries
    live in the machine's config.json, never in the repository, so the names of a
    person's own designs stay on their machine.
    """
    out, seen = [], set()
    for lib in libraries or []:
        if not isinstance(lib, dict) or not isinstance(lib.get("root"), str) or not lib["root"]:
            continue
        root = os.path.abspath(lib["root"])
        key = os.path.normcase(root)
        if key in seen:
            continue
        seen.add(key)
        names = [n for n in (lib.get("families") or []) if isinstance(n, str) and n]
        out.append({"root": root, "families": sorted(set(names), key=str.lower)})
    return out


def discover_models(families_roots, libraries=None, shadowed=None):
    """Every model the driver offers -> [{id, family, root, path, source}].

    ``families_roots`` are shown whole (source "builtin"); each library contributes only
    its selected families (source "library"). A model id may be offered once: the first
    definition wins, and every later one is appended to ``shadowed`` (when given) so the
    caller can report it instead of dropping it silently.
    """
    models, seen = [], {}
    sources = [(root, None, "builtin") for root in families_roots or []]
    sources += [(lib["root"], set(lib["families"]), "library")
                for lib in normalize_libraries(libraries)]
    for root, allowed, source in sources:
        if not root or not os.path.isdir(root):
            continue
        for family in sorted(os.listdir(root)):
            if allowed is not None and family not in allowed:
                continue
            for mid, path in _family_models(root, family):
                entry = {"id": mid, "family": family, "root": root, "path": path,
                         "source": source}
                if mid in seen:
                    if shadowed is not None and _real(path) != _real(seen[mid]["path"]):
                        shadowed.append(dict(entry, shadowed_by=seen[mid]["path"]))
                    continue
                seen[mid] = entry
                models.append(entry)
    return models


def scan_library(folder):
    """What a folder offers as a library -> {"root", "families": [{"name", "models"}]}.

    ``folder`` is either a folder of families or one family folder (it has
    ``02_models/`` itself); in the second case the root is its parent.
    """
    folder = os.path.abspath(folder)
    if not os.path.isdir(folder):
        raise ApiError(400, "not a folder: %s" % folder)
    if os.path.isdir(os.path.join(folder, "02_models")):
        root, names = os.path.dirname(folder), [os.path.basename(folder)]
    else:
        root, names = folder, sorted(os.listdir(folder), key=str.lower)
    families = []
    for name in names:
        ids = [mid for mid, _path in _family_models(root, name)]
        if ids:
            families.append({"name": name, "models": ids})
    return {"root": root, "families": families}


#: Model files declare that the generic Generate cannot build them with a module-level string
#: literal ``GENERATE_UNSUPPORTED = "<why, and what to run instead>"``. This is the ONE rule:
#: the generate preflight, the panel's design list, /api/models and `echoes models` all read it
#: through generate_unsupported() below.
GENERATE_UNSUPPORTED = "GENERATE_UNSUPPORTED"
#: Optional one-line text the panel shows for a design built by its family's own payload.
PANEL_BUILD_NOTE = "PANEL_BUILD_NOTE"
_CONSTANTS_CACHE = {}         # real path -> ((mtime_ns, size), {name: str})


def model_constants(path):
    """Module-level string-literal constants of a model file that the driver reads without
    importing it -> {name: text} for GENERATE_UNSUPPORTED and PANEL_BUILD_NOTE.

    Read with ``ast`` (cached until the file changes), never by importing: listing designs must
    be cheap and must not run family code (the HTTP thread may not touch Fusion, and some
    families import heavy modules). It stays truthful because the values must be string
    literals: anything else assigned to those names raises ApiError(500), and the generate
    preflight checks that the imported module agrees (see DriverServer._generate_preflight)."""
    try:
        st = os.stat(path)
    except OSError as exc:
        raise ApiError(500, "cannot read model file %s: %s" % (path, exc))
    key, stamp = _real(path), (st.st_mtime_ns, st.st_size)
    cached = _CONSTANTS_CACHE.get(key)
    if cached and cached[0] == stamp:
        return dict(cached[1])
    try:
        with open(path, "r", encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=path)
    except (OSError, SyntaxError, ValueError) as exc:
        raise ApiError(500, "cannot parse model file %s: %s" % (path, exc))
    found = {}
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else \
            [node.target] if isinstance(node, ast.AnnAssign) and node.value is not None else []
        for name in (GENERATE_UNSUPPORTED, PANEL_BUILD_NOTE):
            if not any(isinstance(t, ast.Name) and t.id == name for t in targets):
                continue
            value = node.value
            if not (isinstance(value, ast.Constant) and isinstance(value.value, str)):
                raise ApiError(500, "%s in %s must be a plain string literal (the driver reads it "
                                    "without importing the model)" % (name, path))
            if value.value.strip():
                found[name] = value.value.strip()
            else:
                found.pop(name, None)
    _CONSTANTS_CACHE[key] = (stamp, found)
    return dict(found)


def generate_unsupported(path):
    """The model file's ``GENERATE_UNSUPPORTED`` reason, or None when Generate can build it."""
    return model_constants(path).get(GENERATE_UNSUPPORTED)


def verify_payload(family_dir):
    """THE rule for a family's own build-and-check payload (`echoes verify <family>` and the
    panel's Build use it): ``05_tests/verify_<family>.py``, or the single ``05_tests/verify_*.py``
    when the file is named after the model id instead -> path or None."""
    tests = os.path.join(family_dir, "05_tests")
    exact = os.path.join(tests, "verify_%s.py" % os.path.basename(os.path.normpath(family_dir)))
    if os.path.isfile(exact):
        return exact
    if os.path.isdir(tests):
        found = sorted(f for f in os.listdir(tests) if f.startswith("verify_") and f.endswith(".py"))
        if len(found) == 1:
            return os.path.join(tests, found[0])
    return None


def payload_header(path, defines=None):
    """The globals prepended to a verify payload, as text: ECHOES_FAMILY_DIR (the family folder)
    plus ``defines``. `echoes verify` and the panel's Build send the same header."""
    values = {"ECHOES_FAMILY_DIR": os.path.dirname(os.path.dirname(os.path.abspath(path)))}
    values.update(defines or {})
    return "".join("%s = %r\n" % (k, v) for k, v in values.items())


def _real(path):
    return os.path.normcase(os.path.realpath(path))


def _is_under(path, directories):
    p = _real(path)
    return any(p == _real(d) or p.startswith(_real(d) + os.sep) for d in directories)


def _import_names(path):
    """Top-level module names a source file imports (used to order reloads)."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=path)
    except (OSError, SyntaxError, ValueError):
        return set()
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module.split(".")[0])
    return names


class EchoesParams:
    """Parameter object handed to ``build_artifact``.

    Starts from the schema defaults, then applies overrides. Only keys the schema
    declares are accepted; anything else is collected in ``unknown_keys`` so the caller
    can report it instead of silently setting arbitrary attributes.
    """

    def __init__(self, schema, model_id, overrides=None):
        self.model_id = model_id
        known = set()
        for comp in schema.get("components", []):
            enable_key = comp.get("param_key_enable", "enable_%s" % comp.get("id"))
            known.add(enable_key)
            setattr(self, enable_key, comp.get("enabled_by_default", True))
            for param in comp.get("params", []):
                if "key" in param and "default" in param:
                    known.add(param["key"])
                    setattr(self, param["key"], param["default"])
        self.unknown_keys = []
        for key, value in (overrides or {}).items():
            if key in CONTROL_KEYS:
                continue
            if key in known:
                setattr(self, key, value)
            else:
                self.unknown_keys.append(key)

    def to_dict(self):
        return {k: v for k, v in vars(self).items() if k != "unknown_keys"}


class Families:
    """Model lookup, module (re)loading and a schema cache keyed on file mtimes."""

    def __init__(self, families_roots, ops_dir, libraries=None, extra_paths=None):
        self.families_roots = [r for r in (families_roots or []) if r]
        self.ops_dir = ops_dir
        self.libraries = normalize_libraries(libraries)
        #: Extra folders of shared helper modules that families import by bare name.
        self.extra_paths = [p for p in (extra_paths or []) if isinstance(p, str) and p]
        self._signature = {}        # model_id -> signature the loaded modules correspond to
        self._schemas = {}          # model_id -> (signature, schema)

    # -- lookup
    def models(self):
        return discover_models(self.families_roots, self.libraries)

    def shadowed(self):
        """Models hidden because an earlier source already defines the same id."""
        out = []
        discover_models(self.families_roots, self.libraries, out)
        return out

    def set_libraries(self, libraries):
        self.libraries = normalize_libraries(libraries)
        self._signature.clear()
        self._schemas.clear()

    def find(self, model_id):
        if not isinstance(model_id, str) or not _ID_RE.match(model_id):
            raise ApiError(400, "invalid model_id %r (letters, digits and _ only)" % (model_id,))
        found = self.models()
        for entry in found:
            if entry["id"] == model_id:
                return entry
        raise ApiError(404, "unknown model_id %r (found: %s)"
                       % (model_id, ", ".join(m["id"] for m in found) or "none"))

    def family_dirs(self, entry):
        base = os.path.join(entry["root"], entry["family"])
        return [os.path.join(base, "01_components"), os.path.join(base, "02_models")]

    def _scope(self, entry):
        dirs = [d for d in self.family_dirs(entry) if os.path.isdir(d)]
        dirs += [p for p in self.extra_paths if os.path.isdir(p) and p not in dirs]
        if self.ops_dir and os.path.isdir(self.ops_dir):
            dirs.append(self.ops_dir)
        return dirs

    def signature(self, entry):
        """Cheap fingerprint of every source file the family and ops layer consist of."""
        sig = []
        for d in self._scope(entry):
            for name in sorted(os.listdir(d)):
                if name.endswith((".pyc", ".pyo")) or name == "__pycache__":
                    continue
                try:
                    st = os.stat(os.path.join(d, name))
                except OSError:
                    continue
                sig.append((d, name, st.st_mtime_ns, st.st_size))
        return tuple(sig)

    # -- loading
    def activate(self, entry):
        """Put ops + the family's folders at the front of sys.path (flat imports) and drop
        same-named modules cached from a different family so imports resolve here."""
        scope = self._scope(entry)
        for d in reversed(scope):
            if d in sys.path:
                sys.path.remove(d)
            sys.path.insert(0, d)
        for d in self.family_dirs(entry):
            if not os.path.isdir(d):
                continue
            for fname in os.listdir(d):
                if fname.endswith(".py"):
                    mod = sys.modules.get(fname[:-3])
                    f = getattr(mod, "__file__", None) if mod else None
                    if f and not _is_under(f, scope):
                        del sys.modules[fname[:-3]]

    def _reload_modules(self, entry):
        """Reload every imported module under ops + this family, dependencies first."""
        scope = self._scope(entry)
        comp_dir = self.family_dirs(entry)[0]
        loaded = {}
        for name, mod in list(sys.modules.items()):
            f = getattr(mod, "__file__", None)
            if f and f.endswith(".py") and _is_under(f, scope):
                loaded[name] = mod
        deps = {n: (_import_names(m.__file__) & set(loaded)) - {n} for n, m in loaded.items()}

        def category(n):
            f = loaded[n].__file__
            return 0 if self.ops_dir and _is_under(f, [self.ops_dir]) else \
                1 if _is_under(f, [comp_dir]) else 2

        order, seen = [], set()

        def visit(n):
            if n in seen:
                return
            seen.add(n)
            for d in sorted(deps[n]):
                visit(d)
            order.append(n)

        for n in sorted(loaded, key=lambda k: (category(k), k)):
            visit(n)
        for n in order:
            importlib.reload(loaded[n])
        return order

    def prepare(self, model_id):
        """Resolve the model, fix sys.path and reload modules only if a file changed since
        the last call. Returns (entry, signature, reloaded: bool)."""
        entry = self.find(model_id)
        self.activate(entry)
        sig = self.signature(entry)
        reloaded = self._signature.get(model_id) != sig
        if reloaded:
            self._reload_modules(entry)
            self._signature[model_id] = sig
            self._schemas.pop(model_id, None)
        return entry, sig, reloaded

    def load_model(self, model_id):
        """-> (entry, module, model_class)."""
        entry, _sig, _reloaded = self.prepare(model_id)
        mod = importlib.import_module("%s_model" % model_id)
        import base_model
        cls = None
        for _name, obj in inspect.getmembers(mod, inspect.isclass):
            if issubclass(obj, base_model.BaseModel) and obj is not base_model.BaseModel:
                if obj.__module__ == mod.__name__:
                    cls = obj
                    break
                cls = cls or obj
        return entry, mod, cls

    def schema(self, model_id):
        """The model's ``get_model_schema()``, cached until a source file changes."""
        entry, sig, _reloaded = self.prepare(model_id)
        cached = self._schemas.get(model_id)
        if cached and cached[0] == sig:
            return cached[1]
        _entry, mod, cls = self.load_model(model_id)
        if cls is not None and hasattr(cls, "get_model_schema"):
            schema = cls.get_model_schema()
        elif hasattr(mod, "get_model_schema"):
            schema = mod.get_model_schema()
        else:
            raise ApiError(500, "model %r defines no get_model_schema()" % model_id)
        self._schemas[model_id] = (sig, schema)
        return schema

    def make_params(self, model_id, overrides=None):
        return EchoesParams(self.schema(model_id), model_id, overrides)
