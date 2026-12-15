#!/usr/bin/env python3
"""Hangeul on-screen keyboard for Wayland (niri et al).

- GTK3 + gtk-layer-shell: bottom-docked overlay surface on the output hosting
  the focused window, keyboard_mode NONE (clicks never steal focus from the
  app you are typing into), full monitor width.
- Overlay-IME mode: while shown, the fcitx5 input method is switched to
  `hangul` (fcitx5-hangul) so the PHYSICAL keyboard types Korean too; on hide
  the previous IM is restored.  OSK keys send the Dubeolsik ASCII letters
  through the same fcitx5 pipeline, exactly like a physical keyboard.
- Fallback (no fcitx5-hangul): Hangul 2-set composition INSIDE the keyboard
  (hangul.py) with precomposed syllables injected.
- Text injection via zwp_virtual_keyboard_manager_v1 with a custom XKB keymap
  (Unicode keysyms) — see wlvk.py.

Signals (like wvkbd/sysboard):
  SIGUSR1  hide       SIGUSR2  show       SIGRTMIN  toggle
"""

import os
import signal
import subprocess
import sys

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gtk, Gdk, GLib, GtkLayerShell

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hangul import HangulComposer, SHIFT_CONS
from wlvk import VirtualKeyboardInjector

# ---------------------------------------------------------------------------
# layouts
# ---------------------------------------------------------------------------

SHIFT_JUNG = {"ㅏ": "ㅐ", "ㅐ": "ㅒ", "ㅑ": "ㅒ", "ㅓ": "ㅔ", "ㅔ": "ㅖ",
              "ㅕ": "ㅖ", "ㅗ": "ㅘ", "ㅜ": "ㅝ", "ㅡ": "ㅢ"}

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

SYM_ROWS = [
    ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"],
    ["@", "#", "$", "%", "&", "*", "(", ")", "'", '"'],
    ["-/_", "+/=", ":/;", "!/?", "</>", "[/]", "]/}", "Backspace"],
]
SYM_BOTTOM = ["한/영", ",", "Space", ".", "Hide", "Enter"]

CSS = b"""
window { background: rgba(30, 32, 38, 0.92); }
#preview {
    color: #a6e3a1; font-size: 22px; font-weight: bold;
    padding: 4px 12px; min-height: 26px;
}
button {
    background: rgba(69, 74, 88, 0.9);
    color: #e8e8ea; font-size: 17px;
    border-radius: 6px; border: 1px solid rgba(255,255,255,0.07);
    padding: 0; margin: 2px; min-height: 40px; min-width: 34px;
}
button:hover { background: rgba(88, 94, 110, 0.95); }
button:active { background: #585b70; }
button.action { background: rgba(49, 53, 63, 0.95); color: #cdd6f4; font-size: 13px; }
button.shift-on { background: #89b4fa; color: #1e1e26; }
button.modetoggle { background: rgba(137, 180, 250, 0.25); }
"""


