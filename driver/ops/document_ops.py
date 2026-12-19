"""DocumentOps - own, find, create and (explicitly) close a scratch Fusion document.

WHY THIS MODULE EXISTS
----------------------
Every unattended design run needs a document it OWNS, so an automated job can never
touch a user's design: the run tags the root component of a throw-away design document
with an attribute (`<group>/owner == <token>`) and every job refuses to run unless it
finds that document. Fusion keeps attributes in saved files, so a document that has been
saved is never driver-owned: once the user saves a scratch document it is theirs. The
behaviour is family-agnostic, so it lives in the Fusion-side ops layer next to
`design_ops` / `component_ops`, where the server and any payload can `import document_ops`
by bare name.

WHY `adsk` IS IMPORTED LAZILY
-----------------------------
The functions below are pure logic over an `app` object; only the enum VALUES need the
Fusion runtime. Importing `adsk` inside the functions that need it keeps the module
importable in a plain Python process, which is what makes the fake-app unit tests (and
any offline dispatch test of the server) possible at all. Do not lift the imports to
module level.

WHAT THIS MODULE NEVER DOES
---------------------------
It never clears a design, never touches a document it does not own, and never closes
anything on its own. `close_owned_document` exists for an EXPLICIT operator action
(the CLI `--close`, or a proof job closing a document that same job created). Nothing
in the automated path may call it: the human closes Fusion windows when the human
wants to.
"""

import time

#: Default attribute group. Families may pass their own group; the group is a
#: parameter everywhere, never assumed.
DEFAULT_GROUP = "echoes"
#: Attribute keys on the root component of an owned document.
OWNER_ATTR = "owner"
CREATED_ATTR = "created"
NAME_ATTR = "name"
#: The driver's own mark. `ensure_owned_document` writes `<DRIVER_GROUP>/<DRIVER_MARK> = <group>`
#: next to the owner attribute. An attribute called "owner" is a common name that another
#: add-in may use for its own purposes, so on its own it proves nothing: a document counts
#: as driver-created only when this mark is present and names the group of its owner attribute.
DRIVER_GROUP = "echoes_driver"
DRIVER_MARK = "created_by_driver"

#: Why a client-side guard may carry its own copy of the finder.
FIND_OWNED_NOTE = """\
A client that prepends a document guard to every job it submits may inline a copy of
the `find_owned` algorithm instead of importing this module: the guard is the one thing
standing between an automated job and a user's design, and it should not depend on
whichever copy of this module Fusion has cached in `sys.modules`. If you keep such a
copy, it must apply the same rule as `find_owned` and `activate_owned` below: an UNSAVED
document (`saved_reason` is None: isSaved is exactly False and there is no dataFile; an
unreadable value counts as saved), the owner attribute AND the driver mark naming the
same group, exactly one matching document, and the active design re-checked after
activate() before anything is changed.
"""


class DocumentOwnershipError(RuntimeError):
    """Raised when an operation is asked to act on a document nobody owns.

    A distinct type so callers can tell "you asked me to close a document that is not
    yours" apart from a Fusion API failure and never retry it blindly.
    """


