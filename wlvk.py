#!/usr/bin/env python3
"""Wayland virtual-keyboard injector (zwp_virtual_keyboard_manager_v1).

Creates a virtual keyboard device on the compositor with a custom XKB keymap
whose keysyms are Unicode (0x01000000 + codepoint), then injects press/release
events — the compositor delivers them to the focused window like a real
keyboard. Works on any compositor implementing the protocol (niri does).
Pure ctypes against libwayland-client — no Python Wayland bindings needed.
"""

import ctypes
import os
import threading
import time
from collections import OrderedDict

WAYLAND_LIB = "libwayland-client.so.0"
XKBCOMMON_LIB = "libxkbcommon.so.0"

# ---------------------------------------------------------------------------
# wire structs (wayland-util.h / wayland-client.h)
# ---------------------------------------------------------------------------

class WlMessage(ctypes.Structure):
    # real layout: { const char *name; const char *signature; const struct wl_interface **types; }
    # (24-byte stride — omitting `types` made libwayland read methods[1] garbage -> SIGSEGV)
    _fields_ = [("name", ctypes.c_char_p), ("signature", ctypes.c_char_p),
                ("types", ctypes.POINTER(ctypes.c_void_p))]

class WlInterface(ctypes.Structure):
    _fields_ = [("name", ctypes.c_char_p), ("version", ctypes.c_int),
                ("method_count", ctypes.c_int), ("methods", ctypes.POINTER(WlMessage)),
                ("event_count", ctypes.c_int), ("events", ctypes.POINTER(WlMessage))]

class WlArgument(ctypes.Union):
    _fields_ = [("i", ctypes.c_int32), ("u", ctypes.c_uint32),
                ("f", ctypes.c_int32), ("s", ctypes.c_char_p),
                ("o", ctypes.c_void_p), ("n", ctypes.c_int32),
                ("a", ctypes.c_void_p), ("extra", ctypes.c_void_p)]

def _msgs(*entries):
    """Build a WlMessage array; entries are (name, signature, types_ptr_or_None)."""
    arr = (WlMessage * len(entries))()
    for i, (n, s, t) in enumerate(entries):
        arr[i].name = n
        arr[i].signature = s
        arr[i].types = ctypes.cast(t, ctypes.POINTER(ctypes.c_void_p)) if t is not None else None
    return arr

NULLS2 = (ctypes.c_void_p * 2)()
NULLS3 = (ctypes.c_void_p * 3)()
NULLS4 = (ctypes.c_void_p * 4)()

# wl_seat v1: only event is capabilities(uint)
WL_SEAT_IFACE = WlInterface(b"wl_seat", 1, 0, None, 1, _msgs((b"capabilities", b"u", None)))

_mgr_methods = _msgs((b"create_virtual_keyboard", b"on", NULLS2))
WL_VKB_MANAGER_IFACE = WlInterface(b"zwp_virtual_keyboard_manager_v1", 1, 1, _mgr_methods, 0, None)

_vkb_methods = _msgs((b"keymap", b"uhu", None),
                     (b"key", b"uuu", None))
WL_VKB_IFACE = WlInterface(b"zwp_virtual_keyboard_v1", 1, 2, _vkb_methods, 0, None)

_registry_methods = _msgs((b"bind", b"usun", NULLS4))
_registry_events = _msgs((b"global", b"usu", None),
                         (b"global_remove", b"u", None))
WL_REGISTRY_IFACE = WlInterface(b"wl_registry", 1, 1, _registry_methods, 2, _registry_events)

_GLOBAL_CB = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p,
                              ctypes.c_uint, ctypes.c_char_p, ctypes.c_uint)
_REMOVE_CB = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p)

# ---------------------------------------------------------------------------
# XKB keymap generation + validation
# ---------------------------------------------------------------------------

