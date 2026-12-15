#!/usr/bin/env python3
"""Hangul composition engine (2-set / Dubeolsik style).

The OSK holds one composer; jamo keystrokes update an internal composing
syllable that the keyboard renders as a live preview. When a syllable
completes (next syllable starts, punctuation, space, mode switch), the
caller asks flush() for the PRECOMPOSED syllable text and injects it via the
virtual keyboard. Backspace on a non-empty preview just unwinds the state;
on an empty preview the caller injects a real Backspace key event.

States:
  ("-",)                    nothing composing
  ("c", cho)                lone initial consonant, e.g. ㅎ
  ("v", jung)               lone vowel, e.g. ㅏ
  ("cv", cho, jung)         open syllable, e.g. 하
  ("cvj", cho, jung, jong)  syllable with final, e.g. 한
"""

CHO = list("ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ")          # 19 initials
JUNG = list("ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ")        # 21 vowels
JONG = list("ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ")  # 28 finals

JUNG_COMBINE = {
    ("ㅗ", "ㅏ"): "ㅘ", ("ㅗ", "ㅐ"): "ㅙ", ("ㅗ", "ㅣ"): "ㅚ",
    ("ㅜ", "ㅓ"): "ㅝ", ("ㅜ", "ㅔ"): "ㅞ", ("ㅜ", "ㅣ"): "ㅟ",
    ("ㅡ", "ㅣ"): "ㅢ",
}
JONG_COMBINE = {
    ("ㄱ", "ㅅ"): "ㄳ", ("ㄴ", "ㅈ"): "ㄵ", ("ㄴ", "ㅎ"): "ㄶ",
    ("ㄹ", "ㄱ"): "ㄺ", ("ㄹ", "ㅁ"): "ㄻ", ("ㄹ", "ㅂ"): "ㄼ",
    ("ㄹ", "ㅅ"): "ㄽ", ("ㄹ", "ㅌ"): "ㄾ", ("ㄹ", "ㅍ"): "ㄿ",
    ("ㄹ", "ㅎ"): "ㅀ", ("ㅂ", "ㅅ"): "ㅄ",
}
JUNG_SPLIT = {v: k for k, v in JUNG_COMBINE.items()}
JONG_SPLIT = {v: k for k, v in JONG_COMBINE.items()}

_JONG_INDEX = {c: i + 1 for i, c in enumerate(JONG)}  # jong offset: 0 = none, else idx+1

# 2-set shift behavior: tense consonants; chars mapping to themselves have no tense form
SHIFT_CONS = {"ㄱ": "ㄲ", "ㄴ": "ㄴ", "ㄷ": "ㄸ", "ㄹ": "ㄹ", "ㅁ": "ㅁ",
              "ㅂ": "ㅃ", "ㅅ": "ㅆ", "ㅇ": "ㅇ", "ㅈ": "ㅉ", "ㅊ": "ㅊ",
              "ㅋ": "ㅋ", "ㅌ": "ㅌ", "ㅍ": "ㅍ", "ㅎ": "ㅎ"}
_CAN_BE_JONG = set("ㄱㄴㄷㄹㅁㅂㅅㅇㅈㅊㅋㅌㅍㅎ")


