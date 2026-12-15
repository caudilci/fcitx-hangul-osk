# hangeul-osk — implementation status

_Last updated: 2026-12-15 (Bazzite / Fedora 45, niri 26.04, Noctalia)_

## TL;DR — where we are

| piece | state |
|---|---|
| OSK window (GTK3 + gtk-layer-shell overlay, bottom, full monitor width, `keyboard_interactivity=NONE`) | ✅ works |
| Placement on the **focused window's** output (not the pointer's) | ✅ fixed, verified in log |
| Hide / show / toggle via signals | ✅ works |
| **Key injection via `zwp_virtual_keyboard_manager_v1`** | ✅ **root cause found & fixed today** (see below) |
| Overlay-IME: OSK shown → `fcitx5-remote -s hangul`; hidden → restore previous IM | ✅ works (verified `fcitx5-remote -n` flips) |
| Physical keyboard Korean via `fcitx5-hangul` while OSK is visible | ✅ verified (`rks` → 간, `dkssud` → 안녕 earlier; `gks` → 한 in kwrite today) |
| OSK key click → fcitx5 → kwrite | ⚠️ expected to work since the injector fix; **real mouse-click test not yet re-run** after the fix (same code path as the verified direct injection) |
| Fallback composer (`hangul.py`, no fcitx5-hangul) | ✅ unit tests pass (19 cases, plus exhaustive 11 172-syllable round-trip done earlier) |
| Permanent install (`~/.local/share/hangeul-osk`, launcher, niri autostart, keybind) | ❌ not done — still running from scratch dir; this repo is the canonical copy |

## What was broken today (and why)

**Symptom:** clicking OSK keys typed nothing; later, even direct
`wlvk.VirtualKeyboardInjector.inject_text("xyz")` into a focused kwrite /
alacritty produced nothing. `wtype` (reference client) worked fine.

**Root cause — protocol keycode off-by-8.** `zwp_virtual_keyboard_v1.key` takes a
**raw evdev keycode**; smithay converts it with `+8` to an xkb keycode:

```rust
// smithay/src/wayland/virtual_keyboard/input.rs:163
fn key_code(&self) -> input::Keycode {
    input::Keycode::from(self.key.saturating_add(8))
}
```

Our keymap is written in xkb numbering (`<K24> = 24;`), and we were sending
`24` in the `key` event → smithay looked up keycode `32` → not in the keymap →
`NoSymbol` → the compositor dropped it silently (no error, no warning).
`wtype` does the opposite: keymap `<K1> = 9;` and it sends `1`.

**Fix:** `wlvk.VirtualKeyboardInjector._press()` now sends `keycode - 8`
(evdev) in the `key` event; the keymap stays xkb-numbered.

**Proof:** focused kwrite + `fcitx5-remote -s hangul` + `wlvk ... inject_text("gks")`
→ file saved via Ctrl+S contains `한` (U+D55C).  ✓

Everything else along the way was verified as *not* the problem: niri 26.04
handles virtual keyboards like real ones (keymap swap, `KeyboardLayoutsChanged`
IPC — `niri msg event-stream` shows it), smithay compiles our minimal keymap
fine, the `no_keymap` path behaves the same, fcitx5's grab is not involved.

## Architecture

```
  GTK button clicked
        │  osk.on_key(label)
        ▼
  mode == "ko" and fcitx5 knows `hangul` (use_ime)?
        │ yes                                   │ no (fallback)
        ▼                                       ▼
  DUBEOLSIK[label] → ASCII letters         hangul.HangulComposer.feed(jamo)
  (e.g. ㅎ→"g", ㅏ→"k", ㄴ→"s", ㅘ→"hk")     → flush() → precomposed syllable
        │                                       │
        └──────────────┬────────────────────────┘
                       ▼
        wlvk.VirtualKeyboardInjector.inject_char(ch)
           • builds/extends a minimal XKB keymap (Unicode keysym = 0x01000000+cp)
           • keymap(fd) → roundtrip
           • key(time, xkb_keycode-8, 1) … key(…, 0) → roundtrip
                       ▼
        niri (zwp_virtual_keyboard_manager_v1) → focused client's wl_keyboard
                       ▼
        kwrite/Qt: Qt IM module → DBus → fcitx5-hangul → composes 한 → commits
```

- **OSK shown** → `fcitx5-remote -s hangul` (after remembering the previous IM
  from `fcitx5-remote -n`); **hidden** → `-s <saved>`.
- `한/영` → `mode = en` → `fcitx5-remote -s keyboard-us` (and `hangul` back).
- OSK surface: `OVERLAY` layer, anchored BOTTOM/LEFT/RIGHT, exclusive zone 236 px,
  `keyboard_mode NONE` (clicks never take keyboard focus), placed on the output
  of the focused window via `GtkLayerShell.set_monitor()` +
  `set_size_request(monitor_logical_width, 236)` for full-width stretch.

## Debugging notes / gotchas worth keeping

