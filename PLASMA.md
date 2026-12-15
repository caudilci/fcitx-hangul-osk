# KDE Plasma support — design & port plan

_Status: planned, not implemented. Written 2026-12-15 against KWin 6.8.4
(Fedora 45, Plasma 6.8.4 session available on this host)._

## Goal

Run the same hangeul-osk overlay + fcitx5-hangul workflow on KDE Plasma's
Wayland session as on niri:

- bottom-docked GTK3 layer-shell overlay on the focused window's output
- key clicks fed through fcitx5-hangul (overlay-IME: OSK shown switches IM to
  `hangul`, hidden restores the previous IM)
- one-shot shifted key caps (`ㅂ→ㅃ`, physical Shift updates them too)
- physical-key highlighting
- follow-active-window across outputs

Keep the niri path unchanged; Plasma is added as a second backend.

## Summary

- **fcitx5 + Hangul on Plasma is easy.** KWin can launch fcitx5 as its Wayland
  input method (System Settings → Keyboard → Virtual Keyboard → Fcitx 5), and
  `fcitx5-hangul` is a normal Fedora package. No code change is needed in the
  IME glue; only environment/documentation details differ.
- **The OSK is mostly portable.** The GTK3 + gtk-layer-shell window,
  `layout.py` / `hangul.py` data, `config.py`, and `physkeys.py` carry over.
- **Two niri-specific pieces must be replaced:**
  1. **Key injection** — `wlvk.py` uses `zwp_virtual_keyboard_manager_v1`,
     which KWin does **not** expose. KWin's `org_kde_kwin_fake_input` v6 is
     the replacement and supports Unicode keysyms (`keyboard_keysym`).
  2. **Focus/output discovery** — every `niri msg ...` call (initial output,
     output geometry, focus event stream) must be replaced with KWin DBus +
     `kscreen-doctor`.
- No fundamental blocker found. Estimated work: **roughly half a day to a
  focused day**, including live verification.

## Verified protocol findings

Probe run on this host: nested `kwin_wayland --virtual` inside
`dbus-run-session` (isolated `XDG_RUNTIME_DIR`), then `wayland-info` against
its socket. Reproduce with the appendix commands.

| protocol | KWin 6.8.4 | consequence |
|---|---|---|
| `zwlr_layer_shell_v1` | **v5 ✅** | `gtk-layer-shell` overlay should work; KWin implements anchors, exclusive zone and `set_keyboard_interactivity` |
| `org_kde_kwin_fake_input` | **v6 ✅** | replacement injection path; v6 has `keyboard_keysym(keysym, state)` |
| `zwp_text_input_manager_v3` | **✅** | fcitx5 works via KWin's input-method hosting |
| `zwp_virtual_keyboard_manager_v1` | **❌** | current `wlvk.py` cannot work — `osk.py` raises at startup |
| `zwp_input_method_manager_v2` / `v1` | ❌ | KWin uses its own input-method launch (`Virtual Keyboard → Fcitx 5`) |

Additional KWin facts verified by DBus introspection / KWin source:

- `org.kde.KWin` object `/KWin` has **`activeOutputName()`** → name of the
  active output. In KWin's source, activating a window calls
  `setActiveOutput(window->output())`, so this tracks the **active window's
  output**, not the pointer.
- `/KWin.queryWindowInfo()` is **not** the active window: it starts the
  interactive window-picker ("click a window"). Do not use it for focus
  tracking.
- `org.kde.kwin.Scripting` is available on `/Scripting` (`loadScript`,
  `loadDeclarativeScript`, …) if an event-driven KWin script is ever needed.
- `org_kde_kwin_fake_input` v6 includes `keyboard_keysym`; KWin's own
  `autotests/integration/fakeinput_test.cpp` proves it delivers arbitrary
  Unicode keysyms (`0x01000000 | codepoint`, e.g. `안😊`) to a client.

## Architecture

