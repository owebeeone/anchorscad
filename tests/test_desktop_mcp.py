"""MCP protocol smoke test against a separate desktop process."""
import asyncio
import base64
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


def test_desktop_without_mcp_sdk(tmp_path):
    pytest.importorskip("gryth_pyrolyze")
    pytest.importorskip("pyrolyze_qt6")
    script = """
import sys
from pathlib import Path
sys.modules["mcp"] = None
from anchorscad_desktop.desktop import desktop
with desktop(Path(sys.argv[1]), directory=Path(sys.argv[2])) as (desk, root):
    assert desk.mcp.instance_name == "Spindle"
    assert desk.mcp.config.directory == Path.home() / ".anchorscad" / "viewers"
    assert not desk.mcp.enabled and desk.mcp.worker is None
    assert "anchorscad_desktop.mcp_tools" not in sys.modules
    assert not desk.mcp.start()
    assert not desk.mcp.enabled and desk.mcp.worker is None
    assert "mcp extra" in desk.mcp.status.get()[2]
    assert desk.mcp.setup_required and desk.mcp.config.help_url.endswith("/docs/EnablingMCP.md")
"""
    sample = Path(__file__).parents[1] / "dev-docs/viewer-samples/Spindle.3mf"
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", HOME=str(tmp_path), USERPROFILE=str(tmp_path))
    subprocess.run([sys.executable, "-c", script, str(sample), str(tmp_path)], env=env,
                   check=True, timeout=30)


def test_mcp_desktop(tmp_path):
    pytest.importorskip("mcp")
    pytest.importorskip("gryth_pyrolyze")
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    sample = Path(__file__).parents[1] / "dev-docs/viewer-samples/Spindle.3mf"
    first = tmp_path / "first.3mf"
    first.write_bytes(sample.read_bytes())
    (tmp_path / "second.3mf").write_bytes(first.read_bytes())
    params = StdioServerParameters(command=sys.executable,
        args=["-m", "anchorscad_desktop.mcp_server", str(first), "--state-dir", str(tmp_path/"state")],
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})

    async def exercise():
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            handshake = await client.initialize()
            assert handshake.serverInfo.name == "AnchorSCAD"
            tools = [tool.name for tool in (await client.list_tools()).tools]
            assert len(tools) == len(set(tools))
            assert set(tools) >= {
                "list_themes", "get_theme", "set_theme", "grip_graph",
                "list_models", "open_mesh", "show_model", "new_view", "detach_view",
                "dock_view", "arrange_views", "inspect_view", "set_parts", "set_camera",
                "set_display", "history", "capture_view",
            }
            assert "open_trusted_model" not in tools

            async def call(name, **args):
                result = await client.call_tool(name, args)
                assert not result.isError, result.content
                data = result.structuredContent
                return data.get("result", data) if data else json.loads(result.content[0].text)

            themes = await call("list_themes")
            assert await call("get_theme") in themes
            assert (await call("set_theme", theme="dark"))["label"] == "Graphite Dark"
            solar = await call("set_theme", theme="Solarized Light")
            assert solar in themes and solar["id"] == "solar"
            assert (await client.call_tool("set_theme", {"theme": "unknown"})).isError
            assert await call("get_theme") == solar
            model = (await call("list_models"))[0]
            view = model["views"][0]
            assert (await call("grip_graph"))["contexts"]
            info = await call("inspect_view", **view)
            assert len(info["parts"]) == 11
            await call("set_parts", **view, action="isolate", paths=[info["parts"][0]["path"]])
            assert sum(p["visible"] for p in (await call("inspect_view", **view))["parts"]) == 1
            assert await call("history", action="undo")
            assert (await call("inspect_view", **view))["parts"] == info["parts"]
            await call("set_camera", **view, zoom_steps=1)
            await call("set_display", **view, settings={"axes": True})
            changed = await call("inspect_view", **view)
            assert changed["display"]["axes"] and changed["camera"] != info["camera"]
            png = await client.call_tool("capture_view", view)
            assert not png.isError and base64.b64decode(png.content[0].data).startswith(b"\x89PNG")
            opened = await call("open_mesh", filename="second.3mf")
            assert len(opened) == 2
            second = opened[1]["views"][0]
            clone = await call("new_view", **second)
            assert (await call("detach_view", **clone))["detached"]
            assert (await client.call_tool("arrange_views", {"targets": [view, clone]})).isError
            assert not (await call("dock_view", **clone))["detached"]
            for layout in ("columns", "rows", "grid", "tabs"):
                result = await call("arrange_views", targets=[view, second, clone], layout=layout)
                assert len({item["region"] for item in result["views"]}) == (1 if layout == "tabs" else 3)
            # A copy of a detached viewer docks in the pane that viewer came from.
            assert (await call("detach_view", **clone))["detached"]
            copy = await call("new_view", **clone)
            assert not (await call("dock_view", **copy))["detached"]
            assert not (await call("dock_view", **clone))["detached"]
            assert await call("show_model", source_id=model["source_id"], index=0) == view
            for filename in ("../escape.3mf", "unsafe.py"):
                assert (await client.call_tool("open_mesh", {"filename": filename})).isError
            assert (await client.call_tool("inspect_view", dict(view, revision="stale"))).isError

    asyncio.run(asyncio.wait_for(exercise(), timeout=50))


