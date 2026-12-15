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
| **Follow active window across monitors** (`follow_active_window`) | ✅ works, verified live: focusing windows on eDP-1 / DP-11 / DP-12 moved the overlay to that output |
| **Highlight physical-key presses** (`highlight_physical_keys`) | ✅ **verified live** after installing the udev rule from `setup-input-permissions.sh`: fake physical key `Q` (uinput device) lit the ㅂ button in `#fab387`, release cleared it; unit/UI/fake-evdev tests pass |
| JSON config (`~/.config/hangeul-osk/config.json`, `config.example.json`) | ✅ works (defaults when absent; feature toggles + highlight colour) |
| Swap-language key text (`한/영`) | ✅ fixed: Pango language pinned to `ko` on every label + launcher `LANG` fallback; composed syllable blocks instead of decomposed jamo under unset/C locale |
| Launcher / keybind / autostart | ✅ `~/.local/bin/hangeul-osk` (`toggle|show|hide|start-hidden|status`), niri `Mod+Shift+Space` (repeat=false), `spawn-at-startup … "start-hidden"`; runs from the repo path (no `~/.local/share` copy) |
| **Shifted key caps while Shift is held** (`layout.shifted_label`) | ✅ on-screen `⇧` latch and physical Shift both re-label the keys (`ㅂ`→`ㅃ` … `ㅐ`→`ㅒ`, `ㅔ`→`ㅖ`, `,`/`.`→`<`/`>`, English uppercase); verified live via uinput Shift hold + screenshot diff, and in-process |

## Added features (2026-12-15)

**1. Physical-key highlighting (`physkeys.py` + `layout.py`)**

- `PhysicalKeyboardListener` reads every accessible keyboard `/dev/input/event*`
  device (python-evdev, select loop, hotplug rescan every 2 s, no grab, ignores
  auto-repeat, synthesizes releases when a device disappears).
- Press/release events go through `GLib.idle_add` to the GTK main loop; the OSK
  keeps a set of held physical keys and toggles the GTK class `key-pressed` on
  matching buttons (CSS colour from config `highlight_color`).
- Mapping is view-aware and pure-tested in `test_physkeys.py`:
  - Korean view: unshifted Dubeolsik letter positions → base jamo buttons
    (`q`→ㅂ … `o`→ㅐ, `p`→ㅔ); physical Shift highlights `⇧` and keeps the key
    position (Shift+Q types ㅃ → lights the ㅂ button).  `,` `.` and
    `KEY_HANGEUL` → 한/영 also highlight.
  - English view: letters map to the same letter buttons; shift only lights `⇧`.
  - Action keys Backspace / Space / Enter / 한/영 highlight their buttons.
- If `/dev/input` is not readable, the listener logs one warning and stays idle
  (keyboard still works normally).  `setup-input-permissions.sh` (run once with
  sudo) installs `/etc/udev/rules.d/70-hangeul-osk-input.rules` with
  `TAG+="uaccess"` on `ID_INPUT_KEYBOARD` event devices — no relogin needed,
  persists in `/etc` overlay.  **Installed and live-verified on this host
  (2026-12-15).**

**2. Follow active window across outputs (`osk.py`)**

- A daemon thread runs `niri msg -j event-stream`; on `WindowFocusChanged`,
  `WorkspaceActivated`, `WorkspaceActiveWindowChanged`, `WindowsChanged`,
  `WorkspacesChanged` it schedules a debounced (150 ms) check on the GTK loop.
- Check resolves focused window → `workspace_id` → output via
  `focused-window` + `workspaces` (no pointer fallback while following), and if
  the OSK is visible and the output differs it recreates the layer-shell window
  on the new output (`set_monitor` must happen pre-realize); new window is shown
  before the old one is destroyed to avoid a gap.
- Hidden OSK still relocates on the next show (`_do_show`).
- Config `follow_active_window: false` disables the watcher (initial placement
  on show is unchanged).

**3. Swap-language key text fix (`osk.py` + launcher)**

- Under an unset/C locale, Pango's default language becomes `c`; shaping the
  precomposed label `한/영` then falls back into separate jamo glyphs
  (`ㅎㅏㄴ/ㅇㅕㅇ`, ~83 px wide, stretching the bottom-left key to ~146 logical
  px) instead of the composed syllable blocks (~29 px).
- Fix: `_style_label()` sets a Pango `language=ko` attribute on every button
  label and on the preview label (`Pango.Language.from_string("ko")`), so
  `한/영` always renders as composed syllables regardless of process locale.
  The launcher also exports `LANG=en_US.UTF-8` when `LANG` is unset/C/POSIX.