class HangeulOSK:

    def __init__(self):
        self.injector = VirtualKeyboardInjector()
        self.composer = HangulComposer()
        self.mode = "ko"          # ko | en
        self.symbols = False
        self.shift = False
        self._kbd_height = 236
        self._kbd_width = 800
        self.win = None
        self._cur_monitor_name = None
        self.preview = None
        self.grid_box = None
        self._shift_buttons = []
        self._mode_buttons = []
        self._saved_im = None
        self.use_ime = self._detect_ime()

        css = Gtk.CssProvider()
        css.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        for sgn, fn in ((signal.SIGUSR1, self._hide),
                        (signal.SIGUSR2, self._show),
                        (signal.SIGRTMIN, self._toggle)):
            signal.signal(sgn, fn)

        self._create_window()
        self.win.show_all()
        self._activate_ime()

    # -- fcitx5 IME glue (overlay IME mode) --------------------------------------

    @staticmethod
    def _fcitx(*args):
        env = dict(os.environ)
        env.setdefault("DBUS_SESSION_BUS_ADDRESS", "unix:path=/run/user/1000/bus")
        env.setdefault("XDG_RUNTIME_DIR", "/run/user/1000")
        try:
            r = subprocess.run(["fcitx5-remote", *args], capture_output=True,
                               text=True, timeout=3, env=env)
            return r.stdout.strip()
        except Exception:
            return ""

    def _detect_ime(self):
        """True when fcitx5 knows the Hangul IM (fcitx5-hangul installed)."""
        return bool(self._fcitx("-m", "hangul"))

    def _activate_ime(self):
        """OSK shown: remember current IM, switch to hangul (ko) / us (en)."""
        if not self.use_ime:
            return
        if self._saved_im is None:
            self._saved_im = self._fcitx("-n") or None
        target = "hangul" if (self.mode == "ko" and not self.symbols) else "keyboard-us"
        self._fcitx("-s", target)

    def _deactivate_ime(self):
        """OSK hidden: restore whatever IM was active before."""
        if not self.use_ime:
            return
        if self._saved_im:
            self._fcitx("-s", self._saved_im)
        self._saved_im = None

    def _sync_ime_mode(self):
        if not self.use_ime:
            return
        target = "hangul" if (self.mode == "ko" and not self.symbols) else "keyboard-us"
        self._fcitx("-s", target)

    # -- window management -------------------------------------------------------

    def _focused_output_name(self):
        """Output (connector) hosting the focused window; falls back to
        niri's focused-output (which follows the pointer) when no window."""
        import json as _json
        try:
            out = subprocess.run(["niri", "msg", "-j", "focused-window"],
                                 capture_output=True, text=True, timeout=3)
            win = _json.loads(out.stdout) if out.stdout.strip() else None
            if win and win.get("workspace_id") is not None:
                wout = subprocess.run(["niri", "msg", "-j", "workspaces"],
                                      capture_output=True, text=True, timeout=3)
                for ws in _json.loads(wout.stdout):
                    if ws.get("id") == win["workspace_id"]:
                        return ws.get("output")
        except Exception:
            pass
        try:
            out = subprocess.run(["niri", "msg", "-j", "focused-output"],
                                 capture_output=True, text=True, timeout=3)
            return _json.loads(out.stdout).get("name")
        except Exception:
            return None

    def _monitor_for_name(self, name):
        """Match a GdkMonitor to a niri output name by logical geometry.

        GdkWaylandMonitor has no connector name in GTK3 (no get_connector),
        so compare each Gdk monitor's geometry with the output's logical
        rectangle reported by `niri msg -j outputs`."""
        if not name:
            return None
        import json as _json
        try:
            out = subprocess.run(["niri", "msg", "-j", "outputs"],
                                 capture_output=True, text=True, timeout=3)
            lg = (_json.loads(out.stdout).get(name) or {}).get("logical") or {}
        except Exception:
            return None
        if not lg:
            return None
        disp = Gdk.Display.get_default()
        for i in range(disp.get_n_monitors()):
            m = disp.get_monitor(i)
            g = m.get_geometry()
            if (abs(g.x - lg["x"]) <= 2 and abs(g.y - lg["y"]) <= 2
                    and abs(g.width - lg["width"]) <= 2
                    and abs(g.height - lg["height"]) <= 2):
                return m
        return None

    def _create_window(self):
        self.win = Gtk.Window()
        GtkLayerShell.init_for_window(self.win)
        GtkLayerShell.set_layer(self.win, GtkLayerShell.Layer.OVERLAY)
        GtkLayerShell.set_keyboard_mode(self.win, GtkLayerShell.KeyboardMode.NONE)
        for edge in (GtkLayerShell.Edge.BOTTOM, GtkLayerShell.Edge.LEFT,
                     GtkLayerShell.Edge.RIGHT):
            GtkLayerShell.set_anchor(self.win, edge, True)
        GtkLayerShell.set_exclusive_zone(self.win, self._kbd_height)

        # place the keyboard on the currently focused output (niri follows the
        # pointer for "focused output"); set_monitor must happen pre-realize
        name = self._focused_output_name()
        self._cur_monitor_name = name
        mon = self._monitor_for_name(name)
        if mon is not None:
            GtkLayerShell.set_monitor(self.win, mon)
            # stretch to the full monitor width deterministically
            gw = mon.get_geometry().width
            self.win.set_size_request(gw, self._kbd_height)
            print(f"[osk] window on output {name!r} ({gw}x{self._kbd_height})", file=sys.stderr, flush=True)
        else:
            print(f"[osk] no monitor matched output {name!r}", file=sys.stderr, flush=True)

        self.preview = Gtk.Label()
        self.preview.set_name("preview")
        self.preview.set_halign(Gtk.Align.START)
        self.preview.set_valign(Gtk.Align.CENTER)
        self.preview.set_text("")
        self.grid_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self._shift_buttons = []
        self._mode_buttons = []
        self._rebuild()

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        outer.pack_start(self.preview, False, False, 0)
        outer.pack_start(self.grid_box, True, True, 0)
        self.win.add(outer)

    # -- window visibility -----------------------------------------------------

    def _hide(self, *a):
        GLib.idle_add(self._do_hide)

    def _show(self, *a):
        GLib.idle_add(self._do_show)

    def _toggle(self, *a):
        GLib.idle_add(self._do_toggle)

    def _do_hide(self):
        self._deactivate_ime()
        self.win.hide()

    def _do_show(self):
        name = self._focused_output_name()
        if name != self._cur_monitor_name:
            old = self.win
            self.win = None
            old.destroy()
            self._create_window()
        self.win.show_all()
        self._activate_ime()

    def _do_toggle(self):
        if self.win.get_visible():
            self._do_hide()
        else:
            self._do_show()