@pytest.mark.parametrize("desktop_cli", [False, True], ids=["dedicated", "desktop"])
def test_async_http_discovery(tmp_path, desktop_cli):
    pytest.importorskip("mcp")
    import httpx
    import secrets
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from gryth_pyrolyze.mcp_registry import discover, local_token

    sample = Path(__file__).parents[1] / "dev-docs/viewer-samples/Spindle.3mf"
    folder = tmp_path / "custom discovery"
    token = secrets.token_urlsafe(32)
    trusted = tmp_path / "Coupling.py"
    trusted.write_bytes(sample.with_name("Coupling.py").read_bytes())
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", ANCHORSCAD_MCP_TOKEN=token,
               USERPROFILE=str(tmp_path), HOME=str(tmp_path))
    cli = (sys.executable, "-m", "anchorscad_desktop.mcp_server")
    if desktop_cli:
        env.pop("ANCHORSCAD_MCP_TOKEN")
        launch = "from anchorscad_desktop.desktop import main; main()"
        flags = ("--mcp", "--state-dir", str(tmp_path / "desktop state"))
    else:
        launch = "import runpy; runpy.run_module('anchorscad_desktop.mcp_server', run_name='__main__')"
        flags = ("--http", "--trust-model", str(trusted))

    async def scan(name):
        scanner = await asyncio.create_subprocess_exec(
            *cli, "--list-viewers", "--json", "--discovery-dir", str(folder), "--instance-name", name,
            env=env, stdout=asyncio.subprocess.PIPE)
        data, _ = await scanner.communicate()
        assert scanner.returncode == 0
        return json.loads(data)

    async def exercise():
        proc = await asyncio.create_subprocess_exec(
            # Windows venv launchers can start the actual interpreter as a child.
            sys.executable, "-c", "import os; print(os.getpid(), flush=True); " + launch,
            *flags, "--discovery-dir", str(folder),
            "--instance-name", "Gear assembly", str(sample), env=env, stdout=asyncio.subprocess.PIPE)
        try:
            for _ in range(200):
                if proc.returncode is not None or list(folder.glob("*.json")):
                    break
                await asyncio.sleep(.1)
            entries = list(discover(folder))
            entry, = entries
            assert entry["pid"] == int(await proc.stdout.readline())
            assert entry["instance_name"] == "Gear assembly"
            assert entry["metadata"] == {"initial_model": sample.name}
            assert await scan("gear") == []
            assert await scan("Gear assembly") == entries
            assert not (tmp_path / ".anchorscad/viewers").exists()
            assert not any("token" in field or "secret" in field for field in entry)
            credential = local_token(folder, entry["instance_id"]) if desktop_cli else token
            if credential in json.dumps(entries):
                pytest.fail("Viewer listing contains a credential")
            endpoint = entry["endpoint"]
            assert endpoint.startswith("http://127.0.0.1:")
            async with httpx.AsyncClient(trust_env=False) as client:
                assert (await client.get(endpoint)).status_code == 401
                client.headers.update({"Authorization": "Bearer " + credential})
                assert (await client.get(endpoint, headers={"Origin": "https://example.org"})).status_code == 403
                async with streamable_http_client(endpoint, http_client=client) as (r, w, _):
                    async with ClientSession(r, w) as session:
                        await session.initialize()
                        models = await session.call_tool("list_models")
                        view = models.structuredContent["result"][0]["views"][0]
                        details = await session.call_tool("inspect_view", view)
                        assert len(details.structuredContent["parts"]) == 11
                        changed = await session.call_tool("set_theme", {"theme": "Solarized Light"})
                        assert not changed.isError and changed.structuredContent["id"] == "solar"
                        current = await session.call_tool("get_theme")
                        assert current.structuredContent == changed.structuredContent
                        if desktop_cli:
                            assert "open_trusted_model" not in {t.name for t in (await session.list_tools()).tools}
                        else:
                            opened = await session.call_tool("open_trusted_model")
                            assert not opened.isError, opened.content
                            assert any(row["file"] == "Coupling.py" and row["views"]
                                       for row in opened.structuredContent["result"])
                            trusted.write_text("# changed")
                            assert (await session.call_tool("open_trusted_model")).isError
        finally:
            if proc.returncode is None:
                proc.kill()
            await proc.wait()

        assert list(folder.glob("*.json"))
        assert await asyncio.gather(scan("Gear assembly"), scan("Gear assembly")) == [[], []]
        assert not list(folder.iterdir())

    asyncio.run(asyncio.wait_for(exercise(), timeout=45))