```
                         osk.py (GTK3 UI, layout, config)
                        /        |             \        \
                 layout.py   hangul.py     physkeys.py   wlvk/kwinvk injector
                                        (evdev, unchanged)     |
                                               backend selection (auto / env)
                                              /                       \
                                     niri (unchanged)            KWin backend (new)
                                    wlvk.py injector            kwinvk.py injector
                                    niri msg IPC                org.kde.KWin DBus
                                                                + kscreen-doctor
```

### Backend selection

- **niri**: `NIRI_SOCKET` set (or `niri msg -j focused-output` succeeds) → use
  the existing `wlvk.VirtualKeyboardInjector` and niri focus code.
- **KWin**: `XDG_CURRENT_DESKTOP` contains `KDE` and/or the session bus has
  `org.kde.KWin` → use the KWin injector and KDE focus provider.
- `HANGEUL_OSK_BACKEND=niri|kwin` env override for tests (nested KWin has no
  useful `XDG_CURRENT_DESKTOP`).
- Injector API stays identical: `inject_char(ch, count=1)`,
  `inject_key(name)`, `inject_text(text)`, `close()`. `osk.py` creates it
  through a small factory instead of importing `VirtualKeyboardInjector`
  directly.

### KWin fake-input injector (`kwinvk.py`)

New module; ctypes Wayland client in the same style as `wlvk.py`, but no
keymap upload is needed (no `wl_display` shm keymap, no `xkbcommon`
validation).

1. Connect `wl_display` → registry → bind `org_kde_kwin_fake_input` **v6**
   (cap the bind version to the advertised one).
2. Call `authenticate("hangeul-osk", "Hangul on-screen keyboard")` once.
   This is the privileged fake-input interface used by KDE Connect; validate
   on first run whether KWin prompts/allows (see Risks).
3. Inject a character as an **XKB keysym**:
   - ASCII/Latin-1 (`ord(ch) < 0x100`): keysym = `ord(ch)` — e.g. `q` is the
     keysym KWin maps back to the physical `KEY_Q` keycode, which is what the
     fcitx5-hangul path needs.
   - Everything else (precomposed Hangul syllables, emoji, non-Latin):
     keysym = `0x01000000 | ord(ch)`.
   - Named keys (`inject_key`): `BackSpace 0xff08`, `Return 0xff0d`,
     `space 0x20`, `Tab 0xff09`, `Escape 0xff1b`.
4. Send `keyboard_keysym(keysym, 1)` then `keyboard_keysym(keysym, 0)` per
   character, with `wl_display_flush`/roundtrip and the same small inter-key
   sleeps as `wlvk.py` (currently 12 ms) so sequences like `gks` (`한`) arrive
   in order.
5. Version fallback: on compositors with fake-input v5 or older, use
   `keyboard_key(evdev_code, state)` for ASCII only (US keycode table); this
   keeps the fcitx5-hangul path working but loses Unicode fallback. Full
   target is KWin with v6 (host: 6.8.4).

Why the IME path should still work: KWin's
`KeyboardInputRedirection::processKeySym()` converts the keysym to a keycode
(temporarily adjusting modifiers, or using a scratch keycode for Unicode) and
calls `processKeyInternal()`, which runs every input filter — including the
`InputMethodEventFilter` that passes keys to fcitx5's keyboard grab. This is
expected from source review and must be confirmed live.

No self-echo: fake-input events are not `/dev/input` events, so `physkeys.py`
never sees OSK-injected keys (same property as the niri virtual keyboard).

### Focus tracking on KWin

Replace the three niri-specific spots in `osk.py`:

| niri code | KWin equivalent |
|---|---|
| `niri msg -j focused-window` → `workspaces` → output | `org.kde.KWin.activeOutputName()` via `Gio.DBusProxy` (system python already has Gio) |
| `niri msg -j outputs` logical geometry | `kscreen-doctor -j` → `outputs[].name / geometry / scale / enabled`; match GdkMonitor by logical geometry with ±2 px tolerance (same approach as the niri matcher) |
| `niri msg -j event-stream` thread | no focus signal on KWin's `/KWin` DBus object → poll `activeOutputName()` every 250–300 ms **only while visible** via `GLib.timeout_add`; compare to `_cur_monitor_name`; on change call `_relocate(name)` |

