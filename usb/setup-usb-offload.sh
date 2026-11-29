#!/bin/bash
# Offload COCO Home Automation Dashboard photos, state, AdGuard data & logs to a USB drive.
#
# Safety features:
# - Never formats a drive unless you explicitly pass --format
# - Mounts by UUID with `nofail,noatime,x-systemd.device-timeout=5` so the Pi still boots if unplugged
# - Copies existing photos/state/AdGuard data with rsync before symlinking (zero data loss)
set -euo pipefail

if [ "$(uname -s)" != "Linux" ]; then
    echo "This script is for Raspberry Pi OS (Linux)." >&2
    exit 1
fi

if [ "$(id -u)" -eq 0 ]; then
    RUN_USER="${SUDO_USER:-pi}"
else
    RUN_USER="$USER"
fi
RUN_HOME="$(getent passwd "$RUN_USER" | cut -d: -f6)"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$SCRIPT_DIR")"

DEVICE=""
MOUNT_POINT="/mnt/coco-usb"
DO_FORMAT=false

usage() {
    cat <<EOF
Usage: $0 --device /dev/sda1 [options]

Offloads COCO photos, state/history, AdGuard Home data & journal logs to a USB drive.

Options:
  --device DEV     Target USB partition (e.g. /dev/sda1). Run 'lsblk -f' to find it.
  --mount DIR      Mount point (default: /mnt/coco-usb)
  --format         Format the target partition as ext4 (ERASES all data on that partition!)
  -h, --help       Show this help
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --device) DEVICE="${2:-}"; shift 2 ;;
        --mount)  MOUNT_POINT="${2:-/mnt/coco-usb}"; shift 2 ;;
        --format) DO_FORMAT=true; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Unknown option: $1" >&2; usage; exit 1 ;;
    esac
done

if [ -z "$DEVICE" ]; then
    echo "Detected block devices (look for your 32 GB USB drive, usually /dev/sda1):"
    echo ""
    lsblk -o NAME,SIZE,FSTYPE,LABEL,MOUNTPOINTS
    echo ""
    echo "Re-run with: $0 --device /dev/sda1 [--format]"
    exit 1
fi

if [ ! -b "$DEVICE" ]; then
    echo "Block device not found: $DEVICE" >&2
    exit 1
fi

# Safety guard: never touch root SD card
if [[ "$DEVICE" == /dev/mmcblk0* ]]; then
    echo "Refusing to touch internal SD card ($DEVICE)." >&2
    exit 1
fi

if $DO_FORMAT; then
    echo "=== 1. Formatting $DEVICE as ext4 (label: COCO_USB) ==="
    sudo umount "$DEVICE" 2>/dev/null || true
    sudo mkfs.ext4 -F -L COCO_USB "$DEVICE"
fi

UUID="$(sudo blkid -s UUID -o value "$DEVICE" || true)"
FSTYPE="$(sudo blkid -s TYPE -o value "$DEVICE" || true)"
if [ -z "$UUID" ] || [ -z "$FSTYPE" ]; then
    echo "Could not detect filesystem UUID on $DEVICE. Re-run with --format to create ext4." >&2
    exit 1
fi

echo "=== 2. Mounting $DEVICE (UUID=$UUID, $FSTYPE) at $MOUNT_POINT ==="
sudo mkdir -p "$MOUNT_POINT"
if ! grep -q "UUID=${UUID}" /etc/fstab; then
    echo "UUID=${UUID}  ${MOUNT_POINT}  ${FSTYPE}  defaults,noatime,nofail,x-systemd.device-timeout=5  0  2" \
        | sudo tee -a /etc/fstab >/dev/null
fi
sudo mount -a
if ! mountpoint -q "$MOUNT_POINT"; then
    sudo mount "$DEVICE" "$MOUNT_POINT"
fi

echo "=== 3. Creating COCO directories on $MOUNT_POINT ==="
sudo mkdir -p \
    "$MOUNT_POINT/photos" \
    "$MOUNT_POINT/state/photoframe" \
    "$MOUNT_POINT/state/webui" \
    "$MOUNT_POINT/adguard-data" \
    "$MOUNT_POINT/logs/journal" \
    "$MOUNT_POINT/backups"
