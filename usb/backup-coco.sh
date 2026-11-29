#!/bin/bash
# Create a compressed COCO Home Automation Dashboard backup on /mnt/coco-usb/backups (keeps last 7).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$SCRIPT_DIR")"
KEEP_BACKUPS="${KEEP_BACKUPS:-7}"

python3 - "$REPO_DIR" "$KEEP_BACKUPS" <<'PY'
import json, sys
from pathlib import Path

repo = Path(sys.argv[1]).resolve()
keep = int(sys.argv[2])
sys.path.insert(0, str(repo))
from webui.system_health import create_coco_backup

res = create_coco_backup(repo, keep_last=keep)
print(json.dumps(res, indent=2))
PY
