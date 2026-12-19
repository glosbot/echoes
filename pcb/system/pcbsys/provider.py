"""Fab / parts-supplier configuration: `pcb/system/fab_rules/parts_source.json`.

pcbsys names no fabrication house and no parts supplier. Everything that depends on one is configuration:

- the fabrication profile (capability numbers, DRC rule file): `fab_rules/profiles.json` + `*.kicad_dru`;
- the parts source (this module): the public part-data endpoint, how to read its JSON, the part-number format, which
  values mean "assemblable" / "basic", and the option of the optional library converter that takes a part number.

A missing file or a missing key is a ProviderError that says what to write and where; there is no built-in default
endpoint and no fallback. `pcb/docs/your-own-fab-and-supplier.md` walks through the set-up.
"""

import os
import re

from .util import SYS_REL, load_json, repo_root

CONFIG_REL = SYS_REL + "/fab_rules/parts_source.json"
ENDPOINT_ENV = "ECHOES_FAB_PARTS_ENDPOINT"
DOC = "pcb/docs/your-own-fab-and-supplier.md"
FIELDS = ("supplier_pn", "mpn", "manufacturer", "package", "library_type", "stock", "status", "assembly_process",
          "datasheet")


class ProviderError(RuntimeError):
    """The fab / parts-supplier configuration is missing or incomplete (the message says what to do)."""


def config_path(root=None):
    return (root or repo_root()) / CONFIG_REL


def load(root=None):
    p = config_path(root)
    if not p.is_file():
        raise ProviderError("parts-source configuration missing: %s. Copy it from a fresh checkout and fill it in for "
                            "your supplier (%s)." % (p, DOC))
    cfg = load_json(p)
    if cfg.get("schema_id") != "echoes.pcb.parts_source":
        raise ProviderError("%s: schema_id is not echoes.pcb.parts_source" % p)
    try:
        pd = cfg["part_data"]
        resp = pd["response"]
        missing = [k for k in FIELDS if not isinstance(resp["fields"].get(k), str)]
        if missing:
            raise ProviderError("%s: part_data.response.fields lacks %s (%s)" % (p, missing, DOC))
        resp["success"]["field"], resp["success"]["equals"], resp["record"]
        pd["assemblable"]["status"], pd["assemblable"]["assembly_process"], pd["basic_library_types"]
        re.compile(cfg["supplier_pn_pattern"])
        cfg["library_importer"]["id_argument"]
    except (KeyError, TypeError) as exc:
        raise ProviderError("%s is incomplete: %s: %s (%s)" % (p, type(exc).__name__, exc, DOC))
    except re.error as exc:
        raise ProviderError("%s: supplier_pn_pattern is not a regular expression: %s" % (p, exc))
    return cfg


def supplier_pn_re(root=None):
    return re.compile(load(root)["supplier_pn_pattern"])


def parts_endpoint(root=None):
    """The part-detail URL template (one %s). ECHOES_FAB_PARTS_ENDPOINT wins over the configuration file."""
    url = os.environ.get(ENDPOINT_ENV) or load(root)["part_data"]["endpoint"]
    if not url:
        raise ProviderError(
            "no parts-supplier endpoint is configured, so no part data can be fetched.\n"
            "  What to do: put your supplier's public, read-only part-detail GET URL (one %%s for the part number)\n"
            "  in %s -> part_data.endpoint, or set the environment variable %s for this run,\n"
            "  and describe the supplier's JSON in part_data.response. Example of the URL shape:\n"
            "    https://parts.example.invalid/detail?code=%%s\n"
            "  Read the supplier's terms of use first. Without a snapshot gate G2 stays BLOCKED; nothing is assumed.\n"
            "  Guide: %s" % (CONFIG_REL, ENDPOINT_ENV, DOC))
    if url.count("%s") != 1:
        raise ProviderError("the parts endpoint %r must contain exactly one %%s (the part number)" % url)
    return url


def importer_id_argument(root=None):
    """The option of the optional library converter that takes a part number (one %s)."""
    arg = load(root)["library_importer"]["id_argument"]
    if not arg:
        raise ProviderError(
            "the library converter is not configured.\n"
            "  `lib-import` drives the third-party tool easyeda2kicad, which serves ONE supplier ecosystem.\n"
            "  What to do: write that tool's command-line option taking the part number (one %%s, see its --help)\n"
            "  in %s -> library_importer.id_argument. With another supplier, add the symbol / footprint / 3D model\n"
            "  to your library by hand or with that supplier's own tool.\n"
            "  Guide: %s" % (CONFIG_REL, DOC))
    if arg.count("%s") != 1:
        raise ProviderError("library_importer.id_argument %r must contain exactly one %%s" % arg)
    return arg
