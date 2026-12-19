"""component_ops - one Fusion sub-component + one collapsed timeline group per part.

Generic and reusable by any family. Usage:

    ctx = begin_component(parent_comp, "cover")
    ...build sketches / features into ctx.comp...
    end_component(ctx)                 # -> the TimelineGroup (or None)

Effect: every part's sketches and bodies live in their own component (own "Sketches"
and "Bodies" folders) and the top-level timeline shows ONE collapsed group per part -
a simple, uncluttered history.

Index bookkeeping: `t0` is the timeline index OF THE OCCURRENCE ITEM ITSELF (captured
as `timeline.count` immediately BEFORE `addNewComponent`), so the group INCLUDES the
occurrence - otherwise the "new component" row is left orphaned above every group.
Collapsing an earlier group shrinks `timeline.count`; that is safe because each
begin_component reads `timeline.count` fresh, after every earlier collapse.

P0: no silent fallbacks. A range that would nest inside an existing group RAISES; an
empty range creates no group and is LOGGED loudly.
"""

import traceback

import adsk.core
import adsk.fusion


def _log(msg):
    line = "[component_ops] %s" % msg
    print(line)
    try:
        app = adsk.core.Application.get()
        if app:
            app.log(line)
    except Exception:
        pass


class ComponentContext(object):
    """What `begin_component` hands back. Attribute access (`ctx.comp`) and item
    access (`ctx["comp"]`) both work, so either calling style is valid."""

    __slots__ = ("comp", "occ", "t0", "name", "design")

    def __init__(self, comp, occ, t0, name, design):
        self.comp = comp
        self.occ = occ
        self.t0 = t0
        self.name = name
        self.design = design

    def __getitem__(self, key):
        if key in self.__slots__:
            return getattr(self, key)
        raise KeyError(key)

    def __repr__(self):
        return "ComponentContext(name=%r, t0=%d)" % (self.name, self.t0)


def begin_component(parent_comp, name):
    """Create a named sub-occurrence of `parent_comp` and start its timeline span.

    Returns a ComponentContext. Raises if the occurrence cannot be created - a part
    silently built into its parent would defeat the whole point of the grouping.
    """
    if parent_comp is None:
        raise ValueError("begin_component: parent_comp is None")
    if not name:
        raise ValueError("begin_component: a component name is required")

    design = parent_comp.parentDesign
    if design is None:
        raise ValueError("begin_component(%s): parent component has no design" % name)

    parametric = (design.designType == adsk.fusion.DesignTypes.ParametricDesignType)
    t0 = design.timeline.count if parametric else 0

    occs = parent_comp.occurrences
    if occs is None:
        raise ValueError("begin_component(%s): parent component takes no occurrences "
                         "(single-part mode?) - the per-part grouping needs assembly "
                         "mode" % name)
    occ = occs.addNewComponent(adsk.core.Matrix3D.create())
    occ.component.name = name

    if parametric:
        # The occurrence must be exactly the item at t0 - if Fusion inserted anything
        # else the group range would be wrong, so say so instead of guessing.
        if design.timeline.count != t0 + 1:
            _log("WARNING begin_component(%s): timeline advanced by %d items (expected "
                 "1) - the group will still start at index %d"
                 % (name, design.timeline.count - t0, t0))

    return ComponentContext(occ.component, occ, t0, name, design)


def end_component(ctx, group_name=None):
    """Close `ctx`'s span into ONE collapsed timeline group. Returns the group, or
    None when there was nothing to group (logged loudly)."""
    if ctx is None:
        raise ValueError("end_component: ctx is None")
    design = ctx.design
    name = group_name or ctx.name

    if design.designType != adsk.fusion.DesignTypes.ParametricDesignType:
        _log("end_component(%s): direct-modelling design has no timeline - no group"
             % name)
        return None

    timeline = design.timeline
    end_index = timeline.count - 1
    if end_index <= ctx.t0:
        _log("WARNING end_component(%s): the component produced NO timeline features "
             "(range %d..%d) - no group was created. An empty part is almost always a "
             "build that did nothing." % (name, ctx.t0, end_index))
        return None

    # Refuse to nest: a group inside a group hides the per-part history we are here
    # to create, and Fusion's own error for it is opaque.
    for i in range(ctx.t0, end_index + 1):
        try:
            item = timeline.item(i)
        except Exception:
            continue
        parent_group = None
        try:
            parent_group = item.parentGroup
        except Exception:
            parent_group = None
        if parent_group is not None:
            raise ValueError(
                "end_component(%s): timeline item %d is already inside group '%s' - "
                "refusing to nest groups" % (name, i, parent_group.name))

    try:
        group = timeline.timelineGroups.add(ctx.t0, end_index)
    except Exception as e:
        raise ValueError("end_component(%s): timelineGroups.add(%d, %d) failed: %s\n%s"
                         % (name, ctx.t0, end_index, e, traceback.format_exc()))
    try:
        group.name = name
    except Exception as e:
        _log("end_component(%s): could not name the group: %s" % (name, e))
    try:
        group.isCollapsed = True
    except Exception as e:
        _log("end_component(%s): could not collapse the group: %s" % (name, e))
    # Hide the part's construction planes/axes and sketches: they render as translucent
    # orange rectangles in viewport captures (three radial construction
    # planes read as a stray gold X). Bodies stay visible.
    try:
        comp = ctx.comp
        comp.isConstructionFolderLightBulbOn = False
        comp.isSketchFolderLightBulbOn = False
    except Exception as e:
        _log("end_component(%s): could not hide construction/sketch folders: %s" % (name, e))
    return group


def timeline_group_names(design):
    """Every timeline group name, in order - handy for verification payloads."""
    names = []
    try:
        groups = design.timeline.timelineGroups
        for i in range(groups.count):
            names.append(groups.item(i).name)
    except Exception as e:
        _log("timeline_group_names failed: %s" % e)
    return names
