"""Single-file dispatch and lazy model discovery for trusted Python files."""

import inspect
import sys
from contextlib import contextmanager
from dataclasses import dataclass, field
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import ModuleType
from uuid import uuid4

MESH_SUFFIXES = (".stl", ".3mf", ".glb")


@dataclass(frozen=True)
class Model:
    name: str
    target: object
    examples: tuple[str, ...] = ()


@dataclass
class Document:
    path: Path
    kind: str
    models: tuple[Model, ...] = ()
    _module: ModuleType | None = field(default=None, repr=False)
    _cache: dict = field(default_factory=dict, init=False, repr=False)

    @property
    def default_index(self):
        return len(self.models) - 1 if self.models else None

    def refresh(self, *, trust_python=False):
        """Return a new revision with an empty cache, preserving this one."""
        return discover(self.path, trust_python=trust_python)

    def build(self, index=None, example=None):
        """Return a PoscBase or Core's (maker, shape) pair. Indices start at zero."""
        if self._module is None:
            raise ValueError("Mesh files have no Python models")
        if index is None:
            index = self.default_index
        if not 0 <= index < len(self.models):
            raise IndexError(index)
        model = self.models[index]
        if self.kind == "AnchorSCAD":
            if example is None:
                example = "default"
            if example not in model.examples:
                raise ValueError(f"Unknown example: {example}")
        elif example is not None:
            raise ValueError("PythonOpenSCAD models have no shape examples")

        key = index, example
        if key not in self._cache:
            with _imports(self.path, self._module):
                if self.kind == "AnchorSCAD":
                    result = model.target.example(example)
                else:
                    from pythonopenscad.base import PoscBase

                    result = model.target
                    if not isinstance(result, PoscBase):
                        result = result()
                    if not isinstance(result, PoscBase):
                        raise TypeError(f"{model.name} did not return a PoscBase")
            self._cache[key] = result
        return self._cache[key]


def _package(path):
    parent = path.parent
    parts = []
    while parent != parent.parent and (parent / "__init__.py").is_file():
        parts.insert(0, parent.name)
        parent = parent.parent
    return parent, parts


@contextmanager
def _imports(path, module):
    # Register the exact file for decorators and inspect, including during builds.
    old_path = sys.path[:]
    root, _ = _package(path)
    sys.path.insert(0, str(root))
    sys.modules[module.__name__] = module
    try:
        yield
    finally:
        sys.path[:] = old_path
        sys.modules.pop(module.__name__, None)


def _load(path):
    _, parts = _package(path)
    name = ".".join([*parts, "_anchorscad_" + uuid4().hex])
    spec = spec_from_file_location(name, path)
    module = module_from_spec(spec)
    with _imports(path, module):
        # Read fresh source even for same-size edits within a bytecode timestamp.
        exec(compile(path.read_bytes(), str(path), "exec"), vars(module))
    return module


def _models(module):
    try:
        from anchorscad.core import find_all_shape_classes
    except ModuleNotFoundError as exc:
        if exc.name != "anchorscad":
            raise
        find_all_shape_classes = lambda _: ()  # A PythonOpenSCAD-only venv.
    from pythonopenscad.base import PoscBase

    # Core uses dir(), so recover definition order from the module namespace.
    shapes = {id(cls): cls for cls in find_all_shape_classes(module)}
    namespace = vars(module)
    explicit = "PYTHONOPENSCAD_MODELS" in namespace
    legacy = isinstance(namespace.get("MODEL"), PoscBase)
    if shapes:
        if explicit or legacy:
            raise ValueError("Conflicting AnchorSCAD and PythonOpenSCAD models")
        ordered = []
        for value in namespace.values():
            if shapes.pop(id(value), None) is not None:
                examples = tuple(value.examples()) if hasattr(value, "examples") else ()
                ordered.append(Model(value.__name__, value, examples))
        return "AnchorSCAD", tuple(ordered)

    if explicit:
        entries = namespace["PYTHONOPENSCAD_MODELS"]
        if not isinstance(entries, list) or not entries:
            raise ValueError("PYTHONOPENSCAD_MODELS must be a nonempty list")
    elif legacy:
        entries = [namespace["MODEL"]]
    else:
        raise ValueError("No AnchorSCAD shapes or PythonOpenSCAD models found")

    models = []
    for i, entry in enumerate(entries):
        if not isinstance(entry, PoscBase):
            try:
                if any(check(entry) for check in (
                    inspect.iscoroutinefunction, inspect.isgeneratorfunction,
                    inspect.isasyncgenfunction,
                )):
                    raise TypeError
                inspect.signature(entry).bind()
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Entry {i} must be a PoscBase or zero-argument builder") from exc
        label = getattr(entry, "__name__", type(entry).__name__) if explicit else "MODEL"
        if explicit and isinstance(entry, PoscBase):
            label = next((k for k, v in namespace.items() if v is entry), label)
        models.append(Model(label, entry))
    return "PythonOpenSCAD", tuple(models)


def discover(filename, *, trust_python=False):
    """Classify a mesh by suffix or run a trusted Python module once."""
    path = Path(filename).absolute()
    if not path.is_file():
        raise FileNotFoundError(f"Not a file: {path}")
    suffix = path.suffix.lower()
    if suffix in MESH_SUFFIXES:
        return Document(path, suffix[1:].upper())
    if suffix != ".py":
        raise ValueError("Supported files: .stl, .3mf, .glb, .py")
    if not trust_python:
        raise PermissionError("Python runs with your privileges. Use --trust-python only for trusted code.")
    module = _load(path)
    kind, models = _models(module)
    return Document(path, kind, models, module)
