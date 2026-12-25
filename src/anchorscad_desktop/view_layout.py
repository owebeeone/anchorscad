"""Place, split and detach existing Gryth viewer tabs."""
from pyrolyze.magic_tabs import Rejected


def split_target(desk, *views):
    """Choose the pane of the first open viewer, and the edge that gives the squarest halves.

    The active tab can be a settings or Parts panel, so it does not say which viewer is in use.
    """
    layout = desk.workbench.presentation
    for view in views:
        try:
            tab = viewer_tab(desk, view)
        except (ValueError, KeyError):
            continue
        for region in layout.regions:
            if any(t.id == tab for t in region.tabs):
                widget = view.surface and view.surface.widget
                tall = widget is not None and widget.height() > widget.width()
                return region.id, "below" if tall else "right"
        # A floating window cannot be split, so use the pane it came from.
        home = next((f.home for f in layout.floating if f.tab.id == tab), None)
        for region in layout.regions:
            if region.id == home:
                return home, "right" if region.tabs else None
    return "main", "right" if any(r.id == "main" and r.tabs for r in layout.regions) else None


def viewer_tab(desk, view):
    if view.parent:
        tab = view.tab_id
    else:
        reg = view.source.loaded[view.token][1]
        tool = reg.plugin.key.name + ".viewport"
        tab = next((s.id for s in desk.sessions.values() if s.tool_id == tool and desk.live(s.id)), None)
    if tab is None or not desk.live(tab):
        raise ValueError("Reopen the viewer tab first")
    return tab


def float_view(desk, view, detached):
    tab = viewer_tab(desk, view)
    if bool(desk._floating_host(tab)) != detached:
        result = desk.workbench.detach(tab) if detached else desk.dock(tab)
        if isinstance(result, Rejected):
            raise ValueError(f"Cannot move viewer: {result}")
    return desk._floating_host(tab) is not None


def arrange_views(desk, views, layout):
    """Move existing tabs through public Gryth operations, splitting balanced subgroups."""
    if not views or len(set(map(id, views))) != len(views):
        raise ValueError("Select one or more distinct viewers")
    if layout not in ("columns", "rows", "grid", "tabs"):
        raise ValueError("Unknown layout")
    tabs = [viewer_tab(desk, view) for view in views]
    if any(desk._floating_host(tab) is not None for tab in tabs):
        raise ValueError("Dock the detached viewer before arranging it")
    bench = desk.workbench

    def check(result):
        if isinstance(result, Rejected):
            raise ValueError(f"Layout change rejected: {result}")

    def region(tab):
        return next(r.id for r in bench.presentation.regions if any(t.id == tab for t in r.tabs))

    def divide(group, horizontal):
        if len(group) < 2:
            return
        middle = (len(group) + 1) // 2
        check(bench.split(group[middle], region=region(group[0]),
                          edge="right" if horizontal else "below"))
        next_axis = not horizontal if layout == "grid" else horizontal
        divide(group[:middle], next_axis)
        divide(group[middle:], next_axis)

    # Regroup first so repeated requests don't leave nested empty panes.
    for tab in tabs:
        check(bench.move(tab, region="main"))
    check(bench.select(tabs[0]))
    if layout != "tabs":
        divide(tabs, layout != "rows")
    return dict(layout=layout, views=[dict(view_id=str(v.record.node_id), region=region(t))
                                       for v, t in zip(views, tabs)])


def compare(desk, name):
    tab = next(t for t in desk.sessions.values() if t.tool_id == name and desk.live(t.id))
    return desk.workbench.split(tab.id, region="main", edge="right")
