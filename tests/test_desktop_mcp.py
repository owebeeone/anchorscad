"""MCP protocol smoke test against a separate desktop process."""
import asyncio
import base64
import json
import os
from pathlib import Path
import sys

import pytest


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
            await client.initialize()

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
            assert await call("show_model", source_id=model["source_id"], index=0) == view
            for filename in ("../escape.3mf", "unsafe.py"):
                assert (await client.call_tool("open_mesh", {"filename": filename})).isError
            assert (await client.call_tool("inspect_view", dict(view, revision="stale"))).isError

    asyncio.run(asyncio.wait_for(exercise(), timeout=50))


def test_async_http_discovery(tmp_path):
    pytest.importorskip("mcp")
    import httpx
    import secrets
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from anchorscad_desktop.viewer_registry import discover

    sample = Path(__file__).parents[1] / "dev-docs/viewer-samples/Spindle.3mf"
    folder = tmp_path / ".anchorscad/viewers"
    token = secrets.token_urlsafe(32)
    trusted = tmp_path / "Coupling.py"
    trusted.write_bytes(sample.with_name("Coupling.py").read_bytes())
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", ANCHORSCAD_MCP_TOKEN=token,
               USERPROFILE=str(tmp_path), HOME=str(tmp_path))
    cli = (sys.executable, "-m", "anchorscad_desktop.mcp_server")

    async def exercise():
        proc = await asyncio.create_subprocess_exec(*cli, "--http", "--trust-model", str(trusted), "--key", "gear", str(sample), env=env)
        try:
            for _ in range(200):
                if proc.returncode is not None or list(folder.glob("*.json")):
                    break
                await asyncio.sleep(.1)
            entries = list(discover(folder))
            assert len(entries) == 1 and entries[0]["key"] == "gear"
            assert token not in json.dumps(entries)
            endpoint = entries[0]["endpoint"]
            async with httpx.AsyncClient(trust_env=False) as client:
                assert (await client.get(endpoint)).status_code == 401
                client.headers.update({"Authorization": "Bearer " + token})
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

        async def scan():
            scanner = await asyncio.create_subprocess_exec(*cli, "--list-viewers", "--json",
                env=env, stdout=asyncio.subprocess.PIPE)
            data, _ = await scanner.communicate()
            assert scanner.returncode == 0 and json.loads(data) == []

        assert list(folder.glob("*.json"))
        await asyncio.gather(scan(), scan())
        assert not list(folder.glob("*.json")) and not list(folder.glob("*.lock"))

    asyncio.run(asyncio.wait_for(exercise(), timeout=45))


def test_registry_scans_and_cleanup(tmp_path):
    pytest.importorskip("mcp")
    from anchorscad_desktop.viewer_registry import register, discover, _locked
    with register(tmp_path, "http://127.0.0.1:3001/mcp", "a.stl", "same") as a:
        with register(tmp_path, "http://127.0.0.1:3002/mcp", "b.stl", "same") as b:
            assert {e["instance_id"] for e in discover(tmp_path, "same")} == {a["instance_id"], b["instance_id"]}
            assert not list(discover(tmp_path, "different"))
        assert list(discover(tmp_path)) == [a]
    assert not list(tmp_path.iterdir())
    lock = tmp_path / ("f"*32 + ".lock")
    lock.touch()
    with _locked(lock, owner=False) as first, _locked(lock, owner=False) as second:
        assert first and second
    unknown = tmp_path / ("c"*32 + ".json")
    unknown.write_text("{}")
    assert not list(discover(tmp_path))
    assert unknown.exists()

def test_live_settings_switch(tmp_path, monkeypatch):
    pytest.importorskip("mcp")
    pytest.importorskip("gryth_pyrolyze")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    script = """
import sys
from pathlib import Path
from PySide6.QtWidgets import QCheckBox, QApplication
from PySide6.QtCore import QTimer
from anchorscad_desktop.desktop import desktop
from anchorscad_desktop import viewer_registry as registry
directory = Path(sys.argv[1])
registry.registry_dir = lambda: directory / 'viewers'
with desktop(Path(sys.argv[2]), directory=directory) as (desk, root):
    def steps():
        yield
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
            entry, = registry.discover(registry.registry_dir())
            token = registry.local_token(entry['instance_id'])
            assert token and not desk.host.caption_glow
            if cycle == 0:
                import asyncio, httpx, threading
                from mcp import ClientSession
                from mcp.client.streamable_http import streamable_http_client
                release = threading.Event()
                async def connect():
                    headers = {"Authorization": "Bearer " + token}
                    async with httpx.AsyncClient(headers=headers, trust_env=False) as client:
                        async with streamable_http_client(entry["endpoint"], http_client=client) as (r,w,_):
                            async with ClientSession(r,w) as session:
                                await session.initialize()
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
                assert not lights()
                assert not desk.float_view(view, False)
                yield
            toggle().click()
            yield
            while desk.mcp.status.get()[1]:
                yield
            assert not list(registry.registry_dir().iterdir())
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
    import subprocess
    sample = Path(__file__).parents[1] / "dev-docs/viewer-samples/Spindle.3mf"
    subprocess.run([sys.executable, "-c", script, str(tmp_path), str(sample)], check=True, timeout=30)
