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

import argparse
import os
import signal
import subprocess
import sys
import threading

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gtk, Gdk, GLib, GtkLayerShell, Pango

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import load_config
from hangul import HangulComposer
from layout import (ACTION_LABELS, DUBEOLSIK, KO_ROWS, KO_BOTTOM,
                    EN_ROWS, EN_BOTTOM, shifted_label)
from physkeys import PhysicalKeyboardListener, labels_for_held
from wlvk import VirtualKeyboardInjector

_KO_LANGUAGE = Pango.Language.from_string("ko")


def _style_label(widget):
    """Force Korean language on the Pango layout so composed Hangul (한/영)
    renders as syllable blocks even when the process locale is unset or C."""
    attrs = Pango.AttrList()
    attrs.insert(Pango.attr_language_new(_KO_LANGUAGE))
    widget.set_attributes(attrs)

# niri event-stream events that may change which output has the focused window
_FOCUS_EVENTS = {"WindowFocusChanged", "WorkspaceActivated",
                 "WorkspaceActiveWindowChanged", "WindowsChanged",
                 "WorkspacesChanged"}

# ---------------------------------------------------------------------------
# layouts (see layout.py)
# ---------------------------------------------------------------------------

CSS_TEMPLATE = """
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
button.key-pressed { background: __HIGHLIGHT__; color: #1e1e26; }
"""


