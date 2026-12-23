"""Typed desktop contracts. One shared projection tap serves every view and Parts tab."""
from __future__ import annotations

from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, TypeVar, Generic

from grip_core import BaseTap, Grip, GripContext, GripRegistry

from .scene import Scene

if TYPE_CHECKING:
    from gryth_pyrolyze.check_menu import CheckMenu
    from pyrolyze_qt6.extensions.inspection import SurfaceBinding
    from ._explorer import CatalogPanel
    from .view_state import CameraState, Instance, VisibilityState

Tools = tuple[int, int, bool]
Sharing = tuple[bool, bool, bool, bool]
Catalog = tuple[tuple[Path, Path | None, tuple[tuple[str, str, bool], ...]], ...]
Limit = tuple[int | None, int | None, str]
T = TypeVar("T")


class ViewerGrips:
    """Use Gryth's desk registry instead of a process-global registry."""

    def __init__(self, registry: GripRegistry):
        from .view_state import CameraState, VisibilityState

        define_grip = partial(registry.find_or_add, scope="anchorscad")
        self.VIEW: Grip[ViewChannel | None] = define_grip("View", value_type=ViewChannel)
        self.SCENE: Grip[Scene | None] = define_grip("Scene", value_type=Scene)
        self.CAMERA: Grip[CameraState | None] = define_grip("Camera", value_type=CameraState)
        self.VISIBILITY: Grip[VisibilityState | None] = define_grip("Visibility", value_type=VisibilityState)
        self.SELECTION: Grip[frozenset[Instance]] = define_grip("Selection", frozenset())
        self.TOOLS: Grip[Tools] = define_grip("Tools", (10, 42, False))
        self.SHARING: Grip[Sharing] = define_grip("Sharing", (False, False, False, False))

        self.GROUP: Grip[int] = define_grip("Group", 0)
        self.IS_VIEW: Grip[bool] = define_grip("IsView", False)
        self.TITLE: Grip[bool] = define_grip("Title", True)
        self.HISTORY: Grip[tuple[bool, bool]] = define_grip("History", (False, False))
        self.CATALOG: Grip[Catalog] = define_grip("Catalog", ())
        self.LIMIT: Grip[Limit | None] = define_grip("Limit", value_type=tuple)
        self.MOUNT: Grip[SurfaceBinding | None] = define_grip("Mount", value_type=object)
        self.SHARING_MENU: Grip[CheckMenu | None] = define_grip("SharingMenu", value_type=object)
        self.PANEL: Grip[CatalogPanel | None] = define_grip("Panel", value_type=object)
        self.SETTINGS_PANEL: Grip[CatalogPanel | None] = define_grip("SettingsPanel", value_type=object)
        self.COLOR_DRAFTS: Grip[dict[str, str] | None] = define_grip("ColorDrafts", value_type=dict)
        self.NAVIGATE: Grip[Callable[[str], object] | None] = define_grip("Navigate", value_type=object)
        self.MANAGE: Grip[Callable[..., object] | None] = define_grip("Manage", value_type=object)
        self.COMMAND: Grip[Callable[..., object] | None] = define_grip("Command", value_type=object)
        self.SET_OPTION: Grip[Callable[[int | Tools], None] | None] = define_grip("SetOption", value_type=object)
        self.EDIT_LIMIT: Grip[Callable[[str], None] | None] = define_grip("EditLimit", value_type=object)
        self.APPLY_LIMIT: Grip[Callable[[], None] | None] = define_grip("ApplyLimit", value_type=object)
        self.TOGGLE_TITLE: Grip[Callable[[], None] | None] = define_grip("ToggleTitle", value_type=object)
        self.EDIT_COLORS: Grip[Callable[[dict], None] | None] = define_grip("EditColors", value_type=object)


class ViewField(Generic[T]):
    """One current projection. Managed model and native handles stay out of the parameter."""

    def __init__(self, channel: ViewChannel, grip: Grip[T], value: T):
        self.channel, self.grip, self.value = channel, grip, value

    def get(self) -> T:
        return self.value

    def set(self, value: T) -> None:
        self.value = value
        self.channel.tap.changed(self.channel, self.grip)


class ViewChannel:
    """Destination identity shared by a viewport and its own Parts tabs."""

    def __init__(self, tap: ViewTap):
        self.tap = tap
        self.fields = {}

    def field(self, grip: Grip[T], initial: T) -> ViewField[T]:
        field = ViewField(self, grip, initial)
        self.fields[grip] = field
        return field


class ViewTap(BaseTap):
    def __init__(self, g: ViewerGrips):
        self.parameter = g.VIEW
        super().__init__(provides=(g.SCENE, g.CAMERA, g.VISIBILITY, g.SELECTION, g.TOOLS, g.SHARING),
                         destination_param_grips=(g.VIEW,))

    def destinations(self):
        if self._producer is not None:
            for node in tuple(self._producer.get_destinations()):
                context = node.get_context()
                if context is not None:
                    yield context

    def produce(self, *, dest_context: GripContext | None = None) -> None:
        contexts = (dest_context,) if dest_context is not None else self.destinations()
        for context in contexts:
            view = self.get_destination_param_value(context, self.parameter)
            values = {g: view.fields[g].get() if view is not None else g.default
                      for g in self._destination_grips(context)}
            self.publish(values, dest_context=context)

    def changed(self, view: ViewChannel, grip: Grip) -> None:
        for context in self.destinations():
            if (self.get_destination_param_value(context, self.parameter) is view
                    and grip in self._destination_grips(context)):
                self.publish({grip: view.fields[grip].get()}, dest_context=context)