def test_live_settings_switch(tmp_path, monkeypatch):
    pytest.importorskip("mcp")
    pytest.importorskip("gryth_pyrolyze")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.delenv("ANCHORSCAD_MCP_TOKEN", raising=False)
    script = """
import sys
from pathlib import Path
from PySide6.QtWidgets import QCheckBox, QApplication
from PySide6.QtCore import QTimer
from anchorscad_desktop.desktop import desktop
from gryth_pyrolyze import mcp_registry as registry
directory = Path(sys.argv[1])
folder = directory / 'custom registry'
with desktop(Path(sys.argv[2]), directory=directory, discovery_dir=folder,
             instance_name="Workshop A") as (desk, root):
    def steps():
        yield
        assert not desk.mcp.enabled and desk.mcp.worker is None
        assert not list(registry.discover(folder))
        desk.settings()
        yield
        yield
        def toggle():
            check = next((w for w in QApplication.allWidgets()
                          if w.isVisible() and w.objectName() == 'desktop.mcp-enabled'), None)
            assert check is not None, (desk.errors, [w.objectName() for w in QApplication.allWidgets() if isinstance(w, QCheckBox)])
            return check
        for cycle in range(2):
            assert not toggle().isChecked()
            toggle().click()
            yield
            while desk.mcp.status.get()[1]:
                yield
            assert toggle().isChecked(), desk.mcp.status.get()
            entry, = registry.discover(folder, "Workshop A")
            assert not list(registry.discover(folder, "Workshop B"))
            assert entry["metadata"]["initial_model"] == Path(sys.argv[2]).name
            if cycle:
                assert previous != entry["instance_id"]
            previous = entry["instance_id"]
            token = registry.local_token(folder, entry['instance_id'])
            assert token and not desk.host.caption_glow
            if cycle == 0:
                import asyncio, httpx, threading
                from mcp import ClientSession
                from mcp.client.streamable_http import streamable_http_client
                release = threading.Event()
                connected = threading.Event()
                async def connect():
                    headers = {"Authorization": "Bearer " + token}
                    async with httpx.AsyncClient(headers=headers, trust_env=False) as client:
                        async with streamable_http_client(entry["endpoint"], http_client=client) as (r,w,_):
                            async with ClientSession(r,w) as session:
                                await session.initialize()
                                models = await session.call_tool("list_models")
                                assert models.structuredContent["result"][0]["file"] == Path(sys.argv[2]).name
                                connected.set()
                                await asyncio.to_thread(release.wait, 6)
                thread = threading.Thread(target=asyncio.run, args=(connect(),))
                thread.start()
                while not desk.host.caption_glow and thread.is_alive():
                    yield
                def lights():
                    return [w for w in QApplication.allWidgets()
                            if w.objectName() == "desktop.caption-glow" and w.isVisible()]
                yield
                assert len(lights()) == 1
                view = next(iter(next(iter(desk.files.values())).loaded.values()))[0]
                assert desk.float_view(view, True)
                yield
                yield
                assert len({w.window() for w in lights()}) == 2
                release.set()
                while thread.is_alive() or desk.host.caption_glow:
                    yield
                yield
                assert connected.is_set() and not lights()
                assert not desk.float_view(view, False)
                yield
            toggle().click()
            yield
            while desk.mcp.status.get()[1]:
                yield
            assert not list(folder.iterdir())
            assert len(desk.files)==1 and not desk.errors
    results=[]
    actions=steps()
    def tick():
        try:
            next(actions)
        except BaseException as exc:
            results.append(exc)
            root.host.app.quit()
    timer=QTimer()
    timer.timeout.connect(tick)
    timer.start(200)
    desk.host.module.run(root,desk.host,20)
    timer.stop()
    assert results
    if not isinstance(results[0],StopIteration):
        raise results[0]
"""
    sample = Path(__file__).parents[1] / "dev-docs/viewer-samples/Spindle.3mf"
    subprocess.run([sys.executable, "-c", script, str(tmp_path), str(sample)], check=True, timeout=30)