1. **Wayland protocol keycode = evdev = xkb − 8** for
   `zwp_virtual_keyboard_v1.key` (smithay adds 8).  `wtype` reference:
   `<K1> = 9` + `key(…, 1, …)`.
2. **ctypes `WlMessage` struct has 3 fields** (`name`, `signature`, `types`) —
   24-byte stride; a 2-field struct makes libwayland read `methods[1]` garbage
   → SIGSEGV.
3. `wl_display_get_registry` is **not exported** by `libwayland-client.so.0` —
   marshal it manually: `wl_proxy_marshal_array_constructor(display, 1, …, &WL_REGISTRY_IFACE)`.
4. Each interface needs a correct method-signature table for marshal
   (`keymap "uhu"`, `key "uuu"`, `registry.bind "usun"`, …).  Zero-length
   `ctypes` arrays must be replaced by a 1-slot dummy.
5. `niri msg -j focused-output` **follows the pointer**, not the focused window.
   Use `focused-window` → `workspace_id` → `workspaces[].output` (fallback:
   `focused-output`).
6. **GTK3/Wayland `GdkWaylandMonitor` has no `get_connector()`** — match the
   GdkMonitor to a niri output by **logical geometry** from
   `niri msg -j outputs` (±2 px tolerance; eDP-1 is 1706×1066 in niri vs
   1707×1067 in Gdk).
7. `gtk-layer-shell` width: call `set_monitor()` + `set_size_request(mon_width,
   height)`; otherwise on some outputs the window falls back to natural size
   (~360 px wide, centered).
8. `fcitx5-hangul` **rootless install**:
   `dnf download fcitx5-hangul` → `rpm2cpio | cpio -idmv` →
   `usr/lib64/fcitx5/libhangul.so` + `usr/share/fcitx5/addon/hangul.conf` to
   `~/.local/share/fcitx5/addon/`, `usr/share/fcitx5/inputmethod/hangul.conf`
   to `~/.local/share/fcitx5/inputmethod/`, `usr/share/fcitx5/hangul/symbol.txt`
   to `~/.local/share/fcitx5/hangul/`.
   The `.conf` files *are* found in the user data dir, but **the `.so` is only
   loaded from `FCITX_ADDON_DIRS`** (or the compiled libdir):
   - `~/.config/systemd/user/app-org.fcitx.Fcitx5@autostart.service.d/override.conf`
     → `Environment=FCITX_ADDON_DIRS=/home/cc/.local/share/fcitx5/addon:/usr/lib64/fcitx5`
   - `~/.config/environment.d/60-fcitx5-addon.conf` → same var for next login
   - `~/.config/fcitx5/profile`: add `[Groups/0/Items/2] Name=hangul` (and
     `DefaultIM=hangul` if you want).  **Edit the profile while fcitx5 is
     stopped** — fcitx5 rewrites it on exit and would erase the edit.
9. fcitx5 is the systemd **user** unit `app-org.fcitx.Fcitx5@autostart.service`;
   IM env vars come from `/etc/profile.d/fcitx5.sh`
   (`GTK_IM_MODULE=fcitx QT_IM_MODULE=fcitx XMODIFIERS=@im=fcitx`).
10. `ydotool mousemove -a -x <0..65535> -y <0..65535>`: absolute coordinates
    over the whole layout bounding box (here x 2774..6614 → width 3840,
    y 0..2146 → DP-12 centre = 16384, 16487). `ydotoold` must be running.
11. Testing trick: an Alacritty running `cat > file` needs **Enter** before the
    line reaches the file (tty canonical mode) — an injected letter without a
    newline looks like "nothing happened".
12. `niri msg -j focused-window` can transiently return `null` while focus is
    settling after `niri msg action focus-window`; re-check after a short sleep.

## Environment (reference)

- Outputs (logical): eDP-1 1706×1066 @1.5 at (3841,1080); DP-11 1920×1080 at
  (4694,0); DP-12 1920×1080 at (2774,0).
- `niri 26.04`, Noctalia shell; `wl_seat` name `seat0`.
- Python: `/usr/bin/python3` (gi: Gtk 3.0, GtkLayerShell 0.1).
- fcitx5 5.1.25 + `fcitx5-hangul` 5.1.11 (user-level), `fcitx5-remote`,
  `fcitx5-remote -n` → `hangul` | `keyboard-us` | `pinyin`.

## Next steps

1. **Re-run the real mouse-click test** (click ㅎ ㅏ ㄴ on the OSK with kwrite
   focused → expect `한`) now that the injector is fixed.
2. Move to permanent location: `~/.local/share/hangeul-osk/`, wrapper
   `~/.local/bin/hangeul-osk` (`toggle|show|hide` via pidfile + signals).
3. niri config: `spawn-at-startup "hangeul-osk"` (start hidden or shown) + a
   keybind to toggle (pick a free chord).
4. Polish: follow focused-window changes while visible; optional auto-hide.
