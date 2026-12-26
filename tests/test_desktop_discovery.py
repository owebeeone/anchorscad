import subprocess
import sys

import pytest

from anchorscad_desktop.__main__ import main
from anchorscad_desktop.discovery import discover


def load(tmp_path, source):
    path = tmp_path / "part.py"
    path.write_text(source)
    return discover(path, trust_python=True)


@pytest.mark.parametrize("suffix", ["STL", "3mf", "glb"])
def test_mesh_without_cad_imports(tmp_path, suffix):
    path = tmp_path / f"part.{suffix}"
    path.write_text("raise AssertionError")
    script = """
import sys
from anchorscad_desktop.discovery import discover
print(discover(sys.argv[1]).kind)
assert not {'anchorscad', 'pythonopenscad'} & sys.modules.keys()
"""
    assert subprocess.check_output(
        [sys.executable, "-c", script, str(path)], text=True
    ).strip() == suffix.upper()


def test_trust_and_cli_errors(tmp_path, capsys):
    path = tmp_path / "part.py"
    path.write_text("raise RuntimeError('ran script')")
    for flags, message in [([], "--trust-python"), (["--trust-python"], "ran script")]:
        with pytest.raises(SystemExit) as error:
            main([*flags, str(path)])
        assert error.value.code == 2
        assert message in capsys.readouterr().err
    with pytest.raises(FileNotFoundError):
        discover(tmp_path / "missing.stl")
    with pytest.raises(ValueError):
        discover(path.rename(tmp_path / "part.scad"))


def test_package_builders_and_refresh(tmp_path):
    folder = tmp_path / "viewer_test_package"
    folder.mkdir()
    (folder / "__init__.py").touch()
    (folder / "helper.py").write_text("from pythonopenscad import Cube")
    source = """
from pathlib import Path
from .helper import Cube
def record(text):
    with Path(__file__).with_suffix('.log').open('a') as f:
        f.write(text)
record('M')
def zebra():
    record('Z')
    return Cube(1)
def ant():
    record('A')
    return Cube(2)
MODEL = Cube(3)
PYTHONOPENSCAD_MODELS = [zebra, ant, MODEL]
"""
    doc = load(folder, source)
    log = folder / "part.log"
    assert log.read_text() == "M"
    assert doc.kind == "PythonOpenSCAD"
    assert [m.name for m in doc.models[:2]] == ["zebra", "ant"]
    assert doc.default_index == 2
    assert doc.build() is doc.models[-1].target
    first = doc.build(0)
    doc.build(1)
    assert doc.build(0) is first
    assert log.read_text() == "MZA"
    doc.path.write_text(source.replace("'Z'", "'X'"))
    with pytest.raises(PermissionError):
        doc.refresh()
    assert doc.refresh(trust_python=True).build(0) is not first
    assert log.read_text() == "MZAMX"


def test_failed_builder_retries(tmp_path):
    doc = load(tmp_path, """
from pythonopenscad import Cube
values = [Cube(1), None]
PYTHONOPENSCAD_MODELS = [lambda: values.pop()]
""")
    with pytest.raises(TypeError, match="PoscBase"):
        doc.build()
    assert doc.build() is doc.build()


SHAPES = """
import anchorscad as ad
from anchorscad import Box
@ad.shape
class Zebra(ad.Box):
    pass
@ad.shape
class Ant(ad.Box):
    pass
"""


def test_shape_discovery(tmp_path):
    doc = load(tmp_path, SHAPES)
    assert doc.kind == "AnchorSCAD"
    assert [m.name for m in doc.models] == ["Zebra", "Ant"]
    assert doc.default_index == 1
    assert "default" in doc.models[1].examples
    first = doc.build(0)
    assert type(doc.build()[1]).__name__ == "Ant"
    other = doc.models[0].examples[1]
    assert doc.build(0, other) is not first
    assert doc.build(0, "default") is first
    with pytest.raises(ValueError):
        doc.build(example="missing")


def test_legacy(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    doc = load(tmp_path, "from pythonopenscad import Cube\nMODEL = Cube(1)")
    main(["--trust-python", str(doc.path)])
    assert "MODEL [default]" in capsys.readouterr().out


@pytest.mark.parametrize("source", [
    "from anchorscad import Box",
    "MODEL = lambda: None",
    "PYTHONOPENSCAD_MODELS = []",
    "PYTHONOPENSCAD_MODELS = (1,)",
    "PYTHONOPENSCAD_MODELS = [lambda x: x]",
    "PYTHONOPENSCAD_MODELS = [42]",
    SHAPES + "\nPYTHONOPENSCAD_MODELS = [lambda: None]",
])
def test_invalid(tmp_path, source):
    with pytest.raises(ValueError):
        load(tmp_path, source)


def test_glial_across_processes(tmp_path):
    pytest.importorskip("glial")
    pytest.importorskip("grip_core")
    state = tmp_path / "state"
    part = tmp_path / "part.py"
    other = tmp_path / "other.py"
    source = """from pythonopenscad import Cube
def red(): raise AssertionError
def blue(): raise AssertionError
def green(): raise AssertionError
PYTHONOPENSCAD_MODELS = [red, blue, green]
"""
    part.write_text(source)
    other.write_text(source)

    def run(path, *flags):
        args = [sys.executable, "-m", "anchorscad_desktop", "--state-dir", str(state)]
        return subprocess.run([*args, *flags, str(path)], capture_output=True, text=True)

    def selected(path, *flags):
        result = run(path, "--trust-python", *flags)
        assert result.returncode == 0, result.stderr
        return next(line for line in result.stdout.splitlines() if "[selected]" in line)

    assert "green" in selected(part)
    assert "red" in selected(part, "--model", "0")
    assert (state / "glial.values").is_file()
    assert "green" in selected(other)
    assert "--trust-python" in run(part).stderr
    part.write_text(source.replace("red, blue", "blue, red"))
    assert "1: red" in selected(part)
    assert "blue" in selected(part, "--model", "0")
    part.write_text(source.replace("blue, ", ""))
    assert "green" in selected(part)
