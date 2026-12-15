#!/usr/bin/env python3
"""Keycode allocation, mapping invariants, and keymap validation tests for wlvk.

Runs without a Wayland display: the injector is built via object.__new__ and
_send_keymap is stubbed out.
"""

import collections
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wlvk

fails = 0


def check(desc, got, expected):
    global fails
    if got != expected:
        fails += 1
        print(f"FAIL {desc}: got {got!r}, expected {expected!r}")
    else:
        print(f"OK   {desc}")


def make_injector():
    inj = object.__new__(wlvk.VirtualKeyboardInjector)
    inj._kcmap = collections.OrderedDict()
    inj._next_kc = 24
    inj._fixed = {name: kc for name, (kc, _ks) in wlvk.FIXED_KEYS.items()}
    inj._send_keymap = lambda: None
    return inj


FIXED_CODES = {kc for kc, _ks in wlvk.FIXED_KEYS.values()}
FIXED_MAP = {kc: ks for kc, ks in wlvk.FIXED_KEYS.values()}


def distinct_keysyms(n):
    # Unicode keysyms for Hangul syllables (0xAC00 ..)
    return [0x01000000 + 0xAC00 + i for i in range(n)]


# -- initial characters: fixed keycodes 36 (return) and 65 (space) skipped ----
inj = make_injector()
first20 = distinct_keysyms(20)
for ks in first20:
    inj._ensure_keysym(ks)
check("first 20: kc 36 absent from _kcmap", 36 in inj._kcmap.values(), False)
check("first 20: kc 65 absent from _kcmap", 65 in inj._kcmap.values(), False)
check("first 20: 13th distinct char skips 36", inj._kcmap[first20[12]], 37)
check("first 20: all keycodes avoid fixed codes",
      any(kc in FIXED_CODES for kc in inj._kcmap.values()), False)
m = inj._mappings()
check("first 20: _mappings()[36] is Return", m[36], 0xff0d)
check("first 20: _mappings()[65] is space", m[65], 0x0020)
check("first 20: all fixed mappings intact",
      {kc: m.get(kc) for kc in FIXED_CODES}, FIXED_MAP)

# -- _mappings(): fixed entries can never be shadowed by _kcmap ----------------
shadow = make_injector()
shadow._kcmap[0x01000064] = 36  # 'd'-like keysym colliding with Return
shadow._kcmap[0x01000020] = 65  # colliding with space
sm = shadow._mappings()
check("_mappings: fixed return not shadowed", sm[36], 0xff0d)
check("_mappings: fixed space not shadowed", sm[65], 0x0020)

# -- 300 distinct keysyms: skipping + eviction keep unique non-fixed codes -----
inj = make_injector()
collisions = 0
for ks in distinct_keysyms(300):
    inj._ensure_keysym(ks)
    if any(kc in FIXED_CODES for kc in inj._kcmap.values()):
        collisions += 1
vals = list(inj._kcmap.values())
check("300 inserts: fixed keycodes never allocated", collisions, 0)
check("300 inserts: no fixed keycode in _kcmap values",
      any(kc in FIXED_CODES for kc in vals), False)
check("300 inserts: all keycodes unique", len(set(vals)), len(vals))
check("300 inserts: all keycodes <= 255", all(kc <= 255 for kc in vals), True)
check("300 inserts: all keycodes >= 24", all(kc >= 24 for kc in vals), True)
m = inj._mappings()
check("300 inserts: _mappings covers every live _kcmap entry",
      all(m.get(kc) == ks for ks, kc in inj._kcmap.items()), True)
check("300 inserts: _mappings keeps every fixed keycode",
      {kc: m.get(kc) for kc in FIXED_CODES}, FIXED_MAP)

# -- eviction keeps LRU semantics and never reuses a fixed keycode -------------
lru = make_injector()
lru._kcmap = collections.OrderedDict([(0x01000001, 24), (0x01000002, 25)])
lru._next_kc = 256
lru._ensure_keysym(0x01000003)
check("eviction: LRU keycode reused", lru._kcmap.get(0x01000003), 24)
check("eviction: oldest keysym dropped", 0x01000001 in lru._kcmap, False)
check("eviction: newer keysym kept", lru._kcmap.get(0x01000002), 25)

resv = make_injector()
resv._kcmap = collections.OrderedDict([(0x01000001, 36), (0x01000002, 40)])
resv._next_kc = 256
resv._ensure_keysym(0x01000003)
check("eviction: reserved keycode 36 not reused", resv._kcmap.get(0x01000003), 40)
check("eviction: non-reserved LRU entry evicted", 0x01000002 in resv._kcmap, False)

# -- validate_keymap: valid and malformed keymaps ------------------------------
ok, msg = wlvk.validate_keymap(wlvk.build_keymap(inj._mappings()))
check("validate_keymap accepts built keymap", (ok, msg), (True, "compiled"))
ok, msg = wlvk.validate_keymap("xkb_keymap {")
check("validate_keymap rejects malformed keymap", ok, False)
check("validate_keymap malformed message",
      msg, "xkb_keymap_new_from_string returned NULL")

print("ALL PASS" if fails == 0 else f"FAILS: {fails}")
sys.exit(1 if fails else 0)
