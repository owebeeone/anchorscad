"""Typed desktop contracts. One shared projection tap serves every view and Parts tab."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from functools import partial
from pathlib import Path
from typing import Any, TYPE_CHECKING, TypeVar, Generic

from grip_core import BaseTap, Grip, GripRegistry
from grip_core.core.interfaces import GripContext

from .scene import Scene
from .view_state import Display, CameraState, Instance, VisibilityState

if TYPE_CHECKING:
    from gryth_pyrolyze.check_menu import CheckMenu
    from pyrolyze_qt6.extensions.inspection import SurfaceBinding
    from gryth_pyrolyze.appearance import Appearance, Theme
    from ._explorer import CatalogPanel

Tools = tuple[int, int, bool]
Sharing = tuple[bool, bool, bool, bool]
Catalog = tuple[tuple[Path, Path | None, tuple[tuple[str, str, bool], ...]], ...]
Limit = tuple[int | None, int | None, str]
T = TypeVar("T")


if TYPE_CHECKING:
    # Inside @pyrolyze an assignment binds the current value of the store ref.
    def use_grip(grip: Grip[T]) -> T: ...
else:
    from grip_pyrolyze import use_grip as use_grip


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


# Only keys are global. Each desk owns its Grok, taps and destination contexts.
REGISTRY = GripRegistry()
define_grip = partial(REGISTRY.add, scope="anchorscad")
VIEW: Grip[ViewChannel | None] = define_grip("View", value_type=ViewChannel)
SCENE: Grip[Scene | None] = define_grip("Scene", value_type=Scene)
DISPLAY: Grip[Display | None] = define_grip("Display", value_type=Display)
CAMERA: Grip[CameraState | None] = define_grip("Camera", value_type=CameraState)
VISIBILITY: Grip[VisibilityState | None] = define_grip("Visibility", value_type=VisibilityState)
SELECTION: Grip[frozenset[Instance]] = define_grip("Selection", frozenset())
TOOLS: Grip[Tools] = define_grip("Tools", (10, 42, False))
DISPLAY_SHARING: Grip[tuple[str, ...]] = define_grip("DisplaySharing", ())
SHARING: Grip[Sharing] = define_grip("Sharing", (False, False, False, False))

GROUP: Grip[int] = define_grip("Group", 0)
IS_VIEW: Grip[bool] = define_grip("IsView", False)
TITLE: Grip[bool] = define_grip("Title", True)
HISTORY: Grip[tuple[bool, bool]] = define_grip("History", (False, False))
RELOAD_STATUS: Grip[dict[Path, tuple[bool, str]]] = define_grip("ReloadStatus", value_type=dict)
RELOAD_REPORT: Grip[str] = define_grip("ReloadReport", "")
CATALOG: Grip[Catalog] = define_grip("Catalog", ())
LOADING: Grip[tuple[str, str] | None] = define_grip("Loading", value_type=tuple)
LIMIT: Grip[Limit | None] = define_grip("Limit", value_type=tuple)


def object_grip(name: str, *, scope: str = "anchorscad") -> Grip[Any]:
    """Opaque handles and callbacks use object at runtime and explicit types below."""
    return REGISTRY.find_or_add(name, scope=scope, value_type=object)


MOUNT: Grip[SurfaceBinding | None] = object_grip("Mount")
SHARING_MENU: Grip[CheckMenu | None] = object_grip("SharingMenu")
PANEL: Grip[CatalogPanel | None] = object_grip("Panel")
SETTINGS_PANEL: Grip[CatalogPanel | None] = object_grip("SettingsPanel")
COLOR_DRAFTS: Grip[dict[str, str] | None] = define_grip("ColorDrafts", value_type=dict)
NAVIGATE: Grip[Callable[[str], object] | None] = object_grip("Navigate")
RETRY_LOAD: Grip[Callable[[], None] | None] = object_grip("RetryLoad")
MANAGE: Grip[Callable[..., object] | None] = object_grip("Manage")
COMMAND: Grip[Callable[..., object] | None] = object_grip("Command")
SET_OPTION: Grip[Callable[[int | Tools], None] | None] = object_grip("SetOption")
EDIT_LIMIT: Grip[Callable[[str], None] | None] = object_grip("EditLimit")
APPLY_LIMIT: Grip[Callable[[], None] | None] = object_grip("ApplyLimit")
TOGGLE_TITLE: Grip[Callable[[], None] | None] = object_grip("ToggleTitle")
EDIT_COLORS: Grip[Callable[[dict], None] | None] = object_grip("EditColors")


# Intern the same framework keys that Gryth resolves through Keys(registry).
APPEARANCE: Grip[Appearance | None] = object_grip("APPEARANCE", scope="gryth")
PALETTE: Grip[Theme | None] = object_grip("PALETTE", scope="gryth")
THEME_COLORS: Grip[Mapping[str, str] | None] = object_grip("THEME_COLORS", scope="gryth")


class ViewTap(BaseTap):
    def __init__(self):
        self.parameter = VIEW
        super().__init__(provides=(SCENE, DISPLAY, CAMERA, VISIBILITY, SELECTION, TOOLS, SHARING),
                         destination_param_grips=(VIEW,))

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
