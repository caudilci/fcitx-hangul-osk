#!/usr/bin/env python3
"""Config loader tests."""

import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import DEFAULTS, load_config

fails = 0


def check(desc, got, expected):
    global fails
    if got != expected:
        fails += 1
        print(f"FAIL {desc}: got {got!r}, expected {expected!r}")
    else:
        print(f"OK   {desc}")


def write_cfg(text):
    f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
    f.write(text)
    f.close()
    return f.name


# missing file -> defaults
p = write_cfg("{}")
os.unlink(p)
check("missing file defaults", load_config(p), DEFAULTS)

# explicit overrides
p = write_cfg(json.dumps({"follow_active_window": False,
                          "highlight_physical_keys": False,
                          "highlight_color": "#00ff00"}))
cfg = load_config(p)
check("override follow", cfg["follow_active_window"], False)
check("override highlight", cfg["highlight_physical_keys"], False)
check("override color", cfg["highlight_color"], "#00ff00")
os.unlink(p)

# bad types fall back to defaults, valid keys kept
p = write_cfg(json.dumps({"follow_active_window": "no",
                          "highlight_physical_keys": False,
                          "highlight_color": "red"}))
cfg = load_config(p)
check("bad bool -> default", cfg["follow_active_window"], True)
check("good bool kept", cfg["highlight_physical_keys"], False)
check("bad color -> default", cfg["highlight_color"], DEFAULTS["highlight_color"])
os.unlink(p)

# malformed json -> defaults
p = write_cfg("{nope")
check("malformed json", load_config(p), DEFAULTS)
os.unlink(p)

# non-object json -> defaults
p = write_cfg("[1, 2]")
check("non-object json", load_config(p), DEFAULTS)
os.unlink(p)

# env var path
p = write_cfg(json.dumps({"follow_active_window": False}))
old = os.environ.get("HANGEUL_OSK_CONFIG")
os.environ["HANGEUL_OSK_CONFIG"] = p
check("env path", load_config()["follow_active_window"], False)
if old is None:
    os.environ.pop("HANGEUL_OSK_CONFIG")
else:
    os.environ["HANGEUL_OSK_CONFIG"] = old
os.unlink(p)

print("ALL PASS" if fails == 0 else f"FAILS: {fails}")
sys.exit(1 if fails else 0)