- Initial placement on show and `follow_active_window: false` behave as today.
- Polling is ~4 cheap DBus calls/second while the keyboard is visible; stop the
  timer while hidden.
- Contingency if polling is too laggy or unreliable: a small KWin QML script
  loaded via `org.kde.kwin.Scripting` listens to `workspace.windowActivated`
  and calls a DBus method exported by the OSK. Only do this if needed — the
  polling path is much smaller.
- `queryWindowInfo()` is not used (interactive picker, see findings).

### Layer-shell overlay under KWin

`gtk-layer-shell` should work unchanged: OVERLAY layer, BOTTOM/LEFT/RIGHT
anchors, exclusive zone 236, `keyboard_mode NONE`, monitor chosen before
realize (`set_monitor` + new window on relocation).

Things to validate on a real Plasma session:

- exclusive zone vs the Plasma bottom panel: does KWin shrink the work area as
  intended and does the OSK sit over/above the panel correctly; if they clash,
  fall back to exclusive zone 0 (or account for the panel) and test stacking.
- clicks reach the OSK without stealing keyboard focus from the app being
  typed into.
- multi-monitor placement: `GdkMonitor` matching and pre-realize
  `set_monitor` (already handled by `_create_window` / `_relocate`).
- bottom anchoring + full-width stretch behaves like niri.

### IME glue (fcitx5)

No logic change:

- `fcitx5-remote -s hangul` / `-s keyboard-us` / `-s <saved>` on show/hide;
  `fcitx5-remote -m hangul` for `use_ime` detection.
- **KWin must launch fcitx5**: System Settings → Keyboard → Virtual Keyboard →
  **Fcitx 5**. Do not autostart fcitx5 separately, or fcitx warns that it
  should be launched by KWin and Wayland input loses the text-input path.
- Cleanup: `_fcitx()` env defaults currently hardcode `/run/user/1000`; switch
  to `os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"` and
  `DBUS_SESSION_BUS_ADDRESS` fallback. Works today when env is set (launcher
  exports XDG_RUNTIME_DIR, systemd graph exports the bus).
- fcitx5-hangul packaging:
  - Regular Fedora KDE: `sudo dnf install fcitx5 fcitx5-hangul fcitx5-gtk
    fcitx5-qt fcitx5-configtool kcm-fcitx5`.
  - Bazzite/Atomic rootless setup: the fcitx5 process launched by KWin must
    see the rootless addon, so `FCITX_ADDON_DIRS` must be in
    `~/.config/environment.d/` (and a fresh login), not only in the systemd
    drop-in for the old user autostart unit — or layer the `fcitx5-hangul` rpm
    with `rpm-ostree` instead.

### Physical-key highlighting

Unchanged. `PhysicalKeyboardListener` reads `/dev/input/event*`; the udev
uaccess rule from `setup-input-permissions.sh` works on Fedora KDE too.
Fake-input events never appear in `/dev/input`, so no self-echo.

### Launcher / desktop integration

- `~/.local/bin/hangeul-osk`: the runtime autodetection (`WAYLAND_DISPLAY`,
  `NIRI_SOCKET`) already tolerates a missing niri socket, but:
  - `status` currently probes visibility via `niri msg -j layers` → replace
    with a state file written by `osk.py` on show/hide
    (`$XDG_RUNTIME_DIR/hangeul-osk.visible`) so status works on both sessions.
  - keep pidfile/log/signal handling as-is.
- Autostart: `~/.config/autostart/hangeul-osk.desktop` (Plasma autostart) with
  `Exec=/home/cc/.local/bin/hangeul-osk start-hidden`.
