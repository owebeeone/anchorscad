"""Persist a selection identifier, never executable inputs or trust."""

import asyncio
import os
from pathlib import Path


def state_directory(directory=None):
    return directory or Path.home() / ".anchorscad" / "viewer"


def address(path):
    from glial import Scope

    return Scope("anchorscad.source.v1", os.path.normcase(str(path)), "viewer", "selection").address()


def remembered(store, path):
    """The model and interpreter last used for this file."""
    from glial import JSON

    value = store.read(address(path), JSON, {})
    return value if isinstance(value, dict) else {}


def model_keys(doc):
    keys = []
    counts = {}
    for model in doc.models:
        counts[model.name] = counts.get(model.name, 0) + 1
        keys.append(f"{model.name}:{counts[model.name]}")
    return keys


async def select_model(doc, index=None, directory=None):
    """Return the selected index after discovery, optionally updating Glial."""
    if index is not None and not 0 <= index < len(doc.models):
        raise ValueError("Model index out of range")
    if not doc.models:
        return None
    try:
        from glial import GripSource, JSON, Runtime, Scope, Store
    except ModuleNotFoundError as exc:
        if exc.name != "glial" or directory is not None:
            raise
        return doc.default_index if index is None else index

    if directory is None:
        directory = Path.home() / ".anchorscad" / "viewer"
    scope = Scope("anchorscad.model.v1", os.path.normcase(str(doc.path.resolve())), doc.kind)
    keys = model_keys(doc)
    runtime = Runtime(Store(directory))
    try:
        changed = asyncio.Event()
        binding = runtime.bind(scope, "", lambda _: changed.set(), persist=JSON, source=GripSource)
        saved = binding.value
        if index is None:
            index = keys.index(saved) if saved in keys else doc.default_index
        if keys[index] != saved:
            changed.clear()
            binding.set(keys[index])
            await asyncio.wait_for(changed.wait(), timeout=5)
            if binding.value != keys[index]:
                raise RuntimeError("Model selection did not persist")
        return index
    finally:
        runtime.close()
