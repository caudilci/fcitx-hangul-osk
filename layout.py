#!/usr/bin/env python3
"""Keyboard layouts and Dubeolsik mapping (pure data, shared by osk/physkeys)."""

# Display text of the non-character buttons, shared by every view.
ACTION_LABELS = {"Shift": "⇧", "Backspace": "⌫", "Space": "␣",
                 "Enter": "⏎", "Hide": "▽", "한/영": "한/영"}

# Shifted key caps on the Korean layout: a 2-set (Dubeolsik) keyboard under
# Shift gives the five tense consonants plus ㅒ/ㅖ; every other jamo stays put.
# ',' and '.' follow the US QWERTY shift legends (they pass through
# fcitx5-hangul unchanged).
SHIFT_KO = {
    "ㄱ": "ㄲ", "ㄷ": "ㄸ", "ㅂ": "ㅃ", "ㅅ": "ㅆ", "ㅈ": "ㅉ",
    "ㅐ": "ㅒ", "ㅔ": "ㅖ",
    ",": "<", ".": ">",
}

# English view punctuation; letters are uppercased by shifted_label().
SHIFT_EN_PUNCT = {",": "<", ".": ">"}

def shifted_label(label, mode):
    """Key cap text for `label` while Shift is held in the given view.

    `mode` is "ko" or "en".  Returns `label` unchanged for action keys and
    keys without a shifted form.
    """
    if label in ACTION_LABELS:
        return label
    if mode == "ko":
        return SHIFT_KO.get(label, label)
    if len(label) == 1 and label.isalpha():
        return label.upper()
    return SHIFT_EN_PUNCT.get(label, label)


# 2-set (Dubeolsik) letter for each jamo: in IME mode the keyboard sends these
# ASCII keys through fcitx5-hangul, identical to pressing them on a physical
# keyboard.  Compound vowels map to their key sequence.
DUBEOLSIK = {
    "ㅂ": "q", "ㅈ": "w", "ㄷ": "e", "ㄱ": "r", "ㅅ": "t",
    "ㅛ": "y", "ㅕ": "u", "ㅑ": "i", "ㅐ": "o", "ㅔ": "p",
    "ㅁ": "a", "ㄴ": "s", "ㅇ": "d", "ㄹ": "f", "ㅎ": "g",
    "ㅗ": "h", "ㅓ": "j", "ㅏ": "k", "ㅣ": "l",
    "ㅋ": "z", "ㅌ": "x", "ㅊ": "c", "ㅍ": "v",
    "ㅠ": "b", "ㅜ": "n", "ㅡ": "m",
    "ㅃ": "Q", "ㅉ": "W", "ㄸ": "E", "ㄲ": "R", "ㅆ": "T",
    "ㅒ": "O", "ㅖ": "P",
    "ㅘ": "hk", "ㅙ": "ho", "ㅚ": "hl",
    "ㅝ": "nj", "ㅞ": "np", "ㅟ": "nl", "ㅢ": "ml",
}

KO_ROWS = [
    ["ㅂ", "ㅈ", "ㄷ", "ㄱ", "ㅅ", "ㅛ", "ㅕ", "ㅑ", "ㅐ", "ㅔ"],
    ["ㅁ", "ㄴ", "ㅇ", "ㄹ", "ㅎ", "ㅗ", "ㅓ", "ㅏ", "ㅣ"],
    ["Shift", "ㅋ", "ㅌ", "ㅊ", "ㅍ", "ㅠ", "ㅜ", "ㅡ", "Backspace"],
]
KO_BOTTOM = ["한/영", ",", "Space", ".", "Hide", "Enter"]

EN_ROWS = [
    ["q", "w", "e", "r", "t", "y", "u", "i", "o", "p"],
    ["a", "s", "d", "f", "g", "h", "j", "k", "l"],
    ["Shift", "z", "x", "c", "v", "b", "n", "m", "Backspace"],
]
EN_BOTTOM = ["한/영", ",", "Space", ".", "Hide", "Enter"]