def test_workspace_controls(tmp_path):
    pytest.importorskip("gryth_pyrolyze.mcp_workspace")
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    sample = Path(__file__).parents[1] / "dev-docs/viewer-samples/Spindle.3mf"
    params = StdioServerParameters(command=sys.executable,
        args=["-m", "anchorscad_desktop.mcp_server", str(sample), "--state-dir", str(tmp_path)],
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})

    async def exercise():
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()

            async def call(name, **args):
                result = await client.call_tool(name, args)
                assert not result.isError, result.content
                data = result.structuredContent
                return data.get("result", data)

            async def wait_button(tab, key):
                for _ in range(35):
                    rows = await call("list_buttons", tab_id=tab)
                    if any(b["id"] == key and b["enabled"] for b in rows):
                        return
                    await asyncio.sleep(.05)
                raise AssertionError((key, rows))

            async def snapshot(**args):
                for _ in range(25):
                    result = await client.call_tool("capture_window", args)
                    if not result.isError:
                        assert base64.b64decode(result.content[0].data).startswith(b"\x89PNG")
                        return
                    await asyncio.sleep(.05)
                raise AssertionError(result.content)

            layout = await call("inspect_workspace")
            tab = layout["active"]
            assert layout["tabs"][0]["context"] == (await call("list_models"))[0]["views"][0]
            await snapshot()
            await wait_button(tab, "assembly.tools")
            assert (await client.call_tool("press_button", dict(tab_id=tab, button_id="assembly.open"))).isError
            if not any(b["id"] == "assembly.lighting" for b in await call("list_buttons", tab_id=tab)):
                await call("press_button", tab_id=tab, button_id="assembly.tools")
            await wait_button(tab, "assembly.lighting")
            await call("press_button", tab_id=tab, button_id="assembly.lighting")
            state = await call("inspect_workspace")
            panel = next(t["tab_id"] for t in state["tabs"] if t["tool"].endswith(".lighting"))
            assert next(t["context"] for t in state["tabs"] if t["tab_id"] == panel) == layout["tabs"][0]["context"]
            await wait_button(panel, "assembly.add-light")
            await call("press_button", tab_id=panel, button_id="assembly.add-light")
            await wait_button(panel, "assembly.remove-light-2")
            state = await call("manage_tab", tab_id=panel, action="detach")
            assert state["floating"][0]["tab_id"] == panel
            await snapshot(tab_id=panel)
            assert (await client.call_tool("manage_tab", dict(tab_id=panel, action="dock",
                                                             revision=layout["revision"]))).isError
            assert not (await call("manage_tab", tab_id=panel, action="dock"))["floating"]
            await call("manage_tab", tab_id=panel, action="move", region="main")
            state = await call("manage_tab", tab_id=panel, action="split", region="main", edge="below")
            assert len([r for r in state["regions"] if r["tabs"]]) == 2
            assert (await call("manage_tab", tab_id=tab, action="focus"))["active"] == tab

    asyncio.run(asyncio.wait_for(exercise(), timeout=45))
