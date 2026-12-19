"""Offline fake-app tests for document_ops (no Fusion, no adsk, no HTTP).

Run:  py -3 -m unittest discover -s tests/driver -t .

WHY A FAKE APP AND NOT A FUSION RUN
-----------------------------------
`document_ops` is the one module that decides whether an automated job gets a document
of its own or touches a user's design. The rules that matter - reuse instead of opening
a second window, never close what you do not own, never let one unreadable document
hide the owned one - are pure logic over the `app` object, so they are provable at the
desk, in a second, every time the file changes. What CANNOT be faked (that Fusion
really refuses to rename an unsaved document, that the enum names are right) is proved
by running against live Fusion.

The fake `adsk` module injected into `sys.modules` is what lets the lazy imports inside
document_ops resolve; `document_ops` itself is imported at the top of this file with NO
adsk present, which is the offline-importability pin.
"""
import os
import re
import sys
import types
import unittest

_OPS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "driver", "ops")
sys.path.insert(0, os.path.abspath(_OPS))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import document_ops                                          # noqa: E402


ISO_Z = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


# --------------------------------------------------------------------------- fake adsk
class FakeDesignTypes(object):
    DirectDesignType = 0
    ParametricDesignType = 1


class FakeDocumentTypes(object):
    FusionDesignDocumentType = "FusionDesignDocumentType"


def install_fake_adsk(test):
    """Put a minimal `adsk` package in sys.modules for the duration of one test.

    Only the three names document_ops actually reaches for are provided
    (`adsk.core.DocumentTypes.FusionDesignDocumentType`, `adsk.fusion.Design.cast`,
    `adsk.fusion.DesignTypes.*`). A richer fake would start asserting things about
    Fusion that only Fusion can answer.
    """
    core = types.ModuleType("adsk.core")
    core.DocumentTypes = FakeDocumentTypes
    fusion = types.ModuleType("adsk.fusion")
    fusion.DesignTypes = FakeDesignTypes

    class Design(object):
        @staticmethod
        def cast(obj):
            return obj if isinstance(obj, FakeDesign) else None

    fusion.Design = Design
    pkg = types.ModuleType("adsk")
    pkg.core = core
    pkg.fusion = fusion
    names = ("adsk", "adsk.core", "adsk.fusion")
    saved = dict((n, sys.modules.get(n)) for n in names)

    def restore():
        for n in names:
            if saved[n] is None:
                sys.modules.pop(n, None)
            else:
                sys.modules[n] = saved[n]

    test.addCleanup(restore)
    sys.modules["adsk"] = pkg
    sys.modules["adsk.core"] = core
    sys.modules["adsk.fusion"] = fusion
    return pkg


# ---------------------------------------------------------------------------- fake app
class FakeAttribute(object):
    def __init__(self, group_name, name, value):
        self.groupName = group_name
        self.name = name
        self.value = value


class FakeAttributes(object):
    """The subset of Fusion's Attributes collection document_ops uses: add (replacing an
    existing key, as Fusion does), itemByName, and count/item so list_documents can scan
    for the owner key without knowing the group."""

    def __init__(self):
        self._items = []

    @property
    def count(self):
        return len(self._items)

    def item(self, i):
        return self._items[i]

    def itemByName(self, group, name):
        for a in self._items:
            if a.groupName == group and a.name == name:
                return a
        return None

    def add(self, group, name, value):
        existing = self.itemByName(group, name)
        if existing is not None:
            existing.value = value
            return existing
        a = FakeAttribute(group, name, value)
        self._items.append(a)
        return a


class FakeComponent(object):
    """`rename_ok` is True by default (Fusion does let you rename the root component of
    an unsaved document); a test flips it to False to prove BOTH rename failures are
    collected into one note instead of the first one raising."""

    def __init__(self, name="Component1"):
        self._name = name
        self.rename_ok = True
        self.attributes = FakeAttributes()

    @property
    def name(self):
        return self._name

    @name.setter
    def name(self, value):
        if not self.rename_ok:
            raise RuntimeError("component rename refused")
        self._name = value


class FakeDesign(object):
    def __init__(self, design_type=FakeDesignTypes.DirectDesignType, stubborn=False):
        self._design_type = design_type
        self._stubborn = stubborn
        self.rootComponent = FakeComponent()

    @property
    def designType(self):
        return self._design_type

    @designType.setter
    def designType(self, value):
        # `stubborn` reproduces the one failure that must NOT be swallowed: a document
        # that refuses to become parametric.
        if not self._stubborn:
            self._design_type = value