- Verified: label layout width drops from 83 px (decomposed, no LANG) to 29 px
  (composed); screenshot shows `한/영` as two syllable blocks and the bottom
  row keys are evenly sized.

**4. Shifted key caps (`layout.py` + `osk.py`)**

- `layout.shifted_label(label, mode)` is the single pure source for
  what a key shows while Shift is held: real Dubeolsik shift (`ㄱ→ㄲ`, `ㄷ→ㄸ`,
  `ㅂ→ㅃ`, `ㅅ→ㅆ`, `ㅈ→ㅉ`, `ㅐ→ㅒ`, `ㅔ→ㅖ`; all other jamo unchanged),
  English uppercase, `,`/`.`→`<`/`>` in ko/en.  The old `SHIFT_JUNG` map was
  wrong for Dubeolsik (it shifted ㅏ→ㅐ, ㅗ→ㅘ, …); it was replaced.
- `HangeulOSK._shift_effective()` = on-screen `⇧` latched **or** physical
  `Shift` in `_phys_held`.  `_on_phys_event` refreshes key-cap text in place
  on Shift press/release (no widget rebuild, highlights survive);
  `_update_shift_visual` refreshes in place on the on-screen toggle too.
  `_effective_char` follows the same state so a mouse click while physical
  Shift is held types the legend shown.
- Verified: unit tests (`test_shift_display.py`), in-process hidden-OSK
  assertions for ⇧ latch / physical hold / English, and live: uinput keyboard
  holding LeftShift (fake `hangeul-osk-shifttest-*` device) made an eDP-1
  screenshot show `ㅃ ㅉ ㄸ ㄲ ㅆ ㅛ ㅕ ㅑ ㅒ ㅖ`, `⇧` highlighted orange and
  bottom `,`/`.` as `<`/`>`; releasing Shift produced a pixel-identical
  screenshot to the pre-test one (diff 0).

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
13. **Following focus:** `niri msg -j event-stream` emits JSON lines; focus
    changes appear as `{"WindowFocusChanged":{"id":N}}` preceded by
    `{"WorkspaceActivated":{"id":W,"focused":true}}`.  `WorkspacesChanged` maps
    workspace id → output; event names for windows/workspaces are enough to
    debounce and re-resolve.  `gtk_layer_set_monitor()` only works before the
    layer surface is realized, so moving monitors means creating a new
    `Gtk.Window` (show it, then destroy the old one).
14. **Physical keys:** `/dev/input/event*` is `root:input 0660` and the user is
    not in `input`; logind `TakeDevice` is `NotInControl` for non-controller
    processes.  A udev rule with `TAG+="uaccess"` on keyboard event devices is
    applied by systemd's `73-seat-late.rules` (`RUN{builtin}+="uaccess"`) and
    grants the active-seat user an ACL without relogin.  The OSK's own
    `zwp_virtual_keyboard` injections never appear in `/dev/input`, so its own
    typing does not echo as physical highlights (a uinput device would).
    Live-test trick without touching the real keyboard:
    `UInput.from_device("/dev/input/event3", name=...)` copies the hardware
    keyboard's capabilities, so udev classifies it `ID_INPUT_KEYBOARD=1` and
    the same uaccess rule gives it an ACL; hold a key with `ui.write(...)`
    and screenshot the focused output via
    `niri msg action screenshot-screen --write-to-disk true --path /tmp/x.png`
    (2560×1600 physical for the 1.5× eDP-1; OSK is the bottom 354 px).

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
2. Launcher `~/.local/bin/hangeul-osk` ✅ (`toggle|show|hide|start-hidden|status`,
   pidfile in `$XDG_RUNTIME_DIR`, repo path overridable via `HANGEUL_OSK_DIR`).
3. niri config ✅ `spawn-at-startup "/home/cc/.local/bin/hangeul-osk" "start-hidden"`
   + keybind `Mod+Shift+Space repeat=false hotkey-overlay-title="Toggle Hangeul OSK"`
   → `hangeul-osk toggle`; verified live (synthetic Super+Shift+Space toggled
   show/hide and IM `hangul` ↔ `keyboard-us`).  Optionally copy the repo to
   `~/.local/share/hangeul-osk` later; currently the launcher runs it in place.
4. ~~Polish: follow focused-window changes while visible~~ ✅ done;
   physical-key highlighting is also live-verified (`setup-input-permissions.sh`
   applied on this host).
5. Optional: auto-hide.
