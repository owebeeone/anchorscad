"""World-space guide geometry for the mesh renderer's depth-tested line pass."""
from functools import lru_cache
from itertools import product
from math import ceil, floor, log10

from HersheyFonts import HersheyFonts
import numpy as np


@lru_cache(maxsize=1)
def _font():
    font = HersheyFonts()
    font.load_default_font()
    font.normalize_rendering(4/3)
    return font


@lru_cache(maxsize=256)
def _label(text):
    strokes = np.asarray(list(_font().lines_for_text(text))).reshape(-1, 2)
    return strokes - (strokes.min(axis=0) + strokes.max(axis=0)) / 2


def axis_lines(camera, settings, half, width, height):
    """Use PythonOpenSCAD's half-diagonal and 1/5/10 graduation spacing."""
    right, up, back = camera.basis()
    pixel = camera.span / min(width, height)
    extent = pixel * max(width, height)
    target = np.asarray(camera.target)
    step = min(10**ceil(log10(9*pixel)), 10**ceil(log10(18*pixel))/2)
    major = 10 if round(step / 10**floor(log10(step))) == 1 else 2
    occupied = []
    colours = ((.98, .29, .24), (.16, .76, .41), (.19, .56, 1.))
    for i, direction in enumerate(np.eye(3)):
        low = max(-half, target[i] - extent)
        high = min(half, target[i] + extent)
        if high <= low:
            continue
        lines = []
        if settings.dashed:
            dash = 5 * pixel
            for k in range(floor(low/(2*dash)), ceil(min(high, 0)/(2*dash))):
                a, b = max(low, 2*k*dash), min(high, (2*k+1)*dash)
                if b > a:
                    lines.extend((a*direction, b*direction))
        solid = max(0, low) if settings.dashed else low
        if high > solid:
            lines.extend((solid*direction, high*direction))
        tangent = np.array([right[i], up[i]])
        length = np.linalg.norm(tangent)
        if length < .05:
            continue
        normal = np.array([-up[i], right[i]]) / length
        across = normal[0]*right + normal[1]*up
        if not settings.ticks:
            if lines:
                yield colours[i], lines
            continue
        for k in range(ceil(low/step), floor(high/step)+1):
            point = k*step*direction
            eye = point - target
            w = 1 - .8 * (back @ eye) / camera.span if settings.perspective else 1.
            if w < .001:
                continue
            scale = pixel*w
            height_px = 7 if k % major == 0 else 5 if k % 5 == 0 else 3
            lines.extend((point, point + height_px*scale*across))
            if not settings.labels or not k or k % max(1, major//2):
                continue
            strokes = _label(f"{k*step:g}") * settings.label_size
            radius = np.ptp(strokes, axis=0)/2 + 3
            offset = (4 + abs(normal) @ radius) * normal
            centre = np.array([right @ eye, up @ eye])/scale - offset
            if any(np.all(abs(centre-pos) < radius+r) for pos, r in occupied):
                continue
            occupied.append((centre, radius))
            lines.extend(point + scale*((strokes-offset) @ np.array([right, up])))
        if lines:
            yield colours[i], lines


def box_geometry(bounds):
    lo = np.min([b[0] for b in bounds], axis=0)
    hi = np.max([b[1] for b in bounds], axis=0)
    corners = [np.where(mask, hi, lo) for mask in product((0, 1), repeat=3)]
    edges, faces = [], []
    for bit in (1, 2, 4):
        for base in range(8):
            if not base & bit:
                edges.extend((corners[base], corners[base+bit]))
        a, b = [x for x in (1, 2, 4) if x != bit]
        for base in (0, bit):
            faces.extend(corners[base+j] for j in (0, a, a+b, 0, a+b, b))
    return edges, faces
