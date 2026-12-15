
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hangul import HangulComposer, compose, decompose

def type_sequence(seq):
    c = HangulComposer()
    out = []
    for ch in seq:
        c.feed(ch)
        if hasattr(c, "_pending_flush") or hasattr(c, "_pending_new_consonant") \
           or hasattr(c, "_pending_split_commit"):
            text = c.flush()
            if text:
                out.append(text)
    out.append(c.flush())
    return "".join(out)

# --- round trip (already verified exhaustively elsewhere) ---
assert compose("ㅎ","ㅏ","ㄴ") == "한"
assert decompose("한") == ("ㅎ","ㅏ","ㄴ")
assert decompose("읊") == ("ㅇ","ㅡ","ㄿ")

cases = [
    ("ㄱㅏ", "가"),
    ("ㅎㅏㄴ", "한"),
    ("ㄱㅏㄱ", "각"),
    ("ㅇㅡㄴ", "은"),
    ("ㄱㅏㅁㅅㅏ", "감사"),
    ("ㄱㅗㅐ", "괘"),                       # ㅗ+ㅐ merge -> ㅙ
    ("ㅁㅜㄴ", "문"),
    ("ㅅㅏㅇ", "상"),
    ("ㅇㅡㄹㅍ", "읊"),                     # ㄹ+ㅍ -> ㄿ compound final
    ("ㅂㅏㄹㅎㅣ", compose("ㅂ","ㅏ","ㄹ") + "히"),   # ㅀ split-commit: 발 + 히
    ("ㅂㅏㅂ", "밥"),
    ("ㅎㅏㄴㄱㅜㄱ", "한국"),
    ("ㄱㅏㅅㅣ", "갓ㅣ"),                   # no merge: 갓 commits, lone ㅣ
    ("ㄱㅏㅅㅅㅣ", "갓시"),
    ("ㄱㅏㄱㅅ", compose("ㄱ","ㅏ","ㄳ")),   # ㄱ+ㅅ -> ㄳ compound final
    ("ㄴㅏㄴㅎ", compose("ㄴ","ㅏ","ㄶ")),   # ㄴ+ㅎ -> ㄶ compound final
    ("ㄱㄱㅏ", "까"),                       # double-press -> tense ㄲ
    ("ㅇㅜㅍ", compose("ㅇ","ㅜ","ㅍ")),    # mechanical syllable
    ("ㅅㅅㅏ", "싸"),                       # double-press ㅅ -> ㅆ
]
fails = 0
for seq, expected in cases:
    got = type_sequence(seq)
    if got != expected:
        fails += 1
        print(f"FAIL {''.join(seq)!r} -> {got!r} (expected {expected!r})")
    else:
        print(f"OK   {''.join(seq)!r} -> {got!r}")

# --- backspace ---
c = HangulComposer()
for ch in "ㅎㅏㄴ": c.feed(ch)
assert c.buffer() == "한"
assert c.backspace() and c.buffer() == "하"
assert c.backspace() and c.buffer() == "ㅎ"
assert c.backspace() and c.buffer() == ""
assert not c.backspace()          # empty -> real Backspace

# compound final backspace
c = HangulComposer()
for ch in "ㄴㅏㄴㅎ": c.feed(ch)
assert c.buffer() == compose("ㄴ","ㅏ","ㄶ")
c.backspace()
assert c.buffer() == compose("ㄴ","ㅏ","ㄴ")

# flush with pending new consonant
c = HangulComposer()
for ch in "ㄱㅏㅁ": c.feed(ch)
assert c.buffer() == "감"
c.feed("ㅅ")
assert c.flush() == "감"
assert c.buffer() == "ㅅ"
c.feed("ㅏ")
assert c.buffer() == "사"

# split-commit flush: 발 + ㅎ then ㅣ -> 발히
c = HangulComposer()
for ch in "ㅂㅏㄹㅎ": c.feed(ch)
assert c.buffer() == compose("ㅂ","ㅏ","ㅀ")
c.feed("ㅣ")
assert c.flush() == compose("ㅂ","ㅏ","ㄹ")     # 발 committed
assert c.buffer() == "히"

# non-jamo via feed is a no-op; caller flushes and emits raw
c = HangulComposer()
c.feed("ㅎ"); c.feed("ㅏ")
assert c.buffer() == "하"
assert c.flush() == "하"
assert c.buffer() == ""

print("ALL PASS" if fails == 0 else f"FAILS: {fails}")
sys.exit(1 if fails else 0)
