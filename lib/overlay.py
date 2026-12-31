#!/usr/bin/env python3
"""On-screen card describing a pending request.

Usage: overlay.py PARENT_PID TITLE TEXT    what opread.py runs
       overlay.py --watch PID TITLE TEXT   what the drop-in op runs: close when PID ends or starts a command
       overlay.py --preview                show a sample card for 8 seconds
       overlay.py --print-config           print the default overlay.ini

Each "Label: value" line of TEXT becomes a row. Started by opread.py when OPREAD_OVERLAY is 1.
The parent stops it when op ends. It never takes keyboard focus. Clicking it hides it.
Settings: overlay.ini and overlay.css in $OPREAD_OVERLAY_CONFIG (default ~/.config/op-wrapper).
"""
import configparser
import os
import sys

DELAY_MS = 2000  # Requests that need no approval usually finish sooner.
DEFAULTS = """\
[card]
width = 820
# top or bottom, optionally with -left or -right
position = top

# <label> = <text to show>. Rows listed here come first, in this order. Empty text hides the row.
[rows]
# Script = Asked by
# Folder =

# <start of the title> = <your text>
[wording]
# READ SECRET = Read a secret
"""
SAMPLE = ("READ SECRET: Docker Hub > credential (vault Employee)",
          "Claude session: Update base images\nAgent-manager: infra \u00b7 base-images\nScript: docker-credential-op < docker\n"
          "Command: docker pull alpine:latest\nFolder: ~/projects/infra")
STYLE = """
window { background: #fff4ce; border: 3px solid #b45309; }
label { color: #1c1917; font-size: 15px; }
label.title { font-size: 21px; font-weight: bold; }
label.key { color: #78350f; font-weight: bold; }
label.command { font-weight: bold; }
"""


def parse_rows(text):
    """Split "Label: value" lines into rows. The first line without a label is the reason."""
    rows = []
    for line in text.splitlines():
        label, separator, value = line.partition(": ")
        if separator and value and label[:1].isupper() and len(label) <= 20:
            rows.append((label, value))
        elif line:
            rows.append(("" if any(key == "Reason" for key, _ in rows) else "Reason", line))
    return rows


def read_setting(name):
    folder = os.environ.get("OPREAD_OVERLAY_CONFIG") or os.path.expanduser("~/.config/op-wrapper")
    try:
        with open(os.path.join(folder, name), encoding="utf-8") as file:
            return file.read()
    except FileNotFoundError:
        return ""


def customize(title, rows, text):
    """Apply overlay.ini text. Return (title, rows, width, position)."""
    config = configparser.ConfigParser(interpolation=None, delimiters=("=",))
    config.optionxform = str  # Labels are case-sensitive.
    config.read_string(DEFAULTS)
    config.read_string(text)
    for start, wording in config["wording"].items():
        if title.startswith(start):
            title = wording + title[len(start):]
            break
    names = dict(config["rows"])
    order = list(names)
    # A row without a label continues the reason.
    rows = sorted(rows, key=lambda row: order.index(row[0] or "Reason") if (row[0] or "Reason") in names else len(order))
    rows = [(names.get(key, key), value) for key, value in rows if names.get(key or "Reason", "shown")]
    return title, rows, config.getint("card", "width"), config["card"]["position"]


def load(title, text):
    rows = parse_rows(text)
    try:
        return customize(title, rows, read_setting("overlay.ini"))
    except (configparser.Error, ValueError, OSError) as error:
        # A broken setting must not hide a request.
        title, rows, *place = customize(title, rows, "")
        return title, [*rows, ("Config error", " ".join(str(error).split()))], *place


def build(title, rows, width, position):
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, GLib, Gtk, Pango

    for name in (None, "overlay.css"):
        css = Gtk.CssProvider()
        try:
            css.load_from_data((read_setting(name) if name else STYLE).encode())
        except (GLib.Error, OSError, ValueError) as error:
            rows = [*rows, ("Style error", str(error))]
            continue
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_USER)
    grid = Gtk.Grid(column_spacing=14, row_spacing=6, margin=16)

    def add(text, style, lines, column, row, span=1):
        label = Gtk.Label(label=text, xalign=0, yalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                          lines=lines, ellipsize=Pango.EllipsizeMode.END, max_width_chars=1, hexpand=True)
        for name in style.split():
            label.get_style_context().add_class(name)
        grid.attach(label, column, row, span, 1)

    add(title, "title", 2, 0, 0, 2)
    for number, (key, value) in enumerate(rows, 1):
        key_label = Gtk.Label(label=key, xalign=0, yalign=0)
        key_label.get_style_context().add_class("key")
        grid.attach(key_label, 0, number, 1, 1)
        add(value, "value " + "-".join(key.lower().split()), 2, 1, number)
    window = Gtk.Window(type=Gtk.WindowType.POPUP)
    window.add(grid)
    window.set_size_request(width, -1)
    window.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
    window.connect("button-press-event", lambda *_: window.hide())
    display = Gdk.Display.get_default()
    area = (display.get_primary_monitor() or display.get_monitor(0)).get_workarea()
    x = 8 if "left" in position else area.width - width - 8 if "right" in position else (area.width - width) // 2
    grid.show_all()
    height = window.get_preferred_height_for_width(width)[1]
    window.move(area.x + x, area.y + (area.height - height - 8 if "bottom" in position else 8))
    return window


def waiting(pid):
    """True while op runs and has not started the command of "op run" yet."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as file:
            if file.read().rsplit(")", 1)[1].split()[0] == "Z":
                return False
        for thread in os.listdir(f"/proc/{pid}/task"):
            with open(f"/proc/{pid}/task/{thread}/children", encoding="ascii") as file:
                if file.read().strip():
                    return False
    except FileNotFoundError:
        return os.path.exists(f"/proc/{pid}")  # A thread ended meanwhile, or op did.
    except OSError:
        return False
    return True


def main():
    if sys.argv[1:] == ["--print-config"]:
        print(DEFAULTS, end="")
        return 0
    preview = sys.argv[1:] == ["--preview"]
    watch = sys.argv[1:2] == ["--watch"]
    parent, title, text = (os.getppid(), *SAMPLE) if preview else sys.argv[2 if watch else 1:]
    # Wayland does not let a client place its own window; XWayland does.
    os.environ["GDK_BACKEND"] = "x11"
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import GLib, Gtk

    if not Gtk.init_check()[0]:
        return 2
    window = build(*load(title, text))
    GLib.timeout_add(0 if preview else DELAY_MS, window.show_all)
    if preview:
        GLib.timeout_add_seconds(8, Gtk.main_quit)
    # The parent normally stops this process. This covers a parent that was killed.
    if watch:
        GLib.timeout_add(100, lambda: waiting(parent) or Gtk.main_quit())
    else:
        GLib.timeout_add(500, lambda: os.getppid() == int(parent) or Gtk.main_quit())
    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