class FakeProducts(object):
    def __init__(self, design, raises=False):
        self._design = design
        self._raises = raises

    def itemByProductType(self, product_type):
        if self._raises:
            raise RuntimeError("products are not readable (document is closing)")
        if product_type != "DesignProductType":
            return None
        return self._design


class FakeDocument(object):
    """`name` is a property whose setter refuses unless `rename_ok`, because Fusion
    refuses to rename an UNSAVED document - the single most common surprise this module
    has to report instead of raising."""

    def __init__(self, app, name, design=None, rename_ok=False, products_raise=False):
        self._app = app
        self._name = name
        self.rename_ok = rename_ok
        self.design = design
        self.products = FakeProducts(design, raises=products_raise)
        self.closed = False
        self.close_calls = []
        #: False reproduces Fusion refusing to activate (a modal command is running):
        #: activate() returns False and the previously active document stays active.
        self.activate_ok = True
        #: True reproduces the worse case: activate() reports success but does nothing.
        self.activate_lies = False
        #: Fusion's Document.isSaved / dataFile. A new document is unsaved with no data file;
        #: `save_as_user()` reproduces the user saving it. `saved_unreadable` makes isSaved raise.
        self.saved = False
        self.saved_unreadable = False
        self.dataFile = None
        if design is not None:
            design.parentDocument = self                 # Product.parentDocument

    @property
    def isSaved(self):
        if self.saved_unreadable:
            raise RuntimeError("isSaved is not readable")
        return self.saved

    def save_as_user(self):
        self.saved = True
        self.dataFile = object()

    @property
    def name(self):
        return self._name

    @name.setter
    def name(self, value):
        if not self.rename_ok:
            raise RuntimeError("cannot rename an unsaved document")
        self._name = value

    def activate(self):
        if not self.activate_ok:
            return False
        if self.activate_lies:
            return True
        self._app.activated.append(self._name)
        self._app._active = self
        return True

    def close(self, save=False):
        self.closed = True
        self.close_calls.append(save)
        self._app.documents.remove(self)


class FakeDocuments(object):
    def __init__(self, app):
        self._app = app
        self._items = []

    @property
    def count(self):
        return len(self._items)

    def item(self, i):
        return self._items[i]

    def add(self, doc_type):
        assert doc_type == FakeDocumentTypes.FusionDesignDocumentType, doc_type
        design = FakeDesign(stubborn=self._app.stubborn_design)
        design.rootComponent.rename_ok = self._app.root_rename_ok
        doc = FakeDocument(self._app, "Untitled%d" % (len(self._items) + 1),
                           design=design, rename_ok=self._app.rename_ok)
        self._items.append(doc)
        self._app._active = doc
        return doc

    def append(self, doc):
        self._items.append(doc)
        return doc

    def remove(self, doc):
        self._items = [d for d in self._items if d is not doc]
        if self._app._active is doc:
            self._app._active = None


class FakeApp(object):
    def __init__(self, rename_ok=False, stubborn_design=False, root_rename_ok=True):
        self.rename_ok = rename_ok
        self.root_rename_ok = root_rename_ok
        self.stubborn_design = stubborn_design
        self.documents = FakeDocuments(self)
        self.activated = []
        self.fired = []
        self._active = None

    @property
    def activeDocument(self):
        if self._active is None:
            raise RuntimeError("no active document")
        return self._active

    def fireCustomEvent(self, event_id, payload=""):
        """No-op: the real Application wakes Fusion's main thread here. Offline the
        test drives process_next_job() itself, so firing must do nothing at all - a
        fake that 'processed' the job would hide a broken dispatch."""
        self.fired.append((event_id, payload))

    # ---- helpers the tests use to stage a world -----------------------------------
    def add_plain_document(self, name, design_type=FakeDesignTypes.ParametricDesignType):
        doc = FakeDocument(self, name, design=FakeDesign(design_type))
        return self.documents.append(doc)

    def add_owned_document(self, name, group, token, created="2026-09-14T00:00:00Z"):
        doc = self.add_plain_document(name)
        attrs = doc.design.rootComponent.attributes
        attrs.add(group, document_ops.OWNER_ATTR, token)
        attrs.add(group, document_ops.CREATED_ATTR, created)
        attrs.add(group, document_ops.NAME_ATTR, name)
        attrs.add(document_ops.DRIVER_GROUP, document_ops.DRIVER_MARK, group)   # as ensure_owned_document does
        return doc

    def add_foreign_owner_document(self, name, group="SomeOtherAddIn", value="alice"):
        """A user's document on which ANOTHER add-in stored an attribute named "owner"."""
        doc = self.add_plain_document(name)
        doc.design.rootComponent.attributes.add(group, document_ops.OWNER_ATTR, value)
        return doc

    def add_broken_document(self, name="Broken"):
        doc = FakeDocument(self, name, design=None, products_raise=True)
        return self.documents.append(doc)

    def add_drawing(self, name="Drawing1"):
        doc = FakeDocument(self, name, design=None)
        return self.documents.append(doc)