- Toggle keybind: System Settings → Keyboard → Shortcuts → Add Command
  (`hangeul-osk toggle`, e.g. `Mod+Shift+Space`).
- Signals `SIGUSR1` hide / `SIGUSR2` show / `SIGRTMIN` toggle unchanged.

## Files

| file | change |
|---|---|
| `kwinvk.py` (new) | `org_kde_kwin_fake_input` ctypes Wayland injector; keysym encoding; `inject_char` / `inject_key` / `inject_text` / `close` |
| `test_kwinvk.py` (new) | unit tests for keysym encoding (+ optional fake-protocol test) |
| `osk.py` | backend detection + injector factory; KDE focus provider (DBus `activeOutputName`, `kscreen-doctor -j`, visibility poll); state file for `status`; no hard niri dependency |
| `wlvk.py` | unchanged |
| `physkeys.py`, `layout.py`, `hangul.py`, `config.py` | unchanged |
| `~/.local/bin/hangeul-osk` (launcher) | status via state file; tolerate non-niri sessions |
| `README.md`, `STATUS.md` | Plasma setup/run notes; flip status once verified |
| `PLASMA.md` (new) | this document |

## Implementation milestones & estimates

1. **`kwinvk.py` + unit tests** — registry bind, `authenticate`, keysym
   injection; verify with a nested-KWin harness (a GTK Entry client receives
   `q` and `한`). **2–4 h** (main work).
2. **Backend selection + injector factory**; run the OSK under Plasma with
   `follow_active_window: false`; smoke-test fcitx5-hangul through it.
   **1–2 h**.
3. **KDE focus provider + polling** (`activeOutputName`, `kscreen-doctor -j`
   geometry, relocate). **1–2 h**.
4. **Launcher state file, autostart, shortcut, docs.** **~1 h**.
5. **Real-session verification** (multi-monitor follow, panel/stacking, IME,
   fallback, signals). **1–2 h**.

Total ≈ **½–1 focused day**; a minimal working version (1+2) ≈ half a day.

## Test plan

### Unit (no compositor)

- `char → keysym`: ASCII letters/punctuation, precomposed Hangul (`한` →
  `0x01000000 | 0xD55C`), emoji/non-BMP (`😊` → `0x01000000 | 0x1F60A`),
  named keys.
- Backend selection from env (`NIRI_SOCKET`, `XDG_CURRENT_DESKTOP`,
  `HANGEUL_OSK_BACKEND`).
- `kscreen-doctor -j` fixture → name/geometry matcher; initial-output parse.

### Nested KWin harness (no Plasma login needed)

- Run `kwin_wayland --virtual --socket kwintest --width 1280 --height 800
  --no-lockscreen --no-global-shortcuts` inside `dbus-run-session` with an
  isolated `XDG_RUNTIME_DIR`.
- Start a tiny GTK3 `Gtk.Entry` window as a client on that socket, focus it,
  use `kwinvk` to inject `q`, `한`, and Enter; assert the entry text.
- Start `osk.py` with `HANGEUL_OSK_BACKEND=kwin` against the nested socket
  (hidden + show via signal); check it creates the layer-shell window without
  errors and logs the mapped output.
- Optional: capture the virtual output via KWin's ScreenShot2 to eyeball the
  overlay.

### Real Plasma session checklist

- [ ] Virtual Keyboard = Fcitx 5; `fcitx5-remote -m hangul` returns a pid;
      Ctrl+Space switches IM.
- [ ] `hangeul-osk` toggle shortcut shows/hides; `status` reports correctly;
      `SIGUSR1/2/RTMIN` work.
- [ ] Show → `fcitx5-remote -n` is `hangul`; hide → previous IM restored;
      Korean mode → `한/영` button → `keyboard-us`.
- [ ] Clicking ㅎ ㅏ ㄴ in a **Qt** app and a **GTK** app types `한`.
- [ ] English mode types ASCII; ⇧ + ㅂ types ㅃ (IME) and fallback mode with
      fcitx5 stopped types precomposed syllables via keysym.
