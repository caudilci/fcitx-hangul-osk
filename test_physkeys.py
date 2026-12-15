#!/usr/bin/env python3
"""Unit tests for the physical-key -> OSK label mapping (pure logic)."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from physkeys import KO_KEY_TO_LABEL, key_for_code, labels_for_held

fails = 0


def check(desc, got, expected):
    global fails
    if got != expected:
        fails += 1
        print(f"FAIL {desc}: got {got!r}, expected {expected!r}")
    else:
        print(f"OK   {desc}")


# evdev keycodes -> physical key ids
check("KEY_A", key_for_code(30), "a")
check("KEY_Q", key_for_code(16), "q")
check("KEY_LEFTSHIFT", key_for_code(42), "Shift")
check("KEY_RIGHTSHIFT", key_for_code(54), "Shift")
check("KEY_BACKSPACE", key_for_code(14), "Backspace")
check("KEY_SPACE", key_for_code(57), "Space")
check("KEY_ENTER", key_for_code(28), "Enter")
check("KEY_KPENTER", key_for_code(96), "Enter")
check("KEY_MINUS", key_for_code(12), "-")
check("KEY_HANGEUL", key_for_code(122), "한/영")
check("KEY_LEFTCTRL ignored", key_for_code(29), None)
check("KEY_CAPSLOCK ignored", key_for_code(58), None)

# Korean layout: 26 physical keys map 1:1 onto the 26 jamo buttons
check("ko map size", len(KO_KEY_TO_LABEL), 26)
check("ko q -> ㅂ", labels_for_held({"q"}, "ko"), {"ㅂ"})
check("ko shift+q -> Shift,ㅂ", labels_for_held({"Shift", "q"}, "ko"),
      {"Shift", "ㅂ"})
check("ko o -> ㅐ", labels_for_held({"o"}, "ko"), {"ㅐ"})
check("ko p -> ㅔ", labels_for_held({"p"}, "ko"), {"ㅔ"})
check("ko s -> ㄴ", labels_for_held({"s"}, "ko"), {"ㄴ"})
check("ko Shift+s -> Shift,ㄴ",
      labels_for_held({"Shift", "s"}, "ko"), {"Shift", "ㄴ"})
check("ko comma", labels_for_held({","}, "ko"), {","})
check("ko period", labels_for_held({"."}, "ko"), {"."})
check("ko digit ignored", labels_for_held({"1"}, "ko"), set())

# English layout
check("en q", labels_for_held({"q"}, "en"), {"q"})
check("en shift+a", labels_for_held({"Shift", "a"}, "en"),
      {"Shift", "a"})
check("en comma", labels_for_held({","}, "en"), {","})
check("en period", labels_for_held({"."}, "en"), {"."})
check("en digit ignored", labels_for_held({"7"}, "en"), set())

# Action keys in every view
for mode in ("ko", "en"):
    check(f"actions {mode}",
          labels_for_held({"Backspace", "Space", "Enter", "한/영", "Shift"},
                          mode),
          {"Backspace", "Space", "Enter", "한/영", "Shift"})

# Multi-key chord
check("ko chord q+w", labels_for_held({"q", "w"}, "ko"), {"ㅂ", "ㅈ"})

print("ALL PASS" if fails == 0 else f"FAILS: {fails}")
sys.exit(1 if fails else 0)