class DocumentOpsCase(unittest.TestCase):
    GROUP = document_ops.DEFAULT_GROUP

    def setUp(self):
        install_fake_adsk(self)
        self.app = FakeApp()

    def owner_attr(self, doc, key=document_ops.OWNER_ATTR):
        a = doc.design.rootComponent.attributes.itemByName(self.GROUP, key)
        return None if a is None else a.value


# ------------------------------------------------------------------------------ tests
class FindOwnedTests(DocumentOpsCase):
    def test_absent_owner_returns_none_none_empty(self):
        self.app.add_plain_document("SomeUserDesign")
        doc, design, skipped = document_ops.find_owned(self.app, self.GROUP, "nope")
        self.assertIsNone(doc)
        self.assertIsNone(design)
        self.assertEqual(skipped, [])

    def test_finds_the_document_carrying_the_token(self):
        self.app.add_plain_document("UserDesign")
        want = self.app.add_owned_document("scratch_x", self.GROUP, "tok-1")
        doc, design, skipped = document_ops.find_owned(self.app, self.GROUP, "tok-1")
        self.assertIs(doc, want)
        self.assertIs(design, want.design)
        self.assertEqual(skipped, [])

    def test_a_document_that_raises_is_skipped_not_raised(self):
        self.app.add_broken_document()
        want = self.app.add_owned_document("scratch_x", self.GROUP, "tok-1")
        doc, _design, skipped = document_ops.find_owned(self.app, self.GROUP, "tok-1")
        self.assertIs(doc, want)
        self.assertEqual(len(skipped), 1, skipped)
        self.assertIn("not readable", skipped[0])

    def test_a_document_without_a_design_product_is_stepped_over(self):
        self.app.add_drawing()
        doc, _design, skipped = document_ops.find_owned(self.app, self.GROUP, "tok-1")
        self.assertIsNone(doc)
        self.assertEqual(skipped, [])

    def test_a_different_group_is_not_a_match(self):
        self.app.add_owned_document("other_doc", "OTHERGROUP", "tok-1")
        doc, _d, _s = document_ops.find_owned(self.app, self.GROUP, "tok-1")
        self.assertIsNone(doc)