def decompose(syl):
    cp = ord(syl) - 0xAC00
    jong_i = cp % 28
    jung_i = (cp // 28) % 21
    cho_i = cp // (28 * 21)
    return CHO[cho_i], JUNG[jung_i], (JONG[jong_i - 1] if jong_i else None)


def compose(cho, jung, jong=None):
    return chr(0xAC00 + (CHO.index(cho) * 21 + JUNG.index(jung)) * 28
               + (_JONG_INDEX[jong] if jong else 0))


def is_jamo(ch):
    return "\u3131" <= ch <= "\u318E"


class HangulComposer:
    """Feed jamo one keystroke at a time; buffer()/flush()/backspace()."""

    def __init__(self):
        self.state = ("-",)

    @staticmethod
    def _render(state):
        kind = state[0]
        if kind == "-":
            return ""
        if kind in ("c", "v"):
            return state[1]
        if kind == "cv":
            return compose(state[1], state[2])
        if kind == "cvj":
            return compose(state[1], state[2], state[3])
        return ""

    def buffer(self):
        return self._render(self.state)

    def feed(self, ch):
        """Feed one keystroke character; state mutates, no return value."""
        st = self.state

        # non-jamo keystroke: handled by caller (flush + emit raw char)
        if not is_jamo(ch):
            return

        if ch in CHO:
            if st[0] == "-":
                self.state = ("c", ch)
            elif st[0] == "c":
                if ch == st[1]:
                    tensed = SHIFT_CONS.get(ch, ch)
                    if tensed != ch:          # ㄱㄱ -> ㄲ (no tense form: no-op)
                        self.state = ("c", tensed)
                    return
                self._pending_flush = True    # different consonant: commit first
                self._pending_new_consonant = ch
            elif st[0] == "v":
                self.state = ("cv", ch, st[1])
            elif st[0] == "cv":
                if ch in _CAN_BE_JONG:
                    self.state = ("cvj", st[1], st[2], ch)
                else:
                    self._pending_flush = True
                    self._pending_new_consonant = ch
            elif st[0] == "cvj":
                merged = JONG_COMBINE.get((st[3], ch)) if ch in _CAN_BE_JONG else None
                if merged:                    # ㄹ+ㅍ -> ㄿ etc.
                    self.state = ("cvj", st[1], st[2], merged)
                else:
                    self._pending_flush = True
                    self._pending_new_consonant = ch
            return

        if ch in JUNG:
            if st[0] == "-":
                self.state = ("v", ch)
            elif st[0] == "c":
                self.state = ("cv", st[1], ch)
            elif st[0] == "v":
                merged = JUNG_COMBINE.get((st[1], ch))
                if merged:
                    self.state = ("v", merged)
                else:
                    self._pending_flush = True
                    self._pending_new_vowel = ch
            elif st[0] == "cv":
                merged = JUNG_COMBINE.get((st[2], ch))
                if merged:
                    self.state = ("cv", st[1], merged)
                else:
                    # commit syllable; second part of a compound final may
                    # become the initial of the next syllable — handled via
                    # pending split flag
                    self._pending_flush = True
                    self._pending_new_vowel = ch
            elif st[0] == "cvj":
                split = JONG_SPLIT.get(st[3])
                if split:
                    first, second = split
                    # commit syllable ending with the first part; second part
                    # starts the next syllable with this vowel
                    self._pending_split_commit = (st[1], st[2], first, second)
                    self._pending_new_vowel = ch
                else:
                    self._pending_flush = True
                    self._pending_new_vowel = ch
            return

    def flush(self):
        """Text to inject now. The second element of the returned tuple is an
        optional jamo that starts the NEXT syllable — fed back internally."""
        st = self.state
        keeps = []
        if hasattr(self, "_pending_split_commit"):
            cho, jung, jong1, second = self._pending_split_commit
            text = compose(cho, jung, jong1)
            keeps.append(second)
            if hasattr(self, "_pending_new_vowel"):
                keeps.append(self._pending_new_vowel)
        elif hasattr(self, "_pending_new_consonant"):
            text = self._render(st)
            keeps.append(self._pending_new_consonant)
        elif hasattr(self, "_pending_new_vowel"):
            text = self._render(st)
            keeps.append(self._pending_new_vowel)
        else:
            text = self._render(st)
        for attr in ("_pending_flush", "_pending_new_consonant",
                     "_pending_new_vowel", "_pending_split_commit"):
            if hasattr(self, attr):
                delattr(self, attr)
        self.state = ("-",)
        for k in keeps:
            self.feed(k)
        return text

    def backspace(self):
        """Unwind one jamo. Returns True if the preview changed (caller
        should NOT inject a real Backspace), False if the preview was empty
        (caller injects a real Backspace key)."""
        st = self.state
        kind = st[0]
        if kind == "-":
            return False
        if kind in ("c", "v"):
            self.state = ("-",)
            return True
        if kind == "cv":
            self.state = ("c", st[1])
            return True
        if kind == "cvj":
            split = JONG_SPLIT.get(st[3])
            if split:
                first, _ = split
                self.state = ("cvj", st[1], st[2], first)
            else:
                self.state = ("cv", st[1], st[2])
            return True
        return False

    def clear(self):
        self.state = ("-",)
