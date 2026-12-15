#!/usr/bin/env python3
"""Unit tests for the shifted key-cap legends (layout.shifted_label)."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from layout import (ACTION_LABELS, DUBEOLSIK, KO_ROWS, shifted_label)

fails = 0


def check(desc, got, expected):
    global fails
    if got != expected:
        fails += 1
        print(f"FAIL {desc}: got {got!r}, expected {expected!r}")
    else:
        print(f"OK   {desc}")


# Korean keyboard: the shifted jamo must match what the Dubeolsik letter key
# produces with physical Shift (q -> Q -> ㅃ, o -> O -> ㅒ, ...), and jamo
# without a shifted form stay unchanged.
_inv_shift = {seq.upper(): jamo for jamo, seq in DUBEOLSIK.items()
              if len(seq) == 1 and seq.isalpha()}
_ko_labels = [l for row in KO_ROWS for l in row if l not in ACTION_LABELS]
for _label in _ko_labels:
    _seq = DUBEOLSIK.get(_label)
    _expected = (_inv_shift.get(_seq.upper(), _label)
                 if _seq and len(_seq) == 1 else _label)
    check(f"ko shift {_label}", shifted_label(_label, "ko"), _expected)

check("ko ㅂ -> ㅃ", shifted_label("ㅂ", "ko"), "ㅃ")
check("ko ㅈ -> ㅉ", shifted_label("ㅈ", "ko"), "ㅉ")
check("ko ㄷ -> ㄸ", shifted_label("ㄷ", "ko"), "ㄸ")
check("ko ㄱ -> ㄲ", shifted_label("ㄱ", "ko"), "ㄲ")
check("ko ㅅ -> ㅆ", shifted_label("ㅅ", "ko"), "ㅆ")
check("ko ㅐ -> ㅒ", shifted_label("ㅐ", "ko"), "ㅒ")
check("ko ㅔ -> ㅖ", shifted_label("ㅔ", "ko"), "ㅖ")
for _plain in "ㅁㄴㅇㄹㅎㅋㅌㅊㅍㅛㅕㅑㅗㅓㅏㅣㅠㅜㅡ":
    check(f"ko {_plain} unchanged", shifted_label(_plain, "ko"), _plain)
check("ko shift , -> <", shifted_label(",", "ko"), "<")
check("ko shift . -> >", shifted_label(".", "ko"), ">")

# English view
for _ch in "abcdefghijklmnopqrstuvwxyz":
    check(f"en shift {_ch}", shifted_label(_ch, "en"), _ch.upper())
check("en shift , -> <", shifted_label(",", "en"), "<")
check("en shift . -> >", shifted_label(".", "en"), ">")

# Action keys never change
for _label in ACTION_LABELS:
    for _mode in ("ko", "en"):
        check(f"action {_label} {_mode}",
              shifted_label(_label, _mode), _label)

print("ALL PASS" if fails == 0 else f"FAILS: {fails}")
sys.exit(1 if fails else 0)
