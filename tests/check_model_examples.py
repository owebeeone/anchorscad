"""Explicit full model sweep. Run python -m pytest -q tests/check_model_examples.py.

Use an editable model checkout and Core. Set OPENSCAD to the CLI executable
if it is not on PATH and the Minkowski example should be meshed too.
"""
import importlib
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys

import manifold3d
import pytest
from stl import mesh

# Core also contributes to the anchorscad_models namespace.
SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))
import anchorscad as ad
from anchorscad.renderer import render
from pythonopenscad.m3dapi import M3dRenderer


HELPERS = {
    "cases.esp32_generic.esp32_wps:PcbMountingHole:default",
    "fan.housing.austwood:HoleLocations:default",
    "screws.holes:CountersinkAccessHole:default",
}


def examples():
    for source in sorted((SRC / "anchorscad_models").rglob("*.py")):
        parts = source.relative_to(SRC).with_suffix("").parts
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
    for part, shape in result.parts.items():
        if name == "tutorial.operations:SquareSphereOperation:minkowski":
            # Python OpenSCAD's Manifold backend does not implement Minkowski sums.
            cli = os.getenv("OPENSCAD") or shutil.which("openscad")
            if not cli:
                pytest.skip("SCAD generated, OpenSCAD required to mesh Minkowski")
            shape.write("model.scad")
            subprocess.run([cli, "-o", "model.stl", "model.scad"], check=True, timeout=180)
            volume = mesh.Mesh.from_file("model.stl").get_mass_properties()[0]
        else:
            solid = shape.renderObj(M3dRenderer()).get_solid_manifold()
            assert solid.status() == manifold3d.Error.NoError, part
            assert not solid.is_empty(), part
            volume = solid.volume()
            if name == "homewares.citrus_juicer:CitrusJuicer:default":
                assert len(solid.decompose()) == 1, "Detached spout or reamer"
        assert math.isfinite(volume) and volume > 0, part