- [ ] Shifted key caps: physical Shift updates legends, on-screen ⇧ updates
      legends, release restores.
- [ ] Physical-key highlight: fake uinput key lights the right key; clicking
      the OSK does not echo-highlight.
- [ ] Follow focus across eDP-1 / DP-11 / DP-12 in both directions; OSK does
      not lag noticeably (~250 ms poll); `follow_active_window: false` stays
      put.
- [ ] Bottom panel coexistence: OSK doesn't hide/break the Plasma panel; no
      focus theft from the app being typed into.
- [ ] Logs clean (no repeated niri warnings), process survives focus churn and
      monitor hotplug.

## Risks & open questions

| risk | impact | mitigation |
|---|---|---|
| `authenticate` prompts or declines for our client | injection blocked until resolved | validate first; one-time allow; fallback to uinput injector |
| fake-input keys bypass fcitx5's input method filter | IME mode types Latin, not Hangul | validate live with GTK+Qt text fields; fallback: uinput keyboard device (normal input pipeline, needs `/dev/uinput` uaccess; ASCII via US keycodes, Unicode fallback limited) |
| KWin older than the `keyboard_keysym` addition | no Unicode injection | target KWin 6.8.x (verified 6.8.4); `keyboard_key` ASCII path + fcitx5-hangul on older versions |
| layer-shell exclusive zone / panel coexistence | panel covered or windows oddly resized | test; fall back to exclusive zone 0 or panel-aware geometry; possibly a config toggle |
| `activeOutputName` polling latency / semantics on empty workspace | follow lag or wrong output | poll only while visible; fallback KWin QML script via `/Scripting` |
| rootless fcitx5 addon not visible to KWin-launched fcitx5 | `hangul` IM unavailable | `FCITX_ADDON_DIRS` in `environment.d` + relogin, or layer the rpm |
| niri regression | existing setup breaks | backend auto-detection + unchanged `wlvk.py`; run existing unit tests and a niri smoke test before/after |
| XWayland/Electron apps not using text-input-v3 | IME dead in those apps | standard `GTK_IM_MODULE=fcitx` / `QT_IM_MODULE=fcitx` env; document, same as elsewhere |

Decisions to confirm before implementation:

1. Minimum target: KWin 6.8.x only (full Unicode via keysym) or best-effort
   older KWin with ASCII-only + fcitx5-hangul?
2. Focus follow: DBus polling (simple, recommended) vs KWin script
   (event-driven, more moving parts)?
3. If layer-shell exclusive zone fights the Plasma panel, prefer exclusive
   zone 0 or a config option?
4. Verify live by logging into the Plasma session on this host, or nested KWin
   smoke tests only (niri remains the default session)?

## Appendix: reproducing the protocol probe

```sh
# isolated runtime dir + session bus, nested virtual KWin
dbus-run-session -- sh -c '
  export XDG_RUNTIME_DIR=$(mktemp -d); chmod 700 $XDG_RUNTIME_DIR
  kwin_wayland --virtual --socket kwintest --width 1280 --height 800 \
      --no-lockscreen --no-global-shortcuts &
  sleep 2
  WAYLAND_DISPLAY=kwintest wayland-info | grep -E \
      "interface: .*(zwlr_layer_shell_v1|org_kde_kwin_fake_input|zwp_virtual_keyboard_manager_v1|zwp_text_input_manager_v3)"
'
```

Observed on KWin 6.8.4: `zwlr_layer_shell_v1` v5, `org_kde_kwin_fake_input`
v6, `zwp_text_input_manager_v3` present; `zwp_virtual_keyboard_manager_v1`
absent.

KWin DBus probe (inside the same nested session):

```sh
gdbus introspect --session --dest org.kde.KWin --object-path /KWin
gdbus introspect --session --dest org.kde.KWin --object-path /Scripting
```
