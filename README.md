# hangeul-osk

A Hangul (Korean) **on-screen keyboard** for Wayland compositors, built for
niri + Noctalia on Bazzite (Fedora 45).

It is a GTK3 layer-shell overlay that also acts as an **overlay IME**: while
the keyboard is visible the fcitx5 input method is switched to `hangul`
(`fcitx5-hangul`), so the **physical keyboard types Korean too**; hiding the
keyboard restores whatever IM was active before.  Pressing on-screen keys feeds
the same Dubeolsik key sequence through fcitx5 that a physical keyboard would.

See [STATUS.md](STATUS.md) for the detailed implementation write-up: what
works, what was fixed, the protocol notes and what remains.

## Components

| file | what |
|---|---|
| `osk.py` | the keyboard: GTK3 + gtk-layer-shell bottom overlay, layouts, IME glue, key dispatch |
| `wlvk.py` | virtual-keyboard injector: ctypes → `libwayland-client`, `zwp_virtual_keyboard_manager_v1`, custom XKB keymap with Unicode keysyms |
| `hangul.py` | 2-set Hangul composition state machine — fallback when `fcitx5-hangul` is not available (the keyboard then composes syllables itself and injects precomposed characters) |
| `test_hangul.py` | unit tests for `hangul.py` (19 composition cases + backspace/flush semantics) |

## Requirements

- Wayland compositor exposing `zwlr_layer_shell_v1` and
  `zwp_virtual_keyboard_manager_v1` (niri 26.04 has both)
- GTK 3 + PyGObject from the **system** `/usr/bin/python3` (`gi` with `Gtk 3.0`
  and `GtkLayerShell 0.1`) — the Hermes venv python does not have `gi`
- `fcitx5` running with the `fcitx5-hangul` addon for IME mode (see STATUS.md
  for the rootless user-level install), `fcitx5-remote` on PATH
- `libwayland-client.so.0`, `libxkbcommon.so.0`

## Run

```sh
XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-1 \
  /usr/bin/python3 osk.py
```

Control signals (like wvkbd/sysboard):

| signal | action |
|---|---|
| `SIGUSR1` | hide |
| `SIGUSR2` | show |
| `SIGRTMIN` | toggle |

e.g. `kill -USR2 $(pgrep -f '^/usr/bin/python3 .*osk\.py')` to show.

## Layout

```
ㅂ ㅈ ㄷ ㄱ ㅅ ㅛ ㅕ ㅑ ㅐ ㅔ
ㅁ ㄴ ㅇ ㄹ ㅎ ㅗ ㅓ ㅏ ㅣ
⇧  ㅋ ㅌ ㅊ ㅍ ㅠ ㅜ ㅡ ⌫
한/영   ,   ␣   .   ▽(hide)   ⏎
```

`⇧` is one-shot (auto-releases after one key) and gives the tense consonants
(ㄲ ㄸ ㅃ ㅆ ㅉ) and ㅒ/ㅖ.  `한/영` toggles Korean ↔ English (also flips the
fcitx5 IM between `hangul` and `keyboard-us`).