sudo chown -R "$RUN_USER:$RUN_USER" "$MOUNT_POINT/photos" "$MOUNT_POINT/state" "$MOUNT_POINT/backups"

echo "=== 4. Stopping services briefly for safe data migration ==="
WAS_PF=false; systemctl is-active --quiet inky-photoframe.service 2>/dev/null && WAS_PF=true
WAS_UI=false; systemctl is-active --quiet inky-webui.service 2>/dev/null && WAS_UI=true
WAS_AG=false; systemctl is-active --quiet AdGuardHome.service 2>/dev/null && WAS_AG=true

$WAS_PF && sudo systemctl stop inky-photoframe.service || true
$WAS_UI && sudo systemctl stop inky-webui.service || true
$WAS_AG && sudo systemctl stop AdGuardHome.service || true

migrate_dir() {
    local src="$1"
    local dst="$2"
    local owner="$3"
    if [ -L "$src" ]; then
        echo "  Already symlinked: $src -> $(readlink "$src")"
        return
    fi
    sudo mkdir -p "$dst"
    if [ -d "$src" ]; then
        echo "  Migrating $src -> $dst ..."
        sudo rsync -a "$src/" "$dst/"
        sudo rm -rf "$src"
    fi
    sudo ln -s "$dst" "$src"
    sudo chown -h "$owner" "$src"
    sudo chown -R "$owner" "$dst"
}

migrate_dir "$REPO_DIR/photoframe/image" "$MOUNT_POINT/photos" "$RUN_USER:$RUN_USER"
migrate_dir "$REPO_DIR/photoframe/.state" "$MOUNT_POINT/state/photoframe" "$RUN_USER:$RUN_USER"
migrate_dir "$REPO_DIR/webui/.state" "$MOUNT_POINT/state/webui" "$RUN_USER:$RUN_USER"

if [ -d /opt/AdGuardHome/data ] || [ -L /opt/AdGuardHome/data ]; then
    migrate_dir "/opt/AdGuardHome/data" "$MOUNT_POINT/adguard-data" "root:root"
fi

# Offload persistent systemd journal logs onto USB drive
if [ -d /var/log/journal ] && [ ! -L /var/log/journal ]; then
    echo "  Migrating /var/log/journal -> $MOUNT_POINT/logs/journal ..."
    sudo systemctl stop systemd-journald.socket systemd-journald.service || true
    sudo rsync -a /var/log/journal/ "$MOUNT_POINT/logs/journal/"
    sudo rm -rf /var/log/journal
    sudo ln -s "$MOUNT_POINT/logs/journal" /var/log/journal
    sudo systemctl start systemd-journald.service || true
elif [ ! -e /var/log/journal ]; then
    sudo ln -s "$MOUNT_POINT/logs/journal" /var/log/journal
    sudo systemctl restart systemd-journald.service || true
fi

echo "=== 5. Restarting services ==="
$WAS_AG && sudo systemctl start AdGuardHome.service || true
$WAS_PF && sudo systemctl start inky-photoframe.service || true
$WAS_UI && sudo systemctl start inky-webui.service || true

echo ""
echo "===================================================================="
echo "USB Offload Complete!"
echo "===================================================================="
df -h / "$MOUNT_POINT"
echo ""
echo "Offloaded to $MOUNT_POINT:"
echo "  - Photos        : $REPO_DIR/photoframe/image -> $MOUNT_POINT/photos"
echo "  - Frame State   : $REPO_DIR/photoframe/.state -> $MOUNT_POINT/state/photoframe"
echo "  - Web Hub State : $REPO_DIR/webui/.state -> $MOUNT_POINT/state/webui"
echo "  - AdGuard Data  : /opt/AdGuardHome/data -> $MOUNT_POINT/adguard-data"
echo "  - Journal Logs  : /var/log/journal -> $MOUNT_POINT/logs/journal"
echo ""
echo "A live USB storage badge will now appear in your COCO System Health Bar!"
