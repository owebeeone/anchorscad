"""One trusted Python document per interpreter. JSON and numeric buffers only."""
import base64
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import traceback

from .discovery import Document, Model, discover


def interpreter(value=None):
    path = Path(value or sys.executable).expanduser().absolute()
    if path.is_dir():
        path /= "Scripts/python.exe" if os.name == "nt" else "bin/python"
    if path.name.lower() == "pythonw.exe":
        path = path.with_name("python.exe")
    if not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError(f"Python not found at {path}. Choose a venv folder or Python executable.")
    # Resolving symlinks would silently bypass POSIX venv configuration.
    return path


def encode(scene):
    def buffer(array):
        return base64.b64encode(array).decode("ascii") if array is not None else None

    return dict(name=scene.name, revision=scene.revision, annotations=scene.annotations, parts=[
        dict(path=p.path, labels=p.labels, component=p.component, printable=p.printable, material=vars(p.material),
             vertices=buffer(p.mesh.vertices), faces=buffer(p.mesh.faces),
            colours=buffer(p.mesh.colours), normals=buffer(p.mesh.normals)) for p in scene.parts
    ])


def decode(path, data):
    from dataclasses import replace

    import numpy as np
    from .scene import Scene, Material, mesh_part

    def array(value, dtype):
        if value is None:
            return None
        return np.frombuffer(base64.b64decode(value, validate=True), dtype=dtype).reshape(-1, 3)

    parts = tuple(
        replace(mesh_part(p["path"][-1], p["labels"][-1], Material(**p["material"]),
                          array(p["vertices"], np.float64), array(p["faces"], np.uint32),
                          p["printable"], array(p.get("colours"), np.uint8),
                          array(p.get("normals"), np.float32)),
                path=tuple(p["path"]), labels=tuple(p["labels"]), component=p.get("component"))
        for p in data["parts"])
    if not parts or not any(p.printable for p in parts):
        raise ValueError("Expected printable solid geometry")
    return Scene(path, data["name"], parts, data["revision"], data.get("annotations"))


def serve():
    # Keep model prints and native library diagnostics off the protocol pipe.
    output = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    source = sys.stdin
    sys.stdin = open(os.devnull)
    doc = session = None
    for line in source:
        try:
            request = json.loads(line)
            if "path" in request:
                doc = discover(request["path"], trust_python=True)
                result = dict(kind=doc.kind, models=[(m.name, m.examples) for m in doc.models])
            elif "drop" in request:
                doc._cache.pop(tuple(request["drop"]), None)
                result = {}
            else:
                from pythonopenscad import RenderSession
                from .scene import python_scene
                # The examples of one file have most shapes in common.
                session = session or RenderSession()
                key = request["index"], request["example"]
                try:
                    result = encode(python_scene(doc, *key, session))
                except (Exception, SystemExit):
                    doc._cache.pop(key, None)
                    raise
            response = {"result": result}
        except (Exception, SystemExit) as exc:
            response = {"error": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc()}
        output.write(json.dumps(response, allow_nan=False).encode() + b"\n")
        output.flush()


class PythonFailure(ValueError):
    """Keep the full local diagnostic separate from the short API error."""

    def __init__(self, message, traceback_text, output):
        super().__init__(message)
        self.report = traceback_text
        if output:
            self.report += "\n\nPython output\n" + output


class PythonWorker:
    """With ``wait=False`` the file loads while the caller works. Call ``connect`` for its models."""

    def __init__(self, path, python=None, *, trust_python=False, wait=True):
        if not trust_python:
            raise PermissionError("Python executes code with your privileges. Use --trust-python only for trusted files.")
        self.python = interpreter(python)
        path = Path(path).resolve(strict=True)
        command = ("import sys; sys.path.insert(0, sys.argv.pop(1)); "
                   "from anchorscad_desktop.worker import serve; sys.path.pop(0); serve()")
        self.log = tempfile.TemporaryFile()
        try:
            self.process = subprocess.Popen(
                [str(self.python), "-I", "-u", "-c", command, str(Path(__file__).resolve().parents[1])],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log, cwd=path.parent,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.path = path
            self.send(path=str(path))
            if wait:
                self.connect()
        except BaseException:
            self.close()
            raise

    def connect(self):
        """Finish loading the file and return its document."""
        info = self.receive()
        self.doc = Document(self.path, info["kind"], tuple(
            Model(name, None, tuple(examples)) for name, examples in info["models"]))
        return self.doc

    def request(self, **message):
        self.send(**message)
        return self.receive()

    def send(self, **message):
        try:
            self.process.stdin.write(json.dumps(message).encode() + b"\n")
            self.process.stdin.flush()
        except OSError:
            pass  # The process has stopped. Reading its reply reports why.

    def receive(self):
        proc = self.process
        with ThreadPoolExecutor(max_workers=1) as pool:
            try:
                reply = pool.submit(proc.stdout.readline).result(timeout=120)
            except TimeoutError:
                proc.kill()
                raise ValueError(f"{self.python} timed out. Unload the file and try again.") from None
        if not reply:
            detail = self.output()
            raise PythonFailure(f"{self.python} stopped. Check the interpreter and its dependencies. {detail[-1500:]}",
                                "Python stopped before replying.", detail)
        data = json.loads(reply)
        if "error" in data:
            hint = ""
            if data["error"].startswith("ModuleNotFoundError"):
                hint = "\nChoose an environment containing this module and the model dependencies."
            raise PythonFailure(f"{self.python}\n{data['error']}{hint}",
                                data["traceback"] + hint, self.output())
        return data["result"]

    def output(self):
        self.log.seek(0)
        return self.log.read().decode(errors="replace")

    def scene(self, index, example):
        return decode(self.doc.path, self.request(index=index, example=example))

    def close(self):
        proc = getattr(self, "process", None)
        if proc and not proc.stdin.closed:
            proc.stdin.close()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            proc.stdout.close()
        self.log.close()
