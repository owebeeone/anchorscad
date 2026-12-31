"""Gryth panel descriptions for the current view's lighting."""
from functools import partial

from gryth_pyrolyze.color_picker import ColorEntry, pick_color
from gryth_pyrolyze import shell
from gryth_pyrolyze.shell import Item, PanelControl

from .lighting import MAX_LIGHTS, rgb


def light_rows(tab, settings, command, background):
    rows = []

    def edit(field, index=0, value=None):
        command("lighting", (field, index, value))

    def button(key, label, action, row, enabled=True, tip=""):
        rows.append(PanelControl(key, "button", label, action, row=row, enabled=enabled,
                                 object_name="assembly." + key, tooltip=tip))

    def level(label, field, value, low, high, index=0):
        key = f"light-{index}-{field}"
        unit = "°" if low < 0 else "%"
        rows.append(Item(key + "-label", "label", label, row=key, weight=2))
        rows.append(Item(key + "-value", "number", f"{value}{unit}", row=key))
        if hasattr(shell, "Slider") and getattr(tab.desk.host.module.Surface, "supports_slider", False):
            rows.append(shell.Slider(key, label=label, value=value, minimum=low, maximum=high,
                                     action=lambda v: edit(field, index, round(v))))
        else:
            # The minimum supported desktop provider predates the native slider.
            for delta, symbol in ((-5, "−"), (5, "+")):
                new = min(high, max(low, value + delta))
                button(key + symbol, symbol, partial(edit, field, index, new), key, new != value)

    def picker(title, field, colour, index=0):
        key = f"light-{index}-{field}"
        ink = "#111111" if sum(a*b for a, b in zip(rgb(colour), (.299, .587, .114))) > .5 else "#ffffff"
        entry = ColorEntry(key, "input", title, value=colour.upper(), enabled=False,
                           row=key, weight=1.4, background=colour, foreground=ink)

        def choose():
            chosen = pick_color(tab, entry, title)
            if chosen and not tab.retired and not tab.desk.read_only:
                edit(field, index, chosen)

        rows.append(entry)
        button(key + ":pick", "Pick…", choose, key, tip=title)
        if field == "background":
            button(key + "-theme", "Theme", partial(edit, field, 0, ""), key, bool(settings.background),
                   "Follow the current theme background")
        else:
            target = index or -1
            active = settings.solo == target
            button(key + "-solo", "Unsolo" if active else "Solo", partial(edit, "solo", target),
                   key, tip="Restore all lights" if active else "Show only this light")

    rows.append(Item("studio", "heading", "Lighting"))
    level("Brightness", "brightness", settings.brightness, 10, 200)
    button("add-light", "Add light", partial(edit, "add"), "actions", len(settings.lamps) < MAX_LIGHTS)
    button("reset-lights", "Reset lights", partial(edit, "reset"), "actions")
    rows.append(Item("backdrop", "heading", "Background" if settings.background else "Background · Theme"))
    picker("Background", "background", settings.background or background)
    rows.append(Item("ambient", "heading", "Ambient light"))
    picker("Ambient light", "colour", settings.colour)
    level("Intensity", "ambient", settings.ambient, 0, 200)
    for i, lamp in enumerate(settings.lamps, 1):
        title = f"Directional light {i}"
        rows.append(Item(f"lamp-{i}", "heading", title))
        picker(title, "colour", lamp.colour, i)
        level("Intensity", "intensity", lamp.intensity, 0, 300, i)
        level("Azimuth", "azimuth", lamp.azimuth, -180, 180, i)
        level("Elevation", "elevation", lamp.elevation, -90, 90, i)
        button(f"remove-light-{i}", f"Remove light {i}", partial(edit, "remove", i), f"remove-{i}")
    return rows
