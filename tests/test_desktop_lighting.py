"""Lighting state and colour rendering in the desktop viewer."""
from dataclasses import astuple, replace
import json
from pathlib import Path

import pytest

from anchorscad_desktop.lighting import MAX_LIGHTS, Lighting


def test_light_limit_removal_and_solo():
    lights = Lighting()
    for _ in range(MAX_LIGHTS):
        lights = lights.edit("add")
    assert len(lights.lamps) == MAX_LIGHTS
    assert lights.edit("solo", 2).edit("solo", 2) == lights
    reduced = lights.edit("solo", 2).edit("remove", 1)
    assert reduced.solo == 1 and reduced.lamps[0] == lights.lamps[1]
    for _ in range(MAX_LIGHTS - 1):
        reduced = reduced.edit("remove", 1)
    assert reduced.solo == 0 and not reduced.lamps
    assert len(reduced.edit("add").lamps) == 1


def test_lighting_round_trip_and_invalid_data():
    lights = Lighting(background="#123456").edit("add").edit("solo", -1)
    raw = json.loads(json.dumps(astuple(lights)))
    assert Lighting.decode(raw) == lights
    assert Lighting.decode([*raw[:-1], 3]) == Lighting()
    raw[4][0][0] = "#bad"
    assert Lighting.decode(raw) == Lighting()


def test_solo_colour_and_picking():
    pytest.importorskip("moderngl")
    pytest.importorskip("glial")
    pytest.importorskip("yidl_undoable")
    from anchorscad_desktop.render import Renderer
    from anchorscad_desktop.scene import load_scene
    from anchorscad_desktop.view_state import restore

    scene = load_scene(Path(__file__).parents[1] / "dev-docs/viewer-samples/Spindle.3mf")
    state = restore(scene, None)
    renderer = Renderer(scene)

    def frame(lighting):
        display = replace(state.display, lighting=lighting)
        return renderer.render(replace(state, display=display), 200, 160)[0]

    try:
        lights = Lighting().edit("colour", 1, "#00ff00")
        mixed = frame(lights)
        part = renderer.pick(100, 80)
        solo = lights.edit("solo", 1)
        green = frame(solo)
        assert any(green[1::4]) and not any(green[0::4]) and not any(green[2::4])
        assert part and renderer.pick(100, 80) == part
        assert frame(solo.edit("solo", 1)) == mixed != green
    finally:
        renderer.close()