class ForeignDocumentTests(DocumentOpsCase):
    """A user's document that merely carries `<group>/owner == token` is NOT owned: the
    driver mark must be present and must name that group. Such a document must never be
    found, activated or closed - closing can discard the user's unsaved work."""

    def foreign_missing_mark(self):
        return self.app.add_foreign_owner_document("UserNoMark", group=self.GROUP, value="tok-1")

    def foreign_mismatched_mark(self):
        doc = self.app.add_foreign_owner_document("UserBadMark", group=self.GROUP, value="tok-1")
        doc.design.rootComponent.attributes.add(document_ops.DRIVER_GROUP,
                                                document_ops.DRIVER_MARK, "SOMEONE_ELSE")
        return doc

    def test_find_owned_skips_a_foreign_document_and_says_why(self):
        for make in (self.foreign_missing_mark, self.foreign_mismatched_mark):
            self.app = FakeApp()
            make()
            doc, design, skipped = document_ops.find_owned(self.app, self.GROUP, "tok-1")
            self.assertIsNone(doc)
            self.assertIsNone(design)
            self.assertEqual(len(skipped), 1, skipped)
            self.assertIn("not driver-owned", skipped[0])

    def test_ensure_never_activates_a_foreign_document(self):
        for make in (self.foreign_missing_mark, self.foreign_mismatched_mark):
            self.app = FakeApp()
            foreign = make()
            before = [(a.groupName, a.name, a.value)
                      for a in foreign.design.rootComponent.attributes._items]
            res = document_ops.ensure_owned_document(self.app, self.GROUP, "tok-1", "scratch")
            self.assertTrue(res["created"])                       # a NEW document, not the user's
            self.assertEqual(self.app.documents.count, 2)
            self.assertNotIn(foreign.name, self.app.activated)
            self.assertIsNot(self.app.activeDocument, foreign)
            after = [(a.groupName, a.name, a.value)
                     for a in foreign.design.rootComponent.attributes._items]
            self.assertEqual(after, before)

    def test_close_never_closes_a_foreign_document(self):
        for make in (self.foreign_missing_mark, self.foreign_mismatched_mark):
            self.app = FakeApp()
            foreign = make()
            with self.assertRaises(document_ops.DocumentOwnershipError) as ctx:
                document_ops.close_owned_document(self.app, self.GROUP, "tok-1")
            self.assertIn("nothing was closed", str(ctx.exception))
            self.assertIn("not driver-owned", str(ctx.exception))
            self.assertFalse(foreign.closed)
            self.assertEqual(foreign.close_calls, [])
            self.assertEqual(self.app.documents.count, 1)

    def test_close_picks_the_owned_document_next_to_a_foreign_twin(self):
        foreign = self.foreign_missing_mark()
        owned = self.app.add_owned_document("scratch_x", self.GROUP, "tok-1")
        document_ops.close_owned_document(self.app, self.GROUP, "tok-1")
        self.assertTrue(owned.closed)
        self.assertFalse(foreign.closed)

    def test_two_owned_documents_with_one_token_are_ambiguous(self):
        a = self.app.add_owned_document("scratch_a", self.GROUP, "tok-1")
        b = self.app.add_owned_document("scratch_b", self.GROUP, "tok-1")
        for call in (lambda: document_ops.find_owned(self.app, self.GROUP, "tok-1"),
                     lambda: document_ops.ensure_owned_document(self.app, self.GROUP, "tok-1", "s"),
                     lambda: document_ops.close_owned_document(self.app, self.GROUP, "tok-1")):
            with self.assertRaises(document_ops.DocumentOwnershipError) as ctx:
                call()
            self.assertIn("refusing to pick", str(ctx.exception))
        self.assertFalse(a.closed or b.closed)
        self.assertEqual(self.app.activated, [])
        self.assertEqual(self.app.documents.count, 2)

    def test_empty_group_or_token_is_refused(self):
        self.app.add_plain_document("UserDesign")
        for group, token in (("", "tok"), (self.GROUP, ""), (self.GROUP, None), (None, "tok")):
            with self.assertRaises(document_ops.DocumentOwnershipError):
                document_ops.find_owned(self.app, group, token)

    def test_a_mark_without_an_owner_or_with_an_empty_owner_is_not_ownership(self):
        doc = self.app.add_plain_document("UserDesign")
        attrs = doc.design.rootComponent.attributes
        attrs.add(document_ops.DRIVER_GROUP, document_ops.DRIVER_MARK, self.GROUP)
        self.assertEqual(document_ops._owner_of(doc.design), (None, None, None))
        attrs.add(self.GROUP, document_ops.OWNER_ATTR, "")
        self.assertEqual(document_ops._owner_of(doc.design), (None, None, None))


