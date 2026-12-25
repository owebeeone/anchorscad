"""Coordinate Python workers and deliver completed scenes to the viewer on the UI thread."""
import asyncio
from datetime import datetime
from functools import partial
import sys
from time import perf_counter
from traceback import format_exc

from grip_core import create_atom_value_tap as atom
from gryth import ToolLink
from pyrolyze.magic_tabs import Rejected
from pyrolyze_qt6.extensions import interactions as ui

from . import _explorer, _loading
from .grips import LOADING, RELOAD_REPORT, RELOAD_STATUS
from .selection import select_model
from .sources import first_build, read_source, rebuild
from .worker import PythonFailure, PythonWorker


class ModelBuilds:
    """One initial load and at most one concurrent reload per open file."""

    def __init__(self, desk):
        self.desk = desk
        self.loading = None
        self._retry = None
        self.reloads = {}
        self.loading_status = atom(LOADING, initial=None)
        self.reload_status = atom(RELOAD_STATUS, initial={})
        self.reload_report = atom(RELOAD_REPORT, initial="")

    def retry(self):
        if self._retry and not self.loading:
            return self._retry()

    def close(self):
        self.cancel_loading()
        for path in list(self.reloads):
            self.cancel_reload(path)

    def begin(self, path, index=None, *, python=None, worker=None):
        """Open a trusted Python file without waiting for its model.

        ``worker`` is one already started for this file. The desk closes it.
        """
        saved = self.desk.remembered(path)
        if worker is None:
            worker = PythonWorker(path, python or saved.get("python"), trust_python=True, wait=False)
        self.cancel_loading()
        self._retry = partial(self.begin, path, index, python=python)
        self.loading_status.set((f"Loading {path.name}\u2026", ""))
        self.loading = _loading.Build(
            worker, partial(first_build, index=index, saved=saved),
            lambda *result: self.desk.delivery.post(partial(self.finish_loading, path, index, saved, *result)))

    def finish_loading(self, path, index, saved, build, result, error):
        if build is not self.loading:
            return  # Cancelling a build also closes its worker.
        self.loading = None
        try:
            if error is not None:
                raise error
            source, built = result
            if path in self.desk.files:
                source.close()  # Opened again by hand in the meantime.
                self.desk.show(path, self.desk.files[path].selected)
            else:
                self.desk.install_source(source, saved, index, built)
        except (Exception, SystemExit) as exc:
            build.worker.close()
            detail = f"{exc}\n\n{exc.report}" if isinstance(exc, PythonFailure) else str(exc)
            self.loading_status.set((f"Could not open {path.name}", detail))
            print(f"Could not open {path}: {exc}", file=sys.stderr)
        else:
            self._retry = None
            self.loading_status.set(None)

    def cancel_loading(self):
        build, self.loading = self.loading, None
        if build is not None:
            build.cancel()

    def reload_notice(self, path, busy, text):
        notice = (busy, text)
        self.reload_status.set({**self.reload_status.get(), path: notice})

        def clear():
            if not self.desk.stopping and self.reload_status.get().get(path) is notice:
                self.reload_status.set({k: v for k, v in self.reload_status.get().items() if k != path})

        if not busy and self.desk.host is not None:
            ui.defer(5000, clear)

    def request_reload(self, path):
        if self.reload_status.get().get(path, (False, ""))[0]:
            return
        source = self.desk.files[path]
        if source.worker is None:
            raise ValueError("Reload requires a Python source")
        self.reload_notice(path, True, "Reloading " + path.name + "...")
        started = perf_counter()
        # A local Reload click authorizes one fresh run with this file's interpreter.
        worker = PythonWorker(path, source.worker.python, trust_python=True, wait=False)
        self.start_reload(path, started, worker, tuple(source.loaded))

    def start_reload(self, path, started, worker, tokens, previous=None):
        try:
            self.reloads[path] = _loading.Build(
                worker, partial(rebuild, tokens=tokens, previous=previous),
                lambda *result: self.desk.delivery.post(partial(self.finish_reload, path, started, *result)))
        except Exception:
            worker.close()
            raise

    def finish_reload(self, path, started, build, result, error):
        if self.reloads.get(path) is not build:
            return  # Cancelling a build also closes its worker.
        del self.reloads[path]
        if error is not None:
            build.worker.close()
        self.complete(path, started, result, error)

    def cancel_reload(self, path):
        build = self.reloads.pop(path, None)
        if build is not None:
            build.cancel()
            self.reload_status.set({k: v for k, v in self.reload_status.get().items() if k != path})

    def revisions(self, path):
        geometry = self.desk.timeline.geometry
        return {key: geometry[view.record.geometry_id].revision
                for key, (view, _) in self.desk.files[path].loaded.items()}

    def reload_python(self, path, built=None, started=None):
        """Reconcile a fresh document with the models open at delivery time."""
        source = self.desk.files[path]
        if source.worker is None:
            raise ValueError("Reload requires a Python source")
        self.desk.timeline.flush()
        fresh, ready = built or (read_source(path, source.worker.python, trusted=True), {})
        # Keep the old catalog intact for undo if a choice disappeared.
        replace = not source.loaded or not source.choices.keys() <= fresh.choices.keys()
        try:
            if replace:
                selected = fresh.choices.get(source.selected)
                index = asyncio.run(select_model(fresh.doc, selected.index if selected else None,
                                                 self.desk.directory))
                needed = (fresh.pick(index, self.desk.remembered(path).get("model")),)
            else:
                needed = tuple(source.loaded)

            # A new tab or a replacement example may still need geometry.
            if built is None:
                ready = {key: fresh.scene(key) for key in needed}
            elif any(key not in ready for key in needed):
                return self.start_reload(path, started, fresh.worker, needed, built)
            if not replace:
                self.desk.timeline.replace_geometry(source, {key: ready[key] for key in needed})
        except BaseException:
            fresh.close()
            raise

        if replace:
            token, = needed
            return self.desk.install_scene(fresh, token, ready[token])
        old = source.worker
        source.doc, source.choices, source.worker = fresh.doc, fresh.choices, fresh.worker
        old.close()
        self.desk.remember_model(path, source.selected)
        self.desk.refresh_models()

    def complete(self, path, started=None, built=None, error=None):
        try:
            if error is not None:
                raise error
            if started is None:
                started = perf_counter()
            before = self.revisions(path)
            result = self.reload_python(path, built, started)
            if path in self.reloads:
                return  # Another build is preparing the remaining scenes.
            outcome = "geometry updated" if before != self.revisions(path) else "geometry unchanged"
            elapsed = perf_counter() - started
            self.reload_notice(path, False, f"Reloaded in {elapsed:.2f} seconds  \u00b7  {outcome}")
            return result
        except (Exception, SystemExit) as exc:
            return self.report_error(path, exc)

    def report_error(self, path, exc):
        self.reload_notice(path, False, "Reload failed - see Reload errors")
        detail = exc.report if isinstance(exc, PythonFailure) else format_exc()
        self.reload_report.set(
            f"Reload failed   {datetime.now():%Y-%m-%d %H:%M:%S}\n"
            f"File: {path}\nPython: {self.desk.remembered(path).get('python')}\n\n{detail}")
        result = self.desk.open(ToolLink(_explorer.RELOAD_ERRORS), region="main")
        if isinstance(result, Rejected):
            ui.warning("Could not open model", f"{path}\n{exc}")
        return result
