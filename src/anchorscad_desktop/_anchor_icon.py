#@pyrolyze
"""The anchor shown in title bars, the task switcher and the taskbar."""
from pathlib import Path

from pyrolyze.api import pyrolyze
from pyrolyze.windows import WindowIcon

# Drawn from icons/anchor.svg, which not every toolkit can read.
IMAGES = tuple(Path(__file__).with_name("icons") / f"anchor-{size}.png" for size in (16, 24, 32, 48, 256))


@pyrolyze
def anchor_icon():
    WindowIcon(IMAGES)
