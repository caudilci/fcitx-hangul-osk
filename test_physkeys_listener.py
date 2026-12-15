#!/usr/bin/env python3
"""Tests PhysicalKeyboardListener's event loop with a fake evdev device."""

import os
import sys
import threading
import time
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import physkeys
from physkeys import PhysicalKeyboardListener


class FakeEcodes:
    EV_KEY = 1
    KEY_A = 30
    KEY_Q = 16


class FakeEvent:
    def __init__(self, code, value):
        self.type = FakeEcodes.EV_KEY
        self.code = code
        self.value = value


class FakeDev:
    def __init__(self, rfd, path="/dev/input/event99"):
        self._rfd = rfd
        self.path = path
        self.name = "Fake Keyboard"
        self.queue = []
        self.fail = False

    def fileno(self):
        return self._rfd

    def capabilities(self):
        return {FakeEcodes.EV_KEY: [FakeEcodes.KEY_Q, FakeEcodes.KEY_A]}

    def read(self):
        if self.fail:
            raise OSError("device gone")
        evs, self.queue = self.queue, []
        return evs

    def close(self):
        pass


rfd, wfd = os.pipe()
dev = FakeDev(rfd)
got = []
got_lock = threading.Lock()


def on_event(key, pressed):
    with got_lock:
        got.append((key, pressed))


def wait_for(pred, timeout=2.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.02)
    return False


# patch physkeys' view of the world
real_evdev = physkeys.evdev
real_glob = physkeys.glob.glob
real_access = physkeys.os.access
physkeys.evdev = SimpleNamespace(ecodes=FakeEcodes,
                                 InputDevice=lambda path: dev)
physkeys.glob.glob = lambda pattern: [dev.path]
physkeys.os.access = lambda path, mode: True

listener = PhysicalKeyboardListener(on_event, verbose=False)
listener.start()

try:
    assert wait_for(lambda: len(listener._devices) == 1), "device not opened"

    def send(events):
        dev.queue.extend(events)
        os.write(wfd, b"x")

    # press A (value 1) -> on_event("a", True)
    send([FakeEvent(30, 1)])
    assert wait_for(lambda: got == [("a", True)]), got
    # autorepeat (value 2) ignored
    dev.queue.clear()
    send([FakeEvent(30, 2)])
    time.sleep(0.1)
    assert got == [("a", True)], got
    # release A -> on_event("a", False)
    send([FakeEvent(30, 0)])
    assert wait_for(lambda: got == [("a", True), ("a", False)]), got
    # unmapped key (Ctrl=29) ignored
    send([FakeEvent(29, 1), FakeEvent(29, 0)])
    time.sleep(0.1)
    assert got == [("a", True), ("a", False)], got
    # hold Q, then device disappears: release is synthesized
    send([FakeEvent(16, 1)])
    assert wait_for(lambda: got[-1] == ("q", True)), got
    dev.fail = True
    os.write(wfd, b"x")
    assert wait_for(lambda: got[-1] == ("q", False)), got
    assert wait_for(lambda: len(listener._devices) == 0), listener._devices
    print("ALL LISTENER TESTS PASS")
finally:
    listener.stop()
    listener._thread.join(timeout=2)
    physkeys.evdev = real_evdev
    physkeys.glob.glob = real_glob
    physkeys.os.access = real_access
    os.close(rfd)
    os.close(wfd)

# ---------------------------------------------------------------------------
# A device whose fd is invalid while its device node still exists must be
# dropped (with release events for held keys), not spin in select().
# ---------------------------------------------------------------------------
rfd_bad, wfd_bad = os.pipe()
os.close(rfd_bad)                       # invalid fd; fresh pipe read end closed
bad_dev = FakeDev(rfd_bad)
bad_got = []
bad_lock = threading.Lock()


def on_bad_event(key, pressed):
    with bad_lock:
        bad_got.append((key, pressed))


real_exists = physkeys.os.path.exists
bad_listener = None
try:
    physkeys.evdev = SimpleNamespace(ecodes=FakeEcodes,
                                     InputDevice=lambda path: bad_dev)
    physkeys.glob.glob = lambda pattern: [bad_dev.path]
    physkeys.os.access = lambda path, mode: True
    physkeys.os.path.exists = lambda path: True

    bad_listener = PhysicalKeyboardListener(on_bad_event, verbose=False)
    # Device already tracked holding Q, so the drop must synthesize a release.
    bad_listener._devices[bad_dev.path] = [bad_dev, {16}]
    bad_listener.start()
    assert wait_for(lambda: len(bad_listener._devices) == 0), \
        bad_listener._devices
    assert wait_for(lambda: ("q", False) in bad_got), bad_got
    print("ALL INVALID-FD DROP TESTS PASS")
finally:
    if bad_listener is not None:
        bad_listener.stop()
        bad_listener._thread.join(timeout=2)
    physkeys.evdev = real_evdev
    physkeys.glob.glob = real_glob
    physkeys.os.access = real_access
    physkeys.os.path.exists = real_exists
    os.close(wfd_bad)
