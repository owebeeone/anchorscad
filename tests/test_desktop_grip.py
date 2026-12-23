"""Guard the first-party desktop application, never the CAD files it opens."""

import ast
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "src" / "anchorscad_desktop"
FORBIDDEN = {"use_state", "use_effect", "use_memo"}
# Only necessary Gryth framework adapters may have exceptions. Each key names
# one repository-relative file, source line and hook. Explain why GRIP cannot
# provide that integration. Never place application or plugin code here.
ADAPTERS = Path("src/anchorscad_desktop/_gryth_integration")
GRYTH_ALLOWLIST: dict[tuple[Path, int, str], str] = {}


def hook_violations(source, path):
    path = Path(path)
    tree = ast.parse(source, filename=str(path))
    violations = []
    for node in ast.walk(tree):
        if isinstance(node, ast.alias):
            # Reject the import itself, even if renamed or never called.
            name = node.name.rsplit(".", 1)[-1]
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            name = node.id
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
            # Also covers module aliases and references passed as callbacks.
            name = node.attr
        else:
            continue
        if name in FORBIDDEN:
            key = (path, node.lineno, name)
            if path.parent == ADAPTERS and GRYTH_ALLOWLIST.get(key, "").strip():
                continue
            violations.append(f"{path.as_posix()}:{node.lineno}: forbidden viewer hook {name}")
    return violations


def test_desktop_uses_no_local_hooks():
    files = sorted(DESKTOP.rglob("*.py"))
    assert files, "Viewer sources moved. Update the architecture check scope."
    violations = [
        error
        for path in files
        for error in hook_violations(path.read_bytes(), path.relative_to(ROOT))
    ]
    assert not violations, "\n" + "\n".join(violations)


@pytest.mark.parametrize("hook", sorted(FORBIDDEN))
@pytest.mark.parametrize(
    "snippet, line",
    [
        ("from ui import {hook}", 1),
        ("from ui import {hook} as local\nlocal()", 1),
        ("import ui.{hook} as local", 1),
        ("{hook}()", 1),
        ("import ui as app\napp.hooks.{hook}()", 2),
        ("callback = ui.{hook}", 1),
    ],
)
def test_rejects_hook_references(hook, snippet, line):
    source = snippet.format(hook=hook)
    assert hook_violations(source, "tabs/model.py") == [
        f"tabs/model.py:{line}: forbidden viewer hook {hook}"
    ]


def test_allows_grip_and_ignores_non_code():
    source = """
from grip_pyrolyze import use_grip
model = use_grip(model_grip)
# use_effect()
help_text = "ui.use_state() and use_memo()"
use_state_label = "ready"
"""
    assert hook_violations(source, "tabs/model.py") == []


def test_gryth_exceptions_are_documented_and_current():
    for (path, line, hook), reason in GRYTH_ALLOWLIST.items():
        assert path.parent == ADAPTERS and path.suffix == ".py"
        assert hook in FORBIDDEN and reason.strip()
        assert 1 <= line <= len((ROOT / path).read_bytes().splitlines())


def test_gryth_exception_is_limited_to_one_site(monkeypatch):
    adapter = ADAPTERS / "bridge.py"
    key = (adapter, 1, "use_memo")
    source = "ui.use_memo()"
    monkeypatch.setitem(GRYTH_ALLOWLIST, key, " ")
    assert hook_violations(source, adapter)
    monkeypatch.setitem(GRYTH_ALLOWLIST, key, "Gryth adapter test fixture")
    assert not hook_violations(source, adapter)
    assert hook_violations("\n" + source, adapter)
    assert hook_violations("ui.use_effect()", adapter)
    assert hook_violations(source, adapter.with_name("other.py"))
    plugin = Path("src/anchorscad_desktop/plugins/bridge.py")
    monkeypatch.setitem(GRYTH_ALLOWLIST, (plugin, 1, "use_memo"), "invalid scope")
    assert hook_violations(source, plugin)


def test_no_native_qt_in_application():
    """Native event loops, widgets, dialogs and painting belong to the provider."""
    errors = []
    for path in DESKTOP.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf8"))):
            if isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            elif isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            else:
                continue
            for name in names:
                if name.startswith(("PySide", "PyQt", "qtpy", "shiboken")):
                    errors.append(f"{path}:{node.lineno}: native Qt dependency {name}")
    assert not errors, "\n".join(errors)