class ActivationTests(DocumentOpsCase):
    """A failed activation must never be reported as success: the next build goes into
    whatever document is active."""

    def test_reuse_raises_when_fusion_refuses_to_activate(self):
        user = self.app.add_plain_document("UserDesign")
        owned = self.app.add_owned_document("scratch_x", self.GROUP, "tok-1")
        user.activate()
        owned.activate_ok = False
        with self.assertRaises(document_ops.DocumentOwnershipError) as ctx:
            document_ops.ensure_owned_document(self.app, self.GROUP, "tok-1", "scratch_x")
        self.assertIn("did not activate", str(ctx.exception))
        self.assertIs(self.app.activeDocument, user)

    def test_reuse_raises_when_activate_reports_success_but_the_user_document_stays_active(self):
        user = self.app.add_plain_document("UserDesign")
        owned = self.app.add_owned_document("scratch_x", self.GROUP, "tok-1")
        user.activate()
        owned.activate_lies = True
        with self.assertRaises(document_ops.DocumentOwnershipError) as ctx:
            document_ops.ensure_owned_document(self.app, self.GROUP, "tok-1", "scratch_x")
        self.assertIn("not the driver-owned", str(ctx.exception))
        self.assertEqual(user.design.rootComponent.attributes.count, 0)

    def test_require_owned_active(self):
        user = self.app.add_plain_document("UserDesign")
        owned = self.app.add_owned_document("scratch_x", self.GROUP, "tok-1")
        self.app.activeProduct = user.design
        with self.assertRaises(document_ops.DocumentOwnershipError):
            document_ops.require_owned_active(self.app)
        self.app.activeProduct = owned.design
        self.assertEqual(document_ops.require_owned_active(self.app),
                         (owned.design, self.GROUP, "tok-1"))
        self.assertEqual(document_ops.require_owned_active(self.app, self.GROUP, "tok-1")[2], "tok-1")
        for group, token in ((self.GROUP, "other"), ("OTHER", "tok-1")):
            with self.assertRaises(document_ops.DocumentOwnershipError):
                document_ops.require_owned_active(self.app, group, token)
        self.app.activeProduct = None
        with self.assertRaises(document_ops.DocumentOwnershipError):
            document_ops.require_owned_active(self.app)


class EnsureOwnedDocumentTests(DocumentOpsCase):
    def test_creates_once_and_tags_the_root(self):
        res = document_ops.ensure_owned_document(self.app, self.GROUP, "tok-1",
                                                 "keep_open_doc")
        self.assertTrue(res["created"])
        self.assertEqual(res["docs_after"], res["docs_before"] + 1)
        self.assertEqual(res["docs_before"], 0)
        self.assertEqual(res["token"], "tok-1")
        self.assertEqual(res["group"], self.GROUP)
        self.assertTrue(res["activated"])
        self.assertEqual(res["design_type"], "parametric")
        doc = self.app.documents.item(0)
        self.assertEqual(self.owner_attr(doc), "tok-1")
        self.assertEqual(self.owner_attr(doc, document_ops.NAME_ATTR),
                         "keep_open_doc")
        created = self.owner_attr(doc, document_ops.CREATED_ATTR)
        self.assertTrue(ISO_Z.match(created or ""), created)
        self.assertEqual(doc.design.designType, FakeDesignTypes.ParametricDesignType)
        self.assertEqual(self.app.activated, [doc.name])

    def test_second_call_reuses_the_same_document(self):
        first = document_ops.ensure_owned_document(self.app, self.GROUP, "tok-1", "scratch_a")
        second = document_ops.ensure_owned_document(self.app, self.GROUP, "tok-1", "scratch_a")
        self.assertTrue(first["created"])
        self.assertFalse(second["created"])
        self.assertEqual(second["name"], first["name"])
        self.assertEqual(second["docs_before"], 1)
        self.assertEqual(second["docs_after"], 1)
        self.assertEqual(self.app.documents.count, 1)
        self.assertTrue(second["activated"])
        self.assertIsNone(second["rename_note"])

    def test_other_documents_are_untouched(self):
        user = self.app.add_plain_document("UserDesign")
        user.design.rootComponent.attributes.add("USER", "keep", "me")
        other = self.app.add_owned_document("other_scratch", self.GROUP, "tok-other")
        document_ops.ensure_owned_document(self.app, self.GROUP, "tok-1", "new_scratch")
        self.assertEqual(self.app.documents.count, 3)
        self.assertFalse(user.closed)
        self.assertFalse(other.closed)
        self.assertEqual(user.design.rootComponent.attributes.itemByName("USER", "keep").value,
                         "me")
        self.assertEqual(self.owner_attr(other), "tok-other")
        self.assertEqual(user.name, "UserDesign")

    def test_unsaved_rename_failure_is_a_note_not_an_exception(self):
        res = document_ops.ensure_owned_document(self.app, self.GROUP, "tok-1",
                                                 "named_doc")
        self.assertTrue(res["created"])
        self.assertEqual(res["name"], "Untitled1")          # Fusion kept its own name
        self.assertIn("document rename failed", res["rename_note"])
        # the requested name still survives twice: on the root component and in the
        # <group>/name attribute, which is what a human reads in the browser tree.
        self.assertEqual(self.app.documents.item(0).design.rootComponent.name,
                         "named_doc")
        self.assertEqual(self.owner_attr(self.app.documents.item(0),
                                         document_ops.NAME_ATTR), "named_doc")

    def test_both_rename_failures_are_collected_into_one_note(self):
        app = FakeApp(rename_ok=False, root_rename_ok=False)
        res = document_ops.ensure_owned_document(app, self.GROUP, "tok-1", "named_doc")
        self.assertTrue(res["created"])
        self.assertIn("root rename failed", res["rename_note"])
        self.assertIn("document rename failed", res["rename_note"])
        self.assertEqual(self.owner_attr(app.documents.item(0), document_ops.NAME_ATTR),
                         "named_doc")

    def test_rename_note_is_none_when_the_renames_succeed(self):
        app = FakeApp(rename_ok=True)
        res = document_ops.ensure_owned_document(app, self.GROUP, "tok-1", "named_doc")
        self.assertIsNone(res["rename_note"])
        self.assertEqual(res["name"], "named_doc")
        self.assertEqual(app.documents.item(0).design.rootComponent.name, "named_doc")

    def test_a_design_that_refuses_parametric_raises(self):
        app = FakeApp(stubborn_design=True)
        with self.assertRaises(document_ops.DocumentOwnershipError) as ctx:
            document_ops.ensure_owned_document(app, self.GROUP, "tok-1", "scratch")
        self.assertIn("design type", str(ctx.exception))

    def test_missing_token_or_name_raises(self):
        with self.assertRaises(document_ops.DocumentOwnershipError):
            document_ops.ensure_owned_document(self.app, self.GROUP, "", "scratch")
        with self.assertRaises(document_ops.DocumentOwnershipError):
            document_ops.ensure_owned_document(self.app, self.GROUP, "tok-1", "")
        self.assertEqual(self.app.documents.count, 0)

    def test_unknown_design_type_raises_before_any_document_is_added(self):
        with self.assertRaises(document_ops.DocumentOwnershipError):
            document_ops.ensure_owned_document(self.app, self.GROUP, "tok-1", "scratch",
                                               design_type="assembly")
        self.assertEqual(self.app.documents.count, 0)


