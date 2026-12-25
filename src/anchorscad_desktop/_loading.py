#@pyrolyze
"""Build a Python model on a thread while the desktop stays usable."""
from threading import Thread

from grip_core import create_atom_value_tap as atom
from gryth import Plugin
from pyrolyze.api import pyrolyze
from pyrolyze.motion import Motion
from pyrolyze_qt6.extensions.controls import panel_colors
from pyrolyze_qt6.generated_library import PySide6UiLibrary as Q

from .grips import APPEARANCE, LOADING, RETRY_LOAD, use_grip


class Build:
    """One worker's first model. The desk that started it owns the result."""

    def __init__(self, worker, build, done):
        self.worker = worker
        self.thread = Thread(target=self.run, args=(build, done), name="anchorscad-build", daemon=True)
        self.thread.start()

    def run(self, build, done):
        try:
            result, error = build(self.worker), None
        except (Exception, SystemExit) as exc:
            result, error = None, exc
        done(self, result, error)

    def cancel(self):
        self.worker.process.kill()  # Unblocks a thread waiting for its reply.
        self.thread.join()
        self.worker.close()


def plugin(keys, *, status, retry):
    return Plugin(keys.plugin("anchorscad.loading"),
                  status_views={"qt6": loading_status},
                  root_taps=lambda _: (status, atom(RETRY_LOAD, initial=retry)))


@pyrolyze
def loading_status():
    """Fill Gryth's status area while a model loads, or after it failed."""
    status = use_grip(LOADING)
    appearance = use_grip(APPEARANCE)
    retry = use_grip(RETRY_LOAD)
    if status is None or appearance is None:
        return
    heading, error = status
    base, _ = panel_colors(appearance)
    palette = appearance.palette
    style = (f"QWidget#anchorscadLoading {{ background: {base}; }}"
             f"QLabel, QPlainTextEdit {{ color: {palette.text}; background: {base}; }}"
             f"QLabel {{ padding: 6px; }}"
             f"QPlainTextEdit {{ border: 0; font-family: Consolas, monospace; padding: 6px; }}"
             f"QPushButton {{ color: {palette.text}; background: {palette.panel}; padding: 6px;"
             f" border: 1px solid {palette.accent}; border-radius: 4px; }}")
    with Q.CQWidget(objectName="anchorscadLoading", styleSheet=style):
        with Q.CQVBoxLayout(motion=Motion.OFF):
            Q.CQLabel(heading, objectName="anchorscad.loading")
            if error:
                Q.CQPlainTextEdit(objectName="anchorscad.loading-error", readOnly=True, plainText=error,
                                  minimumHeight=220)
                Q.CQPushButton("Try again", objectName="anchorscad.loading-retry",
                               on_clicked=lambda *_: retry() if retry else None)