def _utc_now():
    """UTC ISO-8601 with an explicit Z, so `created` attributes are comparable
    without a timezone guess."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _design_type_enum(design_type):
    """Map the public string to the Fusion enum. Unknown values raise instead of
    silently defaulting: a run that asked for a design type it cannot get must stop."""
    import adsk.fusion
    key = str(design_type).lower()
    if key == "parametric":
        return adsk.fusion.DesignTypes.ParametricDesignType
    if key == "direct":
        return adsk.fusion.DesignTypes.DirectDesignType
    raise DocumentOwnershipError("unknown design_type %r (expected 'parametric' or "
                                 "'direct')" % (design_type,))


def _design_type_name(value):
    """Enum -> the public string. An unrecognised value is returned as `str(value)`
    rather than guessed, so a future Fusion enum shows up in the row instead of being
    mislabelled 'direct'."""
    import adsk.fusion
    if value == adsk.fusion.DesignTypes.ParametricDesignType:
        return "parametric"
    if value == adsk.fusion.DesignTypes.DirectDesignType:
        return "direct"
    return str(value)


def find_owned(app, group, token):
    """Return (document, design, skipped) for the ONE open document the driver created
    with `<group>/owner == token`, else (None, None, skipped).

    Ownership is decided by `_owner_of` and by nothing else: the owner attribute counts
    only together with the driver's own mark naming the same group. A document that
    carries `<group>/owner == token` WITHOUT a matching mark is a foreign document; it is
    never returned, and it is named in `skipped` so the caller can say why.

    A document whose products cannot be read (a drawing, a document mid-close, an API
    hiccup) is RECORDED in `skipped` and stepped over - one unreadable document must
    never hide the owned one.

    Raises DocumentOwnershipError when the token is empty or when MORE THAN ONE open
    document matches: with two candidates nobody can say which one the caller means, and
    activating or closing a guess is exactly what this module exists to prevent.

    See FIND_OWNED_NOTE.
    """
    import adsk.fusion
    if not isinstance(group, str) or not group or not isinstance(token, str) or not token:
        raise DocumentOwnershipError("a non-empty group and token are required to look up "
                                     "an owned document (got group=%r, token=%r)"
                                     % (group, token))
    docs = app.documents
    _skipped = []
    _found = []
    for _i in range(docs.count):
        _d = docs.item(_i)
        try:
            _prod = _d.products.itemByProductType("DesignProductType")
            _des = adsk.fusion.Design.cast(_prod)
            if _des is None:
                continue
            _g, _t, _c = _owner_of(_des)
            if _g == group and _t == token:
                _found.append((_d, _des))
                continue
            if _marked_owner(_des)[:2] == (group, token):
                _skipped.append("document %r carries the driver's marks for %s/%s == %s but %s; "
                                "a saved document belongs to the user and was left alone"
                                % (_safe_name(_d), group, OWNER_ATTR, token,
                                   saved_reason(_parent_document(_des))))
                continue
            _attr = _des.rootComponent.attributes.itemByName(group, OWNER_ATTR)
            if _attr is not None and _attr.value == token:
                _skipped.append("document %r carries %s/%s == %s but not the driver mark "
                                "%s/%s == %s; it is not driver-owned and was left alone"
                                % (_safe_name(_d), group, OWNER_ATTR, token,
                                   DRIVER_GROUP, DRIVER_MARK, group))
        except Exception as _e:
            _skipped.append(str(_e))
            continue
    if len(_found) > 1:
        raise DocumentOwnershipError(
            "%d open documents carry %s/%s == %s with the driver mark (%s); refusing to pick "
            "one. Close the duplicates by hand and repeat the request."
            % (len(_found), group, OWNER_ATTR, token,
               ", ".join(repr(_safe_name(_d)) for _d, _des in _found)))
    if _found:
        return _found[0][0], _found[0][1], _skipped
    return None, None, _skipped


def activate_owned(app, doc, group, token):
    """Activate `doc` and PROVE the active document is the driver-owned `<group>/<token>`.

    `Document.activate()` returns False when Fusion refuses (a modal command is running,
    the document is closing), and then the user's document stays active. Everything that
    follows an ensure builds into `app.activeProduct`, so a failed activation that is
    reported as success turns the next build loose on the user's design. This function
    therefore checks three things and raises DocumentOwnershipError unless all hold:
    activate() returned true, the active document is `doc`, and the active design itself
    carries the mark, the group and the token. A saved document is refused BEFORE
    activate() is called (see `_owner_of`), so it is never even brought to the front.
    """
    try:
        before = _owner_of(_cast_design(doc))[:2]
    except Exception as exc:
        raise DocumentOwnershipError("could not read the ownership of %r: %s. Nothing was "
                                     "activated." % (_safe_name(doc), exc))
    if before != (group, token):
        raise DocumentOwnershipError(
            "refusing to activate %r: it is not an unsaved driver-owned document with "
            "%s/%s == %s%s. Nothing was activated or changed."
            % (_safe_name(doc), group, OWNER_ATTR, token, _saved_note(doc)))
    ok = doc.activate()
    if not ok:
        raise DocumentOwnershipError(
            "Fusion did not activate the driver-owned document %r (activate() returned %r). "
            "Nothing was built or changed; finish or cancel the running Fusion command and "
            "repeat the request." % (_safe_name(doc), ok))
    try:
        active = app.activeDocument
    except Exception as exc:
        raise DocumentOwnershipError("could not read the active document after activating "
                                     "%r: %s" % (_safe_name(doc), exc))
    active_design = _cast_design(active) if active is not None else None
    owner = _owner_of(active_design)[:2] if active_design is not None else (None, None)
    if not _same_document(doc, active) or owner != (group, token):
        raise DocumentOwnershipError(
            "after activate() the active document is %r, not the driver-owned %r "
            "(%s/%s == %s). Nothing was built or changed."
            % (_safe_name(active) if active is not None else None, _safe_name(doc),
               group, OWNER_ATTR, token))
    return True


def require_owned_active(app, group=None, token=None):
    """Return (design, group, token) of the ACTIVE document, which must be driver-owned.

    For payloads that are about to build: call it right before the first mutation. With
    `group` / `token` given, the active document must be that very one. Raises
    DocumentOwnershipError otherwise - there is no override.
    """
    import adsk.fusion
    design = adsk.fusion.Design.cast(app.activeProduct)
    if design is None:
        raise DocumentOwnershipError("no active Fusion design; nothing was changed")
    got_group, got_token, _created = _owner_of(design)
    if got_token is None:
        raise DocumentOwnershipError("the active document was not created by the driver "
                                     "(no driver mark with a matching owner attribute on an "
                                     "unsaved document)%s; nothing was changed"
                                     % _saved_note(_parent_document(design)))
    if (group is not None and got_group != group) or (token is not None and got_token != token):
        raise DocumentOwnershipError(
            "the active document is driver-owned as %s/%s, not the requested %s/%s; nothing "
            "was changed" % (got_group, got_token, group, token))
    return design, got_group, got_token


def list_documents(app):
    """One row per open document that has a design product.

    Row: {index, name, is_active, design_type, owner_group, owner_token, created}.
    The owner fields are None for an untagged document. The owner attribute is looked
    up by SCANNING the attributes the root exposes rather than by asking for a known
    group, so a document owned by another family is listed with ITS group
    instead of being reported as untagged.
    """
    try:
        active = app.activeDocument
    except Exception:
        active = None
    rows = []
    docs = app.documents
    for i in range(docs.count):
        doc = docs.item(i)
        try:
            design = _cast_design(doc)
            if design is None:
                continue
            owner_group, owner_token, created = _owner_of(design)
            rows.append({"index": i,
                         "name": doc.name,
                         "is_active": _same_document(doc, active),
                         "design_type": _design_type_name(design.designType),
                         "owner_group": owner_group,
                         "owner_token": owner_token,
                         "created": created})
        except Exception as exc:
            rows.append({"index": i, "name": _safe_name(doc), "is_active": False,
                         "design_type": "unreadable: %s" % (exc,),
                         "owner_group": None, "owner_token": None, "created": None})
    return rows


def _cast_design(doc):
    """The design product of a document, or None when it has none (a drawing)."""
    import adsk.fusion
    return adsk.fusion.Design.cast(doc.products.itemByProductType("DesignProductType"))


def _safe_name(doc):
    try:
        return doc.name
    except Exception:
        return "<unreadable>"


def _same_document(doc, other):
    """Identity test that survives Fusion's proxy objects: `is` first, `==` second, and
    a failure of either counts as 'not the same' rather than propagating."""
    if other is None:
        return False
    try:
        if doc is other:
            return True
        return bool(doc == other)
    except Exception:
        return False


def saved_reason(doc):
    """None when ``doc`` is provably an UNSAVED document; else why it counts as saved.

    Fusion keeps attributes in a saved file, so a scratch document the user saved as their
    own design still carries the driver's marks when it is reopened. A saved document is
    therefore never driver scratch. Fail closed: when ``isSaved`` or ``dataFile`` cannot be
    read, or ``isSaved`` is not exactly False, the document counts as saved."""
    if doc is None:
        return "its document cannot be read"
    try:
        is_saved = doc.isSaved
    except Exception as exc:
        return "isSaved cannot be read (%s)" % (exc,)
    if is_saved is not False:
        return "it has been saved (isSaved=%r)" % (is_saved,)
    try:
        data_file = doc.dataFile
    except Exception as exc:
        return "dataFile cannot be read (%s)" % (exc,)
    if data_file is not None:
        return "it has a saved data file"
    return None


def _saved_note(doc):
    """'' or a clause naming why ``doc`` counts as saved, for refusal messages."""
    reason = saved_reason(doc)
    return "" if reason is None else " (%s; a saved document belongs to the user)" % reason


def _parent_document(design):
    try:
        return design.parentDocument
    except Exception:
        return None


def _owner_of(design):
    """(group, token, created) of a document the DRIVER created; (None, None, None) otherwise.

    This is the ONE ownership test. A document that has been saved (see `saved_reason`)
    is never driver-owned, whatever attributes it carries: once the user saves a scratch
    document it is theirs. Otherwise the owner attribute may live in any group (families
    pass their own), so the group is read from the driver's own mark and the owner is
    looked up in exactly that group. An "owner" attribute written by something else never
    makes a document driver-owned, and neither does a mark without an owner or an owner
    whose value is not a non-empty string."""
    if saved_reason(_parent_document(design)) is not None:
        return None, None, None
    return _marked_owner(design)


def _marked_owner(design):
    """The attribute half of `_owner_of` (driver mark + owner attribute), ignoring saved
    state. Only for explaining a refusal; never use it to grant ownership."""
    attrs = design.rootComponent.attributes
    mark = attrs.itemByName(DRIVER_GROUP, DRIVER_MARK)
    if mark is None:
        return None, None, None
    group = mark.value
    if not isinstance(group, str) or not group:
        return None, None, None
    attr = attrs.itemByName(group, OWNER_ATTR)
    if attr is None or not isinstance(attr.value, str) or not attr.value:
        return None, None, None
    created = None
    stamp = attrs.itemByName(group, CREATED_ATTR)
    if stamp is not None:
        created = stamp.value
    return group, attr.value, created


def ensure_owned_document(app, group, token, name, design_type="parametric"):
    """Return the document carrying `<group>/owner == token`, creating it if needed.

    Idempotent on purpose: calling it twice with the same token must NOT open a second
    window (keep the Fusion window list clean). The existing document is activated
    and reported with `created: False`; only when no open document carries the token is
    a new one added, tagged and activated.

    Never clears, never renames and never activates anything else: the only document
    this function touches is the one it found or the one it just created.

    Returns {created, token, name, group, docs_before, docs_after, activated,
    design_type, rename_note, skipped_documents}. `name` is the document's ACTUAL name -
    Fusion refuses to rename an unsaved document, so the requested name usually lives on in the root
    component and in the `<group>/name` attribute; the refusal is reported in
    `rename_note`, never raised.
    """
    import adsk.core
    if not token:
        raise DocumentOwnershipError("a token is required to own a document")
    if not name:
        raise DocumentOwnershipError("a name is required for the owned document")
    want = _design_type_enum(design_type)
    docs_before = app.documents.count

    doc, design, skipped = find_owned(app, group, token)
    if doc is not None:
        activate_owned(app, doc, group, token)
        return {"created": False, "token": token, "name": doc.name, "group": group,
                "docs_before": docs_before, "docs_after": app.documents.count,
                "activated": True,
                "design_type": _design_type_name(design.designType),
                "rename_note": None, "skipped_documents": skipped}

    doc = app.documents.add(adsk.core.DocumentTypes.FusionDesignDocumentType)
    design = _cast_design(doc)
    if design is None:
        raise DocumentOwnershipError("the new document has no design product; refusing "
                                     "to tag it")
    design.designType = want
    if design.designType != want:
        # A direct-modelling design silently swallows timeline groups and clear_all, so
        # a run that believes it is parametric would produce nothing and report success.
        raise DocumentOwnershipError("could not force design type %r (got %s)"
                                     % (design_type, design.designType))
    root = design.rootComponent
    root.attributes.add(group, OWNER_ATTR, token)
    root.attributes.add(DRIVER_GROUP, DRIVER_MARK, group)
    root.attributes.add(group, CREATED_ATTR, _utc_now())
    root.attributes.add(group, NAME_ATTR, name)

    notes = []
    try:
        root.name = name
    except Exception as exc:
        notes.append("root rename failed: %s" % (exc,))
    try:
        doc.name = name
    except Exception as exc:
        notes.append("document rename failed (expected for an unsaved document): %s"
                     % (exc,))
    activate_owned(app, doc, group, token)
    return {"created": True, "token": token, "name": doc.name, "group": group,
            "docs_before": docs_before, "docs_after": app.documents.count,
            "activated": True,
            "design_type": _design_type_name(design.designType),
            "rename_note": ("; ".join(notes) if notes else None),
            "skipped_documents": skipped}


def close_owned_document(app, group, token, save=False):
    """Close the document carrying `<group>/owner == token`. EXPLICIT USE ONLY.

    Nothing in the automated path calls this - not the client, not the server's
    ensure action. It exists so an operator can say "close that one"
    (the CLI `--close`, or a proof job tidying up a document it created in the same
    job). It refuses any document it does not own, so an unknown or stale token can
    never close a user's window.

    Ownership is `find_owned`'s: owner attribute AND driver mark, exactly one match.
    A document that only carries an attribute called "owner" is never closed.

    Returns {closed, name, token, docs_after}; raises DocumentOwnershipError when no
    open document carries the token.
    """
    doc, _design, skipped = find_owned(app, group, token)
    if doc is None:
        raise DocumentOwnershipError("no open driver-owned document carries %s/%s == %s; "
                                     "nothing was closed; skipped_documents=%r"
                                     % (group, OWNER_ATTR, token, skipped))
    name = doc.name
    doc.close(save)
    return {"closed": True, "name": name, "token": token,
            "docs_after": app.documents.count}