class HangeulOSK:

    def __init__(self, config_path=None, hidden=False):
        self.cfg = load_config(config_path)
        self.injector = VirtualKeyboardInjector()
        self.composer = HangulComposer()
        self.mode = "ko"          # ko | en
        self.shift = False
        self._kbd_height = 236
        self._kbd_width = 800
        self.win = None
        self._cur_monitor_name = None
        self.preview = None
        self.grid_box = None
        self._shift_buttons = []
        self._mode_buttons = []
        self._buttons_by_label = {}
        self._phys_held = set()
        self._phys_listener = None
        self._stop_event = threading.Event()
        self._follow_check_src = None
        self._preview_clear_src = None
        self._saved_im = None
        self.use_ime = self._detect_ime()

        css = Gtk.CssProvider()
        css.load_from_data(CSS_TEMPLATE.replace(
            "__HIGHLIGHT__", self.cfg["highlight_color"]).encode())
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        for sgn, fn in ((signal.SIGUSR1, self._hide),
                        (signal.SIGUSR2, self._show),
                        (signal.SIGRTMIN, self._toggle)):
            signal.signal(sgn, fn)

        self._create_window()
        if not hidden:
            self.win.show_all()
            self._activate_ime()
        if self.cfg.get("follow_active_window", True):
            self._start_focus_watcher()
        if self.cfg.get("highlight_physical_keys", True):
            self._start_phys_listener()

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

    def _ime_target(self):
        return "hangul" if self.mode == "ko" else "keyboard-us"

    def _activate_ime(self):
        """OSK shown: remember current IM, switch to hangul (ko) / us (en)."""
        if not self.use_ime:
            return
        if self._saved_im is None:
            self._saved_im = self._fcitx("-n") or None
        self._fcitx("-s", self._ime_target())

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
        self._fcitx("-s", self._ime_target())

    # -- window management -------------------------------------------------------

    def _focused_output_name(self, allow_pointer_fallback=True):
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
        if not allow_pointer_fallback:
            return None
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

    def _create_window(self, name=None, mon=None):
        if name is None:
            name = self._focused_output_name()
        self._cur_monitor_name = name
        self.win = Gtk.Window()
        GtkLayerShell.init_for_window(self.win)
        GtkLayerShell.set_layer(self.win, GtkLayerShell.Layer.OVERLAY)
        GtkLayerShell.set_keyboard_mode(self.win, GtkLayerShell.KeyboardMode.NONE)
        for edge in (GtkLayerShell.Edge.BOTTOM, GtkLayerShell.Edge.LEFT,
                     GtkLayerShell.Edge.RIGHT):
            GtkLayerShell.set_anchor(self.win, edge, True)
        GtkLayerShell.set_exclusive_zone(self.win, self._kbd_height)

        # place the keyboard on the output hosting the focused window;
        # set_monitor must happen before realize (so moving = new window)
        if mon is None:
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
        _style_label(self.preview)
        self.grid_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self._shift_buttons = []
        self._mode_buttons = []
        self._buttons_by_label = {}
        self._rebuild()

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        outer.pack_start(self.preview, False, False, 0)
        outer.pack_start(self.grid_box, True, True, 0)
        self.win.add(outer)

    def _relocate(self, name, show=False):
        """Recreate the layer-shell window on output `name`.

        gtk-layer-shell requires set_monitor() before the surface is realized,
        so a monitor change means building a fresh window.  The new one is
        shown before the old one is destroyed so there is no gap."""
        mon = self._monitor_for_name(name)
        if mon is None:
            print(f"[osk] follow: no monitor matched output {name!r}",
                  file=sys.stderr, flush=True)
            return False
        old_win = self.win
        was_visible = bool(old_win and old_win.get_visible())
        self._create_window(name, mon=mon)
        if show or was_visible:
            self.win.show_all()
        if old_win is not None:
            old_win.destroy()
        if was_visible:
            print(f"[osk] followed focused window to output {name!r}",
                  file=sys.stderr, flush=True)
        return True

    # -- follow focused window across outputs -----------------------------------

    def _start_focus_watcher(self):
        threading.Thread(target=self._focus_watcher_loop, name="niri-focus",
                         daemon=True).start()

    def _focus_watcher_loop(self):
        """Subscribe to `niri msg -j event-stream` (JSON lines) and poke the
        main loop whenever focus/workspace events could change our output."""
        import json as _json
        while not self._stop_event.is_set():
            try:
                proc = subprocess.Popen(
                    ["niri", "msg", "-j", "event-stream"],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    text=True, bufsize=1)
            except Exception as exc:
                print(f"[osk] focus watcher: cannot start niri event-stream: {exc}",
                      file=sys.stderr, flush=True)
                self._stop_event.wait(2.0)
                continue
            try:
                for line in proc.stdout:
                    if self._stop_event.is_set():
                        break
                    line = line.strip()
                    if not line.startswith("{"):
                        continue
                    try:
                        data = _json.loads(line)
                    except Exception:
                        continue
                    if isinstance(data, dict) and any(k in _FOCUS_EVENTS for k in data):
                        GLib.idle_add(self._schedule_follow_check)
            except Exception as exc:
                print(f"[osk] focus watcher read error: {exc}",
                      file=sys.stderr, flush=True)
            finally:
                try:
                    proc.terminate()
                    proc.wait(timeout=1)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
            if not self._stop_event.is_set():
                self._stop_event.wait(1.0)

    def _schedule_follow_check(self):
        if self._follow_check_src is None:
            self._follow_check_src = GLib.timeout_add(150, self._follow_check_now)
        return False

    def _follow_check_now(self):
        self._follow_check_src = None
        if not self.cfg.get("follow_active_window", True):
            return False
        if not self.win or not self.win.get_visible():
            return False
        name = self._focused_output_name(allow_pointer_fallback=False)
        if name and name != self._cur_monitor_name:
            self._relocate(name)
        return False

    # -- window visibility -----------------------------------------------------

    def _hide(self, *a):
        GLib.idle_add(self._do_hide)

    def _show(self, *a):
        GLib.idle_add(self._do_show)

    def _toggle(self, *a):
        GLib.idle_add(self._do_toggle)

    def _do_hide(self):
        self._phys_held.clear()
        self._deactivate_ime()
        self.win.hide()
        self._apply_highlights()
        self._refresh_labels()

    def _do_show(self):
        name = self._focused_output_name()
        if name and name != self._cur_monitor_name:
            self._relocate(name)
        self.win.show_all()
        self._activate_ime()
        self._apply_highlights()
        self._refresh_labels()

    def _do_toggle(self):
        if self.win.get_visible():
            self._do_hide()
        else:
            self._do_show()

    # -- physical-key highlighting ---------------------------------------------

    def _start_phys_listener(self):
        self._phys_listener = PhysicalKeyboardListener(
            lambda key, pressed: GLib.idle_add(self._on_phys_event, key, pressed))
        self._phys_listener.start()

    def _on_phys_event(self, key, pressed):
        if not self.win or not self.win.get_visible():
            if not pressed:
                self._phys_held.discard(key)
            return False
        if pressed:
            self._phys_held.add(key)
        else:
            self._phys_held.discard(key)
        if key == "Shift":
            # key caps show their shifted legends while Shift is held
            self._refresh_labels()
        self._apply_highlights()
        return False

    def _shift_effective(self):
        """True while key caps should show shifted legends: the on-screen ⇧
        is latched or a physical Shift key is held down."""
        return self.shift or "Shift" in self._phys_held

    def _refresh_labels(self):
        """Refresh every key cap for the current view and shift state in
        place (keeps button widgets, classes and highlights intact)."""
        for label, btn in self._buttons_by_label.items():
            child = btn.get_child()
            if child is not None:
                child.set_text(self._display_label(label))

    def _apply_highlights(self):
        targets = labels_for_held(self._phys_held, self.mode)
        for label, btn in self._buttons_by_label.items():
            ctx = btn.get_style_context()
            if label in targets:
                ctx.add_class("key-pressed")
            else:
                ctx.remove_class("key-pressed")