class SavedDocumentTests(DocumentOpsCase):
    """A saved document is never driver scratch, whatever attributes it carries: Fusion keeps
    attributes in the saved file, so a scratch document the user saved as their own design
    still looks driver-owned when it is reopened."""

    def saved_twin(self, token="tok-1"):
        doc = self.app.add_owned_document("MySavedDesign", self.GROUP, token)
        doc.save_as_user()
        return doc

    def test_a_saved_document_with_valid_owner_attrs_is_not_found(self):
        saved = self.saved_twin()
        doc, design, skipped = document_ops.find_owned(self.app, self.GROUP, "tok-1")
        self.assertIsNone(doc)
        self.assertIsNone(design)
        self.assertEqual(len(skipped), 1, skipped)
        self.assertIn("MySavedDesign", skipped[0])
        self.assertIn("saved", skipped[0])
        self.assertEqual(document_ops._owner_of(saved.design), (None, None, None))

    def test_ensure_creates_a_fresh_document_and_never_activates_the_saved_one(self):
        user = self.app.add_plain_document("UserDesign")
        saved = self.saved_twin()
        user.activate()
        self.app.activated = []
        res = document_ops.ensure_owned_document(self.app, self.GROUP, "tok-1", "scratch")
        self.assertTrue(res["created"], res)
        self.assertEqual(self.app.documents.count, 3)
        self.assertNotIn("MySavedDesign", self.app.activated)
        self.assertIsNot(self.app.activeDocument, saved)
        self.assertEqual(len(res["skipped_documents"]), 1, res)
        self.assertEqual(self.owner_attr(saved), "tok-1")        # the user's file is left exactly as it was
        again = document_ops.ensure_owned_document(self.app, self.GROUP, "tok-1", "scratch")
        self.assertFalse(again["created"])                        # the new unsaved scratch is reused
        self.assertEqual(self.app.documents.count, 3)

    def test_activate_owned_refuses_a_saved_document_before_activating_it(self):
        user = self.app.add_plain_document("UserDesign")
        saved = self.saved_twin()
        user.activate()
        self.app.activated = []
        with self.assertRaises(document_ops.DocumentOwnershipError) as ctx:
            document_ops.activate_owned(self.app, saved, self.GROUP, "tok-1")
        self.assertIn("saved", str(ctx.exception))
        self.assertEqual(self.app.activated, [])
        self.assertIs(self.app.activeDocument, user)

    def test_require_owned_active_refuses_a_saved_document(self):
        saved = self.saved_twin()
        saved.activate()
        self.app.activeProduct = saved.design
        with self.assertRaises(document_ops.DocumentOwnershipError) as ctx:
            document_ops.require_owned_active(self.app, self.GROUP, "tok-1")
        self.assertIn("saved", str(ctx.exception))

    def test_closing_by_token_never_closes_a_saved_document(self):
        saved = self.saved_twin()
        with self.assertRaises(document_ops.DocumentOwnershipError):
            document_ops.close_owned_document(self.app, self.GROUP, "tok-1")
        self.assertFalse(saved.closed)

    def test_an_unsaved_owned_document_is_still_reused(self):
        first = document_ops.ensure_owned_document(self.app, self.GROUP, "tok-1", "scratch")
        second = document_ops.ensure_owned_document(self.app, self.GROUP, "tok-1", "scratch")
        self.assertEqual((first["created"], second["created"]), (True, False))
        self.assertEqual(self.app.documents.count, 1)
        self.assertEqual(second["skipped_documents"], [])

    def test_unreadable_saved_state_counts_as_saved(self):
        doc = self.app.add_owned_document("Unknown", self.GROUP, "tok-1")
        doc.saved_unreadable = True
        self.assertIn("cannot be read", document_ops.saved_reason(doc))
        self.assertEqual(document_ops.find_owned(self.app, self.GROUP, "tok-1")[0], None)
        doc.saved_unreadable = False
        doc.dataFile = object()                                   # isSaved False but a data file exists
        self.assertIsNotNone(document_ops.saved_reason(doc))
        self.assertEqual(document_ops.find_owned(self.app, self.GROUP, "tok-1")[0], None)
        doc.dataFile = None
        doc.saved = None                                          # anything but exactly False
        self.assertIsNotNone(document_ops.saved_reason(doc))
        self.assertIsNotNone(document_ops.saved_reason(None))
        doc.saved = False
        self.assertIs(document_ops.find_owned(self.app, self.GROUP, "tok-1")[0], doc)


