#!/usr/bin/env python3
"""User configuration for hangeul-osk.

Loaded from (first match):
  --config PATH  /  $HANGEUL_OSK_CONFIG
  $XDG_CONFIG_HOME/hangeul-osk/config.json  (default ~/.config/...)

Missing file or invalid entries fall back to DEFAULTS.
"""

import json
import os
import re
import sys

DEFAULTS = {
    "follow_active_window": True,     # move the OSK to the focused window's monitor
    "highlight_physical_keys": True,  # light up keys pressed on the physical keyboard
    "highlight_color": "#fab387",     # CSS colour for that highlight
}

_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def default_path():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "hangeul-osk", "config.json")


def load_config(path=None):
    """Return a validated config dict; never raises on bad user input."""
    path = path or os.environ.get("HANGEUL_OSK_CONFIG") or default_path()
    cfg = dict(DEFAULTS)
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except FileNotFoundError:
        return cfg
    except Exception as exc:  # malformed JSON, unreadable file, ...
        print(f"[osk] ignoring config {path}: {exc}", file=sys.stderr)
        return cfg
    if not isinstance(raw, dict):
        print(f"[osk] ignoring config {path}: top level must be an object",
              file=sys.stderr)
        return cfg
    for key in ("follow_active_window", "highlight_physical_keys"):
        if key in raw:
            if isinstance(raw[key], bool):
                cfg[key] = raw[key]
            else:
                print(f"[osk] config {key!r} must be true/false; using default",
                      file=sys.stderr)
    if "highlight_color" in raw:
        col = raw["highlight_color"]
        if isinstance(col, str) and _HEX_COLOR.match(col):
            cfg["highlight_color"] = col
        else:
            print("[osk] config 'highlight_color' must be #rrggbb; using default",
                  file=sys.stderr)
    return cfg