def build_keymap(mappings):
    """mappings: {xkb_keycode:int -> keysym:int}. Returns keymap text."""
    lines = ['xkb_keymap {',
             '  xkb_keycodes "hangeul" {',
             '    minimum = 8;',
             '    maximum = 255;']
    for kc in sorted(mappings):
        lines.append(f'    <K{kc}> = {kc};')
    lines += ['  };',
              '  xkb_types "hangeul" {',
              '    type "ONE_LEVEL" {',
              '      modifiers = None;',
              '      map[None] = Level1;',
              '      level_name[Level1] = "Any";',
              '    };',
              '  };',
              '  xkb_compatibility "hangeul" {',
              '  };',
              '  xkb_symbols "hangeul" {',
              '    name[Group1] = "Hangeul";']
    for kc in sorted(mappings):
        ks = mappings[kc]
        lines.append(f'    key <K{kc}> {{ type[Group1] = "ONE_LEVEL", '
                     f'symbols[Group1] = [ {ks} ] }};')
    lines += ['  };', '};']
    return "\n".join(lines) + "\n"


_xkbcommon = None
_xkbcommon_lock = threading.Lock()


def _load_xkbcommon():
    """Load libxkbcommon once and configure its function signatures."""
    global _xkbcommon
    if _xkbcommon is None:
        with _xkbcommon_lock:
            if _xkbcommon is None:
                lib = ctypes.CDLL(XKBCOMMON_LIB)
                lib.xkb_context_new.argtypes = [ctypes.c_int]
                lib.xkb_context_new.restype = ctypes.c_void_p
                lib.xkb_keymap_new_from_string.argtypes = [
                    ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_int]
                lib.xkb_keymap_new_from_string.restype = ctypes.c_void_p
                lib.xkb_context_unref.argtypes = [ctypes.c_void_p]
                lib.xkb_context_unref.restype = None
                lib.xkb_keymap_unref.argtypes = [ctypes.c_void_p]
                lib.xkb_keymap_unref.restype = None
                _xkbcommon = lib
    return _xkbcommon


def validate_keymap(text):
    """Compile the keymap text with libxkbcommon; return (ok, message)."""
    lib = _load_xkbcommon()
    ctx = lib.xkb_context_new(0)
    if not ctx:
        return False, "xkb_context_new failed"
    km = None
    try:
        km = lib.xkb_keymap_new_from_string(ctx, text.encode(), 1, 0)  # TEXT_V1, NO_FLAGS
        ok = bool(km)
        return ok, "compiled" if ok else "xkb_keymap_new_from_string returned NULL"
    finally:
        if km:
            lib.xkb_keymap_unref(km)
        lib.xkb_context_unref(ctx)


# ---------------------------------------------------------------------------
# injector
# ---------------------------------------------------------------------------

def _unicode_keysym(ch):
    cp = ord(ch)
    return cp if 0x20 <= cp <= 0x7e else 0x01000000 + cp


# fixed action keys: xkb keycode = Linux evdev keycode + 8
FIXED_KEYS = {
    "escape":  (9,  0xff1b),
    "backspace": (22, 0xff08),
    "tab":     (23, 0xff09),
    "return":  (36, 0xff0d),
    "space":   (65, 0x0020),
}