class ListDocumentsTests(DocumentOpsCase):
    def test_row_shape_and_owner_fields(self):
        plain = self.app.add_plain_document("UserDesign")
        owned = self.app.add_owned_document("scratch_x", self.GROUP, "tok-1",
                                            created="2026-09-14T01:02:03Z")
        owned.activate()
        rows = document_ops.list_documents(self.app)
        self.assertEqual(len(rows), 2)
        self.assertEqual(sorted(rows[0]),
                         ["created", "design_type", "index", "is_active", "name",
                          "owner_group", "owner_token"])
        self.assertEqual(rows[0]["name"], plain.name)
        self.assertIsNone(rows[0]["owner_group"])
        self.assertIsNone(rows[0]["owner_token"])
        self.assertIsNone(rows[0]["created"])
        self.assertFalse(rows[0]["is_active"])
        self.assertEqual(rows[1]["index"], 1)
        self.assertEqual(rows[1]["owner_group"], self.GROUP)
        self.assertEqual(rows[1]["owner_token"], "tok-1")
        self.assertEqual(rows[1]["created"], "2026-09-14T01:02:03Z")
        self.assertEqual(rows[1]["design_type"], "parametric")
        self.assertTrue(rows[1]["is_active"])

    def test_a_foreign_group_is_reported_with_its_own_group(self):
        self.app.add_owned_document("other_doc", "OTHERGROUP", "tok-mh")
        rows = document_ops.list_documents(self.app)
        self.assertEqual(rows[0]["owner_group"], "OTHERGROUP")
        self.assertEqual(rows[0]["owner_token"], "tok-mh")

    def test_an_owner_attribute_from_another_addin_is_not_ownership(self):
        self.app.add_foreign_owner_document("UserDesign")
        row = document_ops.list_documents(self.app)[0]
        self.assertEqual((row["owner_group"], row["owner_token"]), (None, None))

    def test_the_mark_must_name_the_owner_group(self):
        doc = self.app.add_foreign_owner_document("UserDesign")
        doc.design.rootComponent.attributes.add(document_ops.DRIVER_GROUP, document_ops.DRIVER_MARK, "echoes")
        row = document_ops.list_documents(self.app)[0]
        self.assertEqual((row["owner_group"], row["owner_token"]), (None, None))

    def test_documents_without_a_design_are_omitted(self):
        self.app.add_drawing()
        self.app.add_owned_document("scratch_x", self.GROUP, "tok-1")
        rows = document_ops.list_documents(self.app)
        self.assertEqual([r["name"] for r in rows], ["scratch_x"])

    def test_direct_design_is_labelled_direct(self):
        self.app.add_plain_document("Direct", FakeDesignTypes.DirectDesignType)
        rows = document_ops.list_documents(self.app)
        self.assertEqual(rows[0]["design_type"], "direct")


