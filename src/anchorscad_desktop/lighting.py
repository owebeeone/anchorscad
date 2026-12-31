"""Per-view studio lighting. Directions are relative to the camera."""
from dataclasses import dataclass, replace
from math import cos, radians, sin
import re

MAX_LIGHTS = 4


def rgb(colour):
    return tuple(channel / 255 for channel in bytes.fromhex(colour[1:]))


@dataclass(frozen=True)
class Lamp:
    colour: str = "#ffffff"
    intensity: int = 100
    azimuth: int = -38
    elevation: int = 49

    def direction(self):
        # Retain the original shader's exact direction at the default setting.
        if (self.azimuth, self.elevation) == (-38, 49):
            return (-.45, .84, .58)
        a, e = radians(self.azimuth), radians(self.elevation)
        return (sin(a)*cos(e), sin(e), cos(a)*cos(e))


@dataclass(frozen=True)
class Lighting:
    brightness: int = 100
    background: str = ""  # Follow the current theme.
    ambient: int = 100
    colour: str = "#ffffff"
    lamps: tuple[Lamp, ...] = (Lamp(),)
    solo: int = 0  # -1 isolates the ambient light, positive indices start at one.

    @classmethod
    def decode(cls, raw):
        def valid(value, lo, hi):
            return type(value) is int and lo <= value <= hi

        def colour(value):
            return isinstance(value, str) and re.fullmatch("#[0-9a-fA-F]{6}", value)

        if not isinstance(raw, (list, tuple)) or len(raw) != 6:
            return cls()
        brightness, bg, ambient, tint, items, solo = raw
        if not (valid(brightness, 10, 200) and (bg == "" or colour(bg))
                and valid(ambient, 0, 200) and colour(tint)
                and isinstance(items, (list, tuple)) and len(items) <= MAX_LIGHTS
                and valid(solo, -1, len(items))):
            return cls()
        lamps = []
        for item in items:
            if not (isinstance(item, (tuple, list)) and len(item) == 4 and colour(item[0])
                    and valid(item[1], 0, 300) and valid(item[2], -180, 180) and valid(item[3], -90, 90)):
                return cls()
            lamps.append(Lamp(*item))
        return cls(brightness, bg, ambient, tint, tuple(lamps), solo)

    def edit(self, field, index=0, value=None):
        if field == "reset":
            return Lighting(background=self.background)
        if field == "solo":
            return replace(self, solo=0 if self.solo == index else index)
        if field == "add" and len(self.lamps) < MAX_LIGHTS:
            azimuth = next(a for a in (55, 145, -125, -38)
                           if all(lamp.azimuth != a for lamp in self.lamps))
            return replace(self, lamps=(*self.lamps, Lamp(intensity=60, azimuth=azimuth, elevation=25)), solo=0)
        if not index:
            return replace(self, **{field: value}) if field in ("brightness", "background", "ambient", "colour") else self
        if not 1 <= index <= len(self.lamps):
            return self
        lamps = list(self.lamps)
        if field == "remove":
            lamps.pop(index-1)
            solo = 0 if self.solo == index else self.solo - int(self.solo > index)
            return replace(self, lamps=tuple(lamps), solo=solo)
        lamps[index-1] = replace(lamps[index-1], **{field: value})
        return replace(self, lamps=tuple(lamps))

    def apply(self, program):
        program["brightness"].value = self.brightness / 100
        ambient = self.ambient / 100 if self.solo <= 0 else 0
        program["ambient"].value = tuple(c*ambient for c in rgb(self.colour))
        program["lamp_count"].value = len(self.lamps)
        directions = [(0., 0., 1.)] * MAX_LIGHTS
        colours = [(0., 0., 0.)] * MAX_LIGHTS
        for i, lamp in enumerate(self.lamps):
            if self.solo in (0, i+1):
                directions[i] = lamp.direction()
                colours[i] = tuple(c*lamp.intensity/100 for c in rgb(lamp.colour))
        program["directions"].value = directions
        program["light_colours"].value = colours
