"""Model choices, source documents and geometry builds without UI operations."""
from dataclasses import dataclass, field
import json
from typing import TYPE_CHECKING
from uuid import uuid4

from .discovery import Document, discover
from .glb import load_glb
from .scene import Scene, load_scene, load_stl, split_build
from .selection import model_keys
from .worker import PythonWorker

if TYPE_CHECKING:
    from .history import DocumentState


@dataclass(frozen=True)
class Choice:
    label: str
    index: int | None = None
    example: str | None = None
    mesh: Scene | None = None


@dataclass(eq=False)
class Source:
    doc: Document
    choices: dict[str, Choice]
    worker: PythonWorker | None = None
    loaded: dict = field(default_factory=dict)
    selected: str | None = None
    id: str = field(default_factory=lambda: uuid4().hex)
    record: "DocumentState | None" = None

    def scene(self, token):
        choice = self.choices[token]
        if choice.mesh:
            return choice.mesh
        if self.worker.process.poll() is not None:
            raise ValueError("This restored Python file is offline. Close and reopen it to trust new builds.")
        return self.worker.scene(choice.index, choice.example)

    def pick(self, index, token=None):
        """Return the choice for a model, keeping ``token`` when it is one of its examples."""
        if token not in self.choices or self.choices[token].index != index:
            matches = [k for k, c in self.choices.items() if c.index == index]
            if not matches:
                raise ValueError("This shape has no renderable examples")
            token = next((k for k in matches if self.choices[k].example == "default"), matches[0])
        return token

    def close(self):
        if self.worker:
            self.worker.close()


def python_source(worker):
    doc = worker.doc
    choices = {}
    for index, (model, key) in enumerate(zip(doc.models, model_keys(doc))):
        for example in model.examples or (None,):
            label = model.name if example is None else f"{model.name} / {example}"
            if key.rsplit(":", 1)[1] != "1":
                label += " #" + key.rsplit(":", 1)[1]
            choices[json.dumps([key, example])] = Choice(label, index, example)
    return Source(doc, choices, worker)


def first_build(worker, *, index, saved):
    """Build the model that will probably open. Runs on a thread, so it only reads."""
    worker.connect()
    source = python_source(worker)
    token = saved.get("model")
    if index is None:
        index = source.choices[token].index if token in source.choices else source.doc.default_index
    if not 0 <= index < len(source.doc.models):
        return source, None  # Installing the source reports this.
    token = source.pick(index, token)
    return source, (token, source.scene(token))


def rebuild(worker, *, tokens, previous=None):
    """Build a snapshot of the open models without reading live UI state."""
    if previous is None:
        worker.connect()
        source, ready = python_source(worker), {}
    else:
        source, ready = previous
    for token in tokens:
        if token in source.choices and token not in ready:
            ready[token] = source.scene(token)
    return source, ready


def read_source(path, python=None, *, trusted=False):
    if path.suffix.lower() == ".py":
        return python_source(PythonWorker(path, python, trust_python=trusted))
    doc = discover(path)
    if doc.kind == "3MF":
        scenes = split_build(load_scene(path))
    else:
        scenes = {"main": (load_glb if doc.kind == "GLB" else load_stl)(path)}
    return Source(doc, {k: Choice(path.stem if len(scenes) == 1 else f"{i}. {s.name}", mesh=s)
                        for i, (k, s) in enumerate(scenes.items(), 1)})
