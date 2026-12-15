#!/bin/sh
# One-time setup for hangeul-osk's physical-key highlighting.
#
# Installs a udev rule that grants the active-seat user read access to
# keyboard event devices (TAG+="uaccess", i.e. a POSIX ACL managed by
# systemd-udevd).  No group membership change or re-login is needed, and the
# rule persists across reboots/upgrades (/etc is the writable overlay).
#
# Usage:  sudo ./setup-input-permissions.sh
set -eu

if [ "$(id -u)" -ne 0 ]; then
    echo "Run as root: sudo $0" >&2
    exit 1
fi

RULE=/etc/udev/rules.d/70-hangeul-osk-input.rules

cat > "$RULE" <<'EOF'
# hangeul-osk: read-only access to keyboard event devices for the active seat user
SUBSYSTEM=="input", KERNEL=="event*", ENV{ID_INPUT_KEYBOARD}=="1", TAG+="uaccess"
EOF

udevadm control --reload-rules
udevadm trigger --action=change --subsystem-match=input

echo "Installed $RULE and re-applied input device ACLs."
TARGET="${SUDO_USER:-$(id -un)}"
echo "Check with: getfacl /dev/input/event* | grep \"user:$TARGET\""
