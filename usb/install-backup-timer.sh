#!/bin/bash
# Install nightly 3:15 AM automated COCO backups to /mnt/coco-usb/backups via systemd timer.
set -euo pipefail

if [ "$(uname -s)" != "Linux" ]; then
    echo "This installer is for Raspberry Pi OS (Linux)." >&2
    exit 1
fi

RUN_USER="${SUDO_USER:-$USER}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
chmod +x "$SCRIPT_DIR/backup-coco.sh"

sudo tee /etc/systemd/system/coco-backup.service >/dev/null <<EOF
[Unit]
Description=COCO Home Automation Dashboard Nightly Backup
After=local-fs.target

[Service]
Type=oneshot
User=${RUN_USER}
ExecStart=${SCRIPT_DIR}/backup-coco.sh
EOF

sudo tee /etc/systemd/system/coco-backup.timer >/dev/null <<'EOF'
[Unit]
Description=Run COCO Nightly Backup daily at 03:15

[Timer]
OnCalendar=*-*-* 03:15:00
RandomizedDelaySec=10m
Persistent=true

[Install]
WantedBy=timers.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now coco-backup.timer

echo "Running initial backup now..."
sudo systemctl start coco-backup.service
ls -lh /mnt/coco-usb/backups 2>/dev/null || true
echo ""
echo "Nightly backup timer installed! Check anytime with: systemctl list-timers coco-backup.timer"
