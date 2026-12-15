#!/usr/bin/env python3
"""Physical-keyboard tracking for on-screen-key highlighting.

Pure helpers map an evdev keycode (plus current physical Shift state) to the
label(s) of the OSK button(s) that should light up in a given OSK view
(Korean / English).  PhysicalKeyboardListener reads all accessible
/dev/input/event* keyboards in a daemon thread and calls on_event(key, pressed).

Reading /dev/input requires input access for the user: either membership in the
`input` group or the udev uaccess rule installed by setup-input-permissions.sh.
Without it the listener logs one warning and stays idle; everything else in
the OSK keeps working.
"""

import glob
import os
import select
import sys
import threading
import time

from layout import DUBEOLSIK, KO_ROWS

try:
    import evdev
except Exception:  # python-evdev missing
    evdev = None

# ---------------------------------------------------------------------------
# evdev keycode -> physical key id (Linux input-event-codes.h, US QWERTY)
# ---------------------------------------------------------------------------

EVDEV_TO_KEY = {
    2: "1", 3: "2", 4: "3", 5: "4", 6: "5", 7: "6", 8: "7", 9: "8",
    10: "9", 11: "0",
    12: "-", 13: "=",
    14: "Backspace",
    16: "q", 17: "w", 18: "e", 19: "r", 20: "t", 21: "y", 22: "u",
    23: "i", 24: "o", 25: "p",
    26: "[", 27: "]", 28: "Enter",
    30: "a", 31: "s", 32: "d", 33: "f", 34: "g", 35: "h", 36: "j",
    37: "k", 38: "l",
    39: ";", 40: "'", 41: "`", 42: "Shift", 43: "\\",
    44: "z", 45: "x", 46: "c", 47: "v", 48: "b", 49: "n", 50: "m",
    51: ",", 52: ".", 53: "/", 54: "Shift", 57: "Space",
    71: "7", 72: "8", 73: "9", 74: "-", 75: "4", 76: "5", 77: "6",
    78: "=", 79: "1", 80: "2", 81: "3", 82: "0", 83: ".",
    96: "Enter", 98: "/",
    122: "한/영",            # KEY_HANGEUL (Han/Eng key on Korean keyboards)
}

# Korean base layout label for each unshifted Dubeolsik letter key (q -> ㅂ)
KO_KEY_TO_LABEL = {}
for _row in KO_ROWS:
    for _label in _row:
        _seq = DUBEOLSIK.get(_label)
        if _seq and len(_seq) == 1 and _seq.isalpha():
            KO_KEY_TO_LABEL[_seq.lower()] = _label
assert len(KO_KEY_TO_LABEL) == 26

_ACTION_KEYS = {"Shift", "Backspace", "Space", "Enter", "한/영"}


def key_for_code(code):
    """evdev keycode -> physical key id, or None if irrelevant."""
    return EVDEV_TO_KEY.get(code)


def labels_for_held(held, mode):
    """OSK button labels to highlight for the set of physical keys currently
    `held` (e.g. {"q"} or {"Shift", "1"}), given the visible OSK view."""
    targets = set()
    shift = "Shift" in held
    if shift:
        targets.add("Shift")
    for key in held:
        if key == "Shift":
            continue
        if key in _ACTION_KEYS:
            targets.add(key)
            continue
        if len(key) != 1:
            continue
        if mode == "ko":
            label = KO_KEY_TO_LABEL.get(key)
            if label:
                targets.add(label)
            elif key in (",", "."):
                targets.add(key)
        else:  # en
            if key.isalpha() or key in (",", "."):
                targets.add(key)
    return targets


# ---------------------------------------------------------------------------
# evdev reader thread
# ---------------------------------------------------------------------------