class CloseOwnedDocumentTests(DocumentOpsCase):
    def test_closes_only_the_owned_document(self):
        user = self.app.add_plain_document("UserDesign")
        owned = self.app.add_owned_document("scratch_x", self.GROUP, "tok-1")
        res = document_ops.close_owned_document(self.app, self.GROUP, "tok-1")
        self.assertTrue(res["closed"])
        self.assertEqual(res["name"], "scratch_x")
        self.assertEqual(res["token"], "tok-1")
        self.assertEqual(res["docs_after"], 1)
        self.assertTrue(owned.closed)
        self.assertFalse(user.closed)
        self.assertEqual(owned.close_calls, [False])

    def test_unknown_token_raises_and_closes_nothing(self):
        user = self.app.add_plain_document("UserDesign")
        owned = self.app.add_owned_document("scratch_x", self.GROUP, "tok-1")
        with self.assertRaises(document_ops.DocumentOwnershipError) as ctx:
            document_ops.close_owned_document(self.app, self.GROUP, "not-my-token")
        self.assertIn("no open driver-owned document carries", str(ctx.exception))
        self.assertFalse(user.closed)
        self.assertFalse(owned.closed)
        self.assertEqual(self.app.documents.count, 2)

    def test_an_untagged_document_is_never_closed(self):
        user = self.app.add_plain_document("UserDesign")
        with self.assertRaises(document_ops.DocumentOwnershipError):
            document_ops.close_owned_document(self.app, self.GROUP, "")
        self.assertFalse(user.closed)
        self.assertEqual(self.app.documents.count, 1)

    def test_save_flag_is_passed_through(self):
        owned = self.app.add_owned_document("scratch_x", self.GROUP, "tok-1")
        document_ops.close_owned_document(self.app, self.GROUP, "tok-1", save=True)
        self.assertEqual(owned.close_calls, [True])


class ModuleContractTests(unittest.TestCase):
    """Criterion 1: the module must import with NO Fusion runtime present."""

    def test_no_module_level_adsk_import(self):
        path = os.path.join(os.path.dirname(os.path.abspath(document_ops.__file__)),
                            "document_ops.py")
        with open(path, "r", encoding="ascii") as fh:
            source = fh.read()
        offenders = [ln for ln in source.splitlines()
                     if ln.startswith("import adsk") or ln.startswith("from adsk")]
        self.assertEqual(offenders, [], offenders)

    def test_adsk_is_not_required_to_import_the_module(self):
        self.assertNotIn("adsk", sys.modules)

    def test_public_surface(self):
        for name in ("DEFAULT_GROUP", "OWNER_ATTR", "CREATED_ATTR", "NAME_ATTR",
                     "DocumentOwnershipError", "FIND_OWNED_NOTE", "find_owned",
                     "activate_owned", "require_owned_active", "DRIVER_GROUP", "DRIVER_MARK",
                     "list_documents", "ensure_owned_document", "close_owned_document"):
            self.assertTrue(hasattr(document_ops, name), name)
        self.assertEqual(document_ops.DEFAULT_GROUP, "echoes")
        self.assertEqual(document_ops.OWNER_ATTR, "owner")
        self.assertEqual(document_ops.CREATED_ATTR, "created")
        self.assertEqual(document_ops.NAME_ATTR, "name")
        self.assertTrue(issubclass(document_ops.DocumentOwnershipError, RuntimeError))


if __name__ == "__main__":
    unittest.main()
