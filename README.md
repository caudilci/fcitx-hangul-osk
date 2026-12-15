# hangeul-osk

A Hangul (Korean) **on-screen keyboard** for Wayland compositors, built for
niri + Noctalia on Bazzite (Fedora 45).

It is a GTK3 layer-shell overlay that also acts as an **overlay IME**: while
the keyboard is visible the fcitx5 input method is switched to `hangul`
(`fcitx5-hangul`), so the **physical keyboard types Korean too**; hiding the
keyboard restores whatever IM was active before.  Pressing on-screen keys feeds
the same Dubeolsik key sequence through fcitx5 that a physical keyboard would.

Two convenience features (both configurable):

- **Physical-key highlight** — while the OSK is visible, pressing a key on the
  physical keyboard highlights the matching OSK key (mode-aware: Korean /
  English, with physical Shift handling).
- **Follow active window** — on multi-monitor setups the OSK moves to the
  monitor hosting the focused window whenever focus changes while it is open.

Also: the language-toggle key renders as proper composed **한/영** syllable
blocks even when launched from a locale-less environment (Pango language is
pinned to `ko` per label, and the launcher defaults `LANG` to `en_US.UTF-8`
when unset/C).

See [STATUS.md](STATUS.md) for the detailed implementation write-up: what
works, what was fixed, the protocol notes and what remains.  For the planned
KDE Plasma backend, see [PLASMA.md](PLASMA.md).

## Components

| file | what |
|---|---|
| `osk.py` | the keyboard: GTK3 + gtk-layer-shell bottom overlay, widgets, IME glue, key dispatch, focus watcher |
| `layout.py` | keyboard layouts + Dubeolsik mapping (pure data) |
| `physkeys.py` | physical-keyboard evdev reader + physical-key → OSK-label mapping for highlighting |
| `wlvk.py` | virtual-keyboard injector: ctypes → `libwayland-client`, `zwp_virtual_keyboard_manager_v1`, custom XKB keymap with Unicode keysyms |
| `hangul.py` | 2-set Hangul composition state machine — fallback when `fcitx5-hangul` is not available (the keyboard then composes syllables itself and injects precomposed characters) |
| `config.py` | JSON config loader/defaults |
| `config.example.json` | sample configuration |
| `setup-input-permissions.sh` | one-time root setup granting `/dev/input` read access for physical-key highlighting |
| `test_*.py` | unit tests: Hangul composition, physical-key mapping, evdev listener (fake device), config loader, shifted key-cap legends |

## Requirements

- Wayland compositor exposing `zwlr_layer_shell_v1` and
  `zwp_virtual_keyboard_manager_v1` (niri 26.04 has both)
- GTK 3 + PyGObject from the **system** `/usr/bin/python3` (`gi` with `Gtk 3.0`
  and `GtkLayerShell 0.1`) — the Hermes venv python does not have `gi`
- `fcitx5` running with the `fcitx5-hangul` addon for IME mode (see STATUS.md
  for the rootless user-level install), `fcitx5-remote` on PATH
- `python-evdev` (system python) for physical-key highlighting
- `libwayland-client.so.0`, `libxkbcommon.so.0`

## Run

```sh
XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-1 \
  /usr/bin/python3 osk.py [--config PATH] [--hidden]
```

Installed launcher and niri keybind:

- `~/.local/bin/hangeul-osk toggle|show|hide|start-hidden|status`
  (pidfile in `$XDG_RUNTIME_DIR`, autodetects `WAYLAND_DISPLAY` / `NIRI_SOCKET`
  / session bus; repo path overridable with `HANGEUL_OSK_DIR`; sets
  `LANG=en_US.UTF-8` if unset/C).
- **`Mod+Shift+Space`** toggles the OSK (`repeat=false`).
- niri autostart runs `hangeul-osk start-hidden` so the first toggle is instant;
  the launcher also starts it on demand if it isn't running.

Control signals (like wvkbd/sysboard):

| signal | action |
|---|---|
| `SIGUSR1` | hide |
| `SIGUSR2` | show |
| `SIGRTMIN` | toggle |

e.g. `kill -USR2 $(pgrep -f '^/usr/bin/python3 .*osk\\.py')` to show.

## Configuration

Optional JSON at `~/.config/hangeul-osk/config.json` (or
`$XDG_CONFIG_HOME/hangeul-osk/config.json`, `$HANGEUL_OSK_CONFIG`, or
`--config PATH`).  Missing file or bad entries fall back to defaults.

```json
{
  "follow_active_window": true,
  "highlight_physical_keys": true,
  "highlight_color": "#fab387"
}
```

| key | default | meaning |
|---|---|---|
| `follow_active_window` | `true` | while visible, move the OSK to the focused window's monitor when focus moves across outputs (the OSK is always placed on the focused window's output when initially shown) |
| `highlight_physical_keys` | `true` | highlight the matching OSK key while a physical keyboard key is held |
| `highlight_color` | `#fab387` | CSS hex colour for the pressed-key highlight |

See `config.example.json`.

### Physical-key highlighting permission (one time)

Reading `/dev/input/event*` requires input access.  The OSK degrades gracefully
without it (logs one warning and highlighting stays off).  To enable it, run the
included script once with sudo; it installs a udev `uaccess` rule for keyboard
event devices (ACL for the active-seat user, no re-login needed):

```sh
sudo /home/cc/repos/personal/hangeul-osk/setup-input-permissions.sh
```

Check with `getfacl /dev/input/event* | grep "user:$(id -un)"`.

## Layout

```
ㅂ ㅈ ㄷ ㄱ ㅅ ㅛ ㅕ ㅑ ㅐ ㅔ
ㅁ ㄴ ㅇ ㄹ ㅎ ㅗ ㅓ ㅏ ㅣ
⇧  ㅋ ㅌ ㅊ ㅍ ㅠ ㅜ ㅡ ⌫
한/영   ,   ␣   .   ▽(hide)   ⏎
```

`⇧` is one-shot (auto-releases after one key) and gives the tense consonants
(ㄲ ㄸ ㅃ ㅆ ㅉ) and ㅒ/ㅖ.  While Shift is held — the on-screen `⇧` latched or
a **physical** Shift key pressed — the key caps switch to their shifted
legends (`ㅂ`→`ㅃ`, `ㅈ`→`ㅉ`, `ㄷ`→`ㄸ`, `ㄱ`→`ㄲ`, `ㅅ`→`ㅆ`, `ㅐ`→`ㅒ`,
`ㅔ`→`ㅖ`, `,`/`.`→`<`/`>`, English letters uppercase) and switch back on
release/auto-release.  `한/영` toggles Korean ↔ English (also flips the
fcitx5 IM between `hangul` and `keyboard-us`).