# -- UI construction ---------------------------------------------------------

    def _rebuild(self):
        for child in self.grid_box.get_children():
            self.grid_box.remove(child)
        self._shift_buttons.clear()
        self._mode_buttons.clear()

        rows = (SYM_ROWS if self.symbols else
                KO_ROWS if self.mode == "ko" else EN_ROWS)
        bottom = KO_BOTTOM

        rows_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        for row in rows:
            hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
            hbox.set_halign(Gtk.Align.CENTER)
            for label in row:
                hbox.pack_start(self._mk_button(label), True, True, 0)
            rows_box.pack_start(hbox, True, True, 0)
        hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        hbox.set_halign(Gtk.Align.CENTER)
        for label in bottom:
            hbox.pack_start(self._mk_button(label, bottom=True), True, True, 0)
        rows_box.pack_start(hbox, True, True, 0)
        self.grid_box.add(rows_box)
        self.grid_box.show_all()

    def _mk_button(self, label, bottom=False):
        btn = Gtk.Button(label=self._display_label(label))
        if label in ("Shift", "Backspace", "Space", "Enter", "Hide", "한/영"):
            btn.get_style_context().add_class("action")
            if label == "한/영":
                btn.get_style_context().add_class("modetoggle")
                self._mode_buttons.append(btn)
            elif label == "Shift":
                self._shift_buttons.append(btn)
        elif self.shift and label in SHIFT_JUNG:
            btn.get_style_context().add_class("shift-on")
        btn.connect("clicked", self.on_key, label)
        return btn

    def _display_label(self, label):
        if self.symbols:
            if label == "-/_": return "-"
            if label == "+/=": return "+"
            if label == ":/;": return ":"
            if label == "!/?": return "!"
            if label == "</>": return "<"
            if label == "[/]": return "["
            if label == "]/}": return "]"
            return label
        if label in ("Shift", "Backspace", "Space", "Enter", "Hide", "한/영"):
            return {"Shift": "⇧", "Backspace": "⌫", "Space": "␣",
                    "Enter": "⏎", "Hide": "▽", "한/영": "한/영"}[label]
        if self.mode == "ko" and self.shift:
            if label in SHIFT_JUNG:
                return SHIFT_JUNG[label]
            if label in SHIFT_CONS and SHIFT_CONS[label] != label:
                return SHIFT_CONS[label]
        if self.mode == "en" and self.shift and len(label) == 1 and label.isalpha():
            return label.upper()
        return label

    # -- key dispatch -------------------------------------------------------------

    def _update_shift_visual(self):
        for btn in self._shift_buttons:
            ctx = btn.get_style_context()
            if self.shift:
                ctx.add_class("shift-on")
            else:
                ctx.remove_class("shift-on")
        self._rebuild()

    def _effective_char(self, label):
        """Map a layout label to the char actually fed/injected."""
        if self.symbols:
            m = {"-/_": "-", "+/=": "+", ":/;": ":", "!/?": "!",
                 "</>": "<", "[/]": "[", "]/}": "]"}
            return m.get(label, label)
        if self.mode == "ko" and self.shift:
            if label in SHIFT_JUNG:
                return SHIFT_JUNG[label]
            if label in SHIFT_CONS:
                return SHIFT_CONS[label]
        if self.mode == "en" and self.shift and label.isalpha():
            return label.upper()
        return label

    def on_key(self, btn, label):
        was_shift = self.shift

        if label == "Shift":
            self.shift = not self.shift
            self._update_shift_visual()
            return
        if label == "한/영":
            self._flush_preview()
            self.mode = "en" if self.mode == "ko" else "ko"
            self.symbols = False
            self.shift = False
            self._sync_ime_mode()
            self._rebuild()
            return
        if label == "Hide":
            self._hide()
            return

        ch = self._effective_char(label)

        if label == "Backspace":
            if self.mode == "ko" and not self.use_ime and self.composer.buffer():
                self.composer.backspace()
            else:
                self.injector.inject_key("backspace")
            self._refresh_preview()
        elif label == "Space":
            self._flush_preview()
            self.injector.inject_key("space")
        elif label == "Enter":
            self._flush_preview()
            self.injector.inject_key("return")
        elif self.mode == "ko" and self.use_ime:
            # IME mode: send the Dubeolsik key(s) through fcitx5-hangul,
            # exactly like the physical keyboard does.
            seq = DUBEOLSIK.get(ch)
            if seq:
                for c in seq:
                    self.injector.inject_char(c)
            else:
                self.injector.inject_char(ch)
        elif self.mode == "ko":
            # fallback (no fcitx5-hangul): internal composer + precomposed inject
            from hangul import is_jamo
            if not is_jamo(ch):
                self._flush_preview()
                self.injector.inject_char(ch)
            else:
                self.composer.feed(ch)
                if (hasattr(self.composer, "_pending_flush")
                        or hasattr(self.composer, "_pending_new_consonant")
                        or hasattr(self.composer, "_pending_split_commit")):
                    self._flush_preview()
                else:
                    self._refresh_preview()
        else:
            self.injector.inject_char(ch)

        # shift auto-release after one shifted keypress
        if was_shift and label != "Shift":
            self.shift = False
            self._rebuild()
            self._refresh_preview()

    def _flush_preview(self):
        """Commit the composing syllable, inject it, echo briefly."""
        text = self.composer.flush()
        self.preview.set_text(text)
        if text:
            self.injector.inject_char(text)
        if text:
            GLib.timeout_add(350, lambda: self.preview.set_text(""), None)

    def _refresh_preview(self):
        self.preview.set_text("" if self.use_ime else self.composer.buffer())

    def run(self):
        Gtk.main()


if __name__ == "__main__":
    app = HangeulOSK()
    app.run()