class VirtualKeyboardInjector:
    """Owns one Wayland connection + one virtual keyboard device.

    inject_* are thread-safe (serialized by an internal lock); the Wayland
    I/O happens inline so keep the payloads small (they are: a few events).
    """

    def __init__(self, socket=None, verbose=False):
        self.verbose = verbose
        self.lib = ctypes.CDLL(WAYLAND_LIB)
        lib = self.lib
        lib.wl_display_connect.restype = ctypes.c_void_p
        lib.wl_proxy_marshal_array_constructor.restype = ctypes.c_void_p
        lib.wl_proxy_marshal_array_constructor.argtypes = [
            ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(WlArgument), ctypes.c_void_p]
        lib.wl_proxy_marshal_array.restype = None
        lib.wl_proxy_marshal_array.argtypes = [
            ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(WlArgument)]
        lib.wl_proxy_add_listener.restype = ctypes.c_int
        lib.wl_proxy_add_listener.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        lib.wl_display_roundtrip.restype = ctypes.c_int
        lib.wl_display_roundtrip.argtypes = [ctypes.c_void_p]
        lib.wl_display_flush.restype = ctypes.c_int
        lib.wl_display_flush.argtypes = [ctypes.c_void_p]
        lib.wl_proxy_destroy.restype = None
        lib.wl_proxy_destroy.argtypes = [ctypes.c_void_p]
        lib.wl_display_disconnect.restype = None
        lib.wl_display_disconnect.argtypes = [ctypes.c_void_p]

        name = socket.encode() if socket else None
        self.display = lib.wl_display_connect(name)
        if not self.display:
            raise RuntimeError("wl_display_connect failed — is the Wayland compositor up?")

        self._lock = threading.RLock()
        self._keepalive = []          # keep callback objects alive
        self.globals = {}             # name -> (iface, version)

        # wl_display.get_registry is not an exported symbol — marshal it directly
        # (display request opcode 1, new_id constructed with our registry interface)
        registry = lib.wl_proxy_marshal_array_constructor(
            self.display, 1, (WlArgument * 1)(), ctypes.byref(WL_REGISTRY_IFACE))
        if not registry:
            raise RuntimeError("wl_display.get_registry failed")

        @ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint,
                          ctypes.c_char_p, ctypes.c_uint)
        def on_global(_data, _reg, name, iface, version):
            self.globals[name] = (iface.decode(), version)

        @ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p)
        def on_remove(_data, _reg):
            pass
        self._keepalive += [on_global, on_remove]
        # libwayland stores the listener pointer without copying: keep the
        # array alive on self for the lifetime of the registry proxy
        self._registry_listener = (ctypes.c_void_p * 2)(
            ctypes.cast(on_global, ctypes.c_void_p),
            ctypes.cast(on_remove, ctypes.c_void_p))
        lib.wl_proxy_add_listener(
            registry, ctypes.cast(self._registry_listener, ctypes.c_void_p), None)
        lib.wl_display_roundtrip(self.display)

        seat_name = next((n for n, (i, _) in self.globals.items() if i == "wl_seat"), None)
        mgr_name = next((n for n, (i, _) in self.globals.items()
                         if i == "zwp_virtual_keyboard_manager_v1"), None)
        if mgr_name is None:
            raise RuntimeError("compositor does not expose zwp_virtual_keyboard_manager_v1")
        if seat_name is None:
            raise RuntimeError("compositor does not expose wl_seat")

        self.seat = self._bind(registry, seat_name, WL_SEAT_IFACE, 1)
        self.manager = self._bind(registry, mgr_name, WL_VKB_MANAGER_IFACE, 1)
        lib.wl_display_roundtrip(self.display)

        args = (WlArgument * 1)()
        args[0].o = ctypes.c_void_p(self.seat)
        self.keyboard = lib.wl_proxy_marshal_array_constructor(
            self.manager, 0, args, ctypes.byref(WL_VKB_IFACE))
        if not self.keyboard:
            raise RuntimeError("create_virtual_keyboard failed")
        lib.wl_display_roundtrip(self.display)

        # char -> keycode cache, insertion ordered for LRU eviction
        self._kcmap = OrderedDict()
        self._next_kc = 24          # first free keycode after the fixed ones
        self._fixed = {name: kc for name, (kc, _ks) in FIXED_KEYS.items()}
        self._send_keymap()

        self._t = 0                 # event timestamp (ms)

    # -- protocol helpers ---------------------------------------------------

    def _bind(self, registry, name, iface, version):
        args = (WlArgument * 3)()
        args[0].u = name
        args[1].s = iface.name
        args[2].u = version
        proxy = self.lib.wl_proxy_marshal_array_constructor(
            registry, 0, args, ctypes.byref(iface))
        if not proxy:
            raise RuntimeError(f"binding {iface.name.decode()} failed")
        return proxy

    def _mappings(self):
        # dynamic entries first, fixed entries last so fixed keycodes
        # (return/space/etc.) can never be shadowed by a dynamic mapping
        m = {}
        for keysym, kc in self._kcmap.items():
            m[kc] = keysym
        for name, (kc, ks) in FIXED_KEYS.items():
            m[kc] = ks
        return m

    def _send_keymap(self):
        text = build_keymap(self._mappings())
        ok, msg = validate_keymap(text)
        if not ok:
            raise RuntimeError(f"generated keymap does not compile: {msg}")
        fd = os.memfd_create("hangeul-osk-keymap")
        data = text.encode()
        os.write(fd, data)
        os.lseek(fd, 0, 0)
        args = (WlArgument * 3)()
        args[0].u = 1            # XKB_KEYMAP_FORMAT_TEXT_V1
        args[1].i = fd
        args[2].u = len(data)
        self.lib.wl_proxy_marshal_array(self.keyboard, 0, args)
        self.lib.wl_display_roundtrip(self.display)
        os.close(fd)

    def _ensure_keysym(self, keysym):
        if keysym in self._kcmap:
            return
        reserved = set(self._fixed.values())
        # skip fixed keycodes (escape/backspace/tab/return/space) when allocating
        while self._next_kc <= 255 and self._next_kc in reserved:
            self._next_kc += 1
        if self._next_kc > 255:
            # evict the least-recently-used non-reserved char keycode and reuse it
            old_ks = next((ks for ks, old_kc in self._kcmap.items()
                           if old_kc not in reserved), None)
            if old_ks is None:
                raise RuntimeError("no evictable non-reserved keycode available")
            kc = self._kcmap.pop(old_ks)
        else:
            kc = self._next_kc
            self._next_kc += 1
        self._kcmap[keysym] = kc
        self._send_keymap()

    def _press(self, keycode):
        """Press+release an XKB keycode (the numbering used by our keymap).

        The zwp_virtual_keyboard_v1 `key` event takes a **raw evdev** code,
        which is xkb - 8: smithay does `Keycode::from(self.key + 8)`
        (wayland/virtual_keyboard/input.rs). Sending xkb keycodes directly
        adds another 8 and the keymap lookup misses -> NoSymbol -> nothing
        is typed.  (wtype sends 1 for its <K1> = 9 entry.)
        """
        lib = self.lib
        evdev = keycode - 8
        self._t += 1
        args = (WlArgument * 3)()
        args[0].u = self._t
        args[1].u = evdev
        args[2].u = 1             # press
        lib.wl_proxy_marshal_array(self.keyboard, 1, args)
        lib.wl_display_flush(self.display)
        time.sleep(0.012)
        self._t += 1
        args = (WlArgument * 3)()
        args[0].u = self._t
        args[1].u = evdev
        args[2].u = 0             # release
        lib.wl_proxy_marshal_array(self.keyboard, 1, args)
        lib.wl_display_flush(self.display)
        time.sleep(0.012)

    # -- public API -----------------------------------------------------------

    def inject_char(self, ch, count=1):
        """Inject a character (Hangul syllable/jamo/ASCII punctuation) count times."""
        with self._lock:
            for _ in range(count):
                ks = _unicode_keysym(ch)
                self._ensure_keysym(ks)
                kc = self._kcmap[ks]
                # move to most-recently-used
                self._kcmap.move_to_end(ks)
                self._press(kc)
            self.lib.wl_display_roundtrip(self.display)

    def inject_key(self, name):
        """Inject a fixed key: escape/backspace/tab/return/space."""
        with self._lock:
            kc = self._fixed[name]
            self._press(kc)
            self.lib.wl_display_roundtrip(self.display)

    def inject_text(self, text):
        for ch in text:
            if ch == " ":
                self.inject_key("space")
            elif ch == "\n":
                self.inject_key("return")
            else:
                self.inject_char(ch)

    def close(self):
        with self._lock:
            lib = self.lib
            if self.keyboard:
                lib.wl_proxy_destroy(self.keyboard)
                self.keyboard = None
            if self.display:
                lib.wl_display_disconnect(self.display)
                self.display = None