# -- UI construction ---------------------------------------------------------

    def _rebuild(self):
        for child in self.grid_box.get_children():
            self.grid_box.remove(child)
        self._shift_buttons.clear()
        self._mode_buttons.clear()
        self._buttons_by_label.clear()

        rows = KO_ROWS if self.mode == "ko" else EN_ROWS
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
        self._apply_highlights()

    def _mk_button(self, label, bottom=False):
        btn = Gtk.Button(label=self._display_label(label))
        _style_label(btn.get_child())
        self._buttons_by_label[label] = btn
        if label in ACTION_LABELS:
            btn.get_style_context().add_class("action")
            if label == "한/영":
                btn.get_style_context().add_class("modetoggle")
                self._mode_buttons.append(btn)
            elif label == "Shift":
                self._shift_buttons.append(btn)
        btn.connect("clicked", self.on_key, label)
        return btn

    def _display_label(self, label):
        if label in ACTION_LABELS:
            return ACTION_LABELS[label]
        if self._shift_effective():
            return shifted_label(label, self.mode)
        return label

    # -- key dispatch -------------------------------------------------------------

    def _update_shift_visual(self):
        for btn in self._shift_buttons:
            ctx = btn.get_style_context()
            if self.shift:
                ctx.add_class("shift-on")
            else:
                ctx.remove_class("shift-on")
        self._refresh_labels()

    def _effective_char(self, label):
        """Map a layout label to the char actually fed/injected."""
        if label in ACTION_LABELS:
            return label
        if self._shift_effective():
            return shifted_label(label, self.mode)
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
            self._update_shift_visual()
            self._refresh_preview()

    def _cancel_preview_clear(self):
        """Cancel any pending preview-clear timer (safe if already fired)."""
        if self._preview_clear_src is not None:
            GLib.source_remove(self._preview_clear_src)
            self._preview_clear_src = None

    def _clear_preview(self):
        self._preview_clear_src = None
        self.preview.set_text("")
        return False

    def _flush_preview(self):
        """Commit the composing syllable, inject it, echo briefly."""
        self._cancel_preview_clear()
        text = self.composer.flush()
        if text:
            self.injector.inject_char(text)
        buffer = self.composer.buffer()
        if buffer:
            # a new syllable is already composing; show it, not the commit
            self.preview.set_text(buffer)
        else:
            self.preview.set_text(text)
            if text:
                self._preview_clear_src = GLib.timeout_add(
                    350, self._clear_preview)

    def _refresh_preview(self):
        self._cancel_preview_clear()
        self.preview.set_text("" if self.use_ime else self.composer.buffer())

    def run(self):
        Gtk.main()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Hangul on-screen keyboard")
    parser.add_argument("--config", help="path to config JSON "
                        "(default: ~/.config/hangeul-osk/config.json)")
    parser.add_argument("--hidden", action="store_true",
                        help="start hidden; use SIGUSR2/toggle to show")
    args = parser.parse_args()
    app = HangeulOSK(config_path=args.config, hidden=args.hidden)
    app.run()
