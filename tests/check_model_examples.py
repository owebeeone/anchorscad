"""Explicit full model sweep. Run python -m pytest -q tests/check_model_examples.py.

Install both model distributions, either editable or as wheels.
"""
import importlib
import math
from pathlib import Path

import manifold3d
import pytest

import anchorscad_models
import anchorscad as ad
from anchorscad.renderer import render
from pythonopenscad.m3dapi import M3dRenderer


HELPERS = {
    "cases.esp32_generic.esp32_wps:PcbMountingHole:default",
    "fan.housing.austwood:HoleLocations:default",
    "screws.holes:CountersinkAccessHole:default",
}


def examples():
    # Both distributions contribute to the namespace. A wheel installation
    # shares a directory, while editable installations use two import roots.
    roots = {Path(path).resolve() for path in anchorscad_models.__path__}
    sources = sorted((source.relative_to(root.parent), source)
                     for root in roots for source in root.rglob("*.py"))
    for relative, source in sources:
        parts = relative.with_suffix("").parts
        if any(part.endswith(".old") for part in parts):
            continue
        module = ".".join(parts).removesuffix(".__init__")
        if module == "anchorscad_models.toys.steinmanzachary":
            continue  # Unfinished ShapeName template, tested separately below.
        mod = importlib.import_module(module)
        assert Path(mod.__file__).resolve() == source, module
        for cls in dict.fromkeys(ad.find_all_shape_classes(mod)):
            for key in cls.examples():
                name = f"{module.removeprefix('anchorscad_models.')}:{cls.__name__}:{key}"
                yield pytest.param(cls, key, name, id=name)


@pytest.mark.xfail(raises=TypeError, strict=True, reason="Unfinished ShapeName template")
def test_unfinished_template():
    importlib.import_module("anchorscad_models.toys.steinmanzachary")


@pytest.mark.parametrize("cls,key,name", examples())
def test_model_example(cls, key, name, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    maker, _ = cls.example(key)
    result = render(maker, initial_attrs=ad.ModelAttributes(material=ad.DEFAULT_EXAMPLE_MATERIAL))
    assert str(result.rendered_shape).strip()
    if name in HELPERS:
        assert not result.parts
        return
    assert result.parts
    bracket = name.startswith("homewares.banister_bracket:BanisterBracket:")
    if bracket:
        # The transparent outer cage contributes no printable volume.
        assert {part[0] for part in result.parts} >= {"left", "right"}
    for part, shape in result.parts.items():
        solid = shape.renderObj(M3dRenderer()).get_solid_manifold()
        assert solid.status() == manifold3d.Error.NoError, part
        if bracket and part == ("default", "physical"):
            assert solid.is_empty()
            continue
        if name == "homewares.banister_bracket:HookSpacer:angled" and solid.is_empty():
            pytest.xfail("Existing cut-plane debug example produces an empty clipping solid")
        assert not solid.is_empty(), part
        volume = solid.volume()
        if name == "homewares.citrus_juicer:CitrusJuicer:default":
            assert len(solid.decompose()) == 1, "Detached spout or reamer"
        assert math.isfinite(volume) and volume > 0, part