class PhysicalKeyboardListener:
    """Reads presses/releases from all keyboard /dev/input/event* devices."""

    RESCAN_INTERVAL = 2.0

    def __init__(self, on_event, verbose=True):
        self.on_event = on_event          # callback(key_id: str, pressed: bool)
        self.verbose = verbose
        self._stop = threading.Event()
        self._thread = None
        self._devices = {}                # path -> (InputDevice, held_codes:set)
        self._warned = False
        self._warned_no_evdev = False

    def start(self):
        self._thread = threading.Thread(target=self._run, name="physkeys",
                                        daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    # -- internal -----------------------------------------------------------

    def _log(self, msg):
        if self.verbose:
            try:
                print(f"[physkeys] {msg}", file=sys.stderr, flush=True)
            except Exception:
                pass

    def _emit(self, key, pressed):
        try:
            self.on_event(key, pressed)
        except Exception:
            pass

    def _drop(self, path):
        item = self._devices.pop(path, None)
        if not item:
            return
        dev, held_codes = item
        for code in list(held_codes):
            key = key_for_code(code)
            if key:
                self._emit(key, False)
        try:
            dev.close()
        except Exception:
            pass

    def _scan(self):
        if evdev is None:
            if not self._warned_no_evdev:
                self._warned_no_evdev = True
                self._log("python-evdev not available; physical-key highlighting off")
            return
        paths = sorted(glob.glob("/dev/input/event*"))
        opened = 0
        any_keyboard = False
        for path in paths:
            if path in self._devices:
                any_keyboard = True
                opened += 1
                continue
            if not os.access(path, os.R_OK):
                continue
            dev = None
            try:
                dev = evdev.InputDevice(path)
                keys = dev.capabilities().get(evdev.ecodes.EV_KEY, [])
                if (evdev.ecodes.KEY_A not in keys and
                        evdev.ecodes.KEY_Q not in keys):
                    try:
                        dev.close()
                    except Exception:
                        pass
                    dev = None
                    continue
                name = dev.name
                self._log(f"listening on {path}: {name}")
                self._devices[path] = [dev, set()]
                any_keyboard = True
                opened += 1
            except Exception as exc:
                # A device can vanish or fail at any point during inspection;
                # never let one bad path kill the listener thread or register
                # a half-initialised device.
                if dev is not None:
                    try:
                        dev.close()
                    except Exception:
                        pass
                self._devices.pop(path, None)
                self._log(f"failed to open {path}: {exc!r}")
        if paths and not any_keyboard and not self._warned:
            self._warned = True
            self._log("no readable keyboard devices — grant input access "
                      "(run setup-input-permissions.sh with sudo) to enable "
                      "physical-key highlighting")

    def _run(self):
        last_scan = 0.0
        while not self._stop.is_set():
            now = time.monotonic()
            if now - last_scan >= self.RESCAN_INTERVAL:
                try:
                    self._scan()
                except Exception as exc:
                    self._log(f"rescan failed: {exc!r}")
                last_scan = now
            if not self._devices:
                self._stop.wait(0.25)
                continue
            devs = [item[0] for item in self._devices.values()]
            try:
                ready, _, _ = select.select(devs, [], [], 0.5)
            except (OSError, ValueError):
                # A device disappeared or its fd became invalid.  Probe each
                # fd individually to find the bad device(s); if none can be
                # identified, drop everything so the next rescan reopens them
                # instead of spinning on the same broken select() forever.
                dropped = False
                for path, item in list(self._devices.items()):
                    dev = item[0]
                    try:
                        select.select([dev], [], [], 0)
                    except (OSError, ValueError):
                        self._drop(path)
                        dropped = True
                if not dropped:
                    for path in list(self._devices):
                        self._drop(path)
                continue
            for dev in ready:
                try:
                    path = dev.path
                except Exception:
                    continue
                if path not in self._devices:
                    continue
                try:
                    events = list(dev.read())
                except OSError:
                    self._drop(path)
                    continue
                held_codes = self._devices[path][1]
                for ev in events:
                    if ev.type != evdev.ecodes.EV_KEY:
                        continue
                    if ev.value == 2:       # auto-repeat: still held
                        continue
                    key = key_for_code(ev.code)
                    if key is None:
                        continue
                    if ev.value == 1:
                        held_codes.add(ev.code)
                        self._emit(key, True)
                    elif ev.value == 0:
                        held_codes.discard(ev.code)
                        self._emit(key, False)
