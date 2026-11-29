#!/bin/bash
# Enable secure remote HTTPS access to COCO Home Automation Dashboard via Tailscale Serve.
#
# - Zero open ports on your home router (private to your Tailscale account only)
# - Automatic Let's Encrypt HTTPS certificate: https://<pi-name>.<tailnet>.ts.net
# - Optionally sets a Dashboard PIN (with HttpOnly session cookie + 5-attempt brute-force lockout)
set -euo pipefail

if [ "$(uname -s)" != "Linux" ]; then
    echo "This script is for Raspberry Pi OS (Linux)." >&2
    exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$SCRIPT_DIR")"
VENV="${VENV:-$HOME/.virtualenvs/pimoroni}"
PYTHON="$VENV/bin/python"
[ -x "$PYTHON" ] || PYTHON="python3"

PIN=""
INCLUDE_ADGUARD=true

usage() {
    cat <<EOF
Usage: $0 [options]

Options:
  --pin PIN        Set (or update) the COCO Dashboard browser PIN (recommended!)
  --no-adguard     Only expose COCO Dashboard (:8080), skip AdGuard Home (:3000)
  -h, --help       Show this help
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --pin)        PIN="${2:-}"; shift 2 ;;
        --no-adguard) INCLUDE_ADGUARD=false; shift ;;
        -h|--help)    usage; exit 0 ;;
        *) echo "Unknown option: $1" >&2; usage; exit 1 ;;
    esac
done

if ! command -v tailscale >/dev/null 2>&1; then
    echo "Tailscale is not installed yet. Run ./tailscale/install-tailscale.sh first." >&2
    exit 1
fi

if [ -n "$PIN" ]; then
    echo "=== 1. Setting COCO Dashboard PIN ==="
    "$PYTHON" "$REPO_DIR/webui/server.py" --set-pin "$PIN"
    sudo systemctl restart inky-webui.service 2>/dev/null || true
fi

echo "=== 2. Enabling Tailscale HTTPS Reverse Proxy (Private to Your Tailnet) ==="
sudo tailscale serve --bg http://127.0.0.1:8080

if $INCLUDE_ADGUARD && systemctl is-active --quiet AdGuardHome.service 2>/dev/null; then
    sudo tailscale serve --bg --https=3000 http://127.0.0.1:3000 || true
fi

TS_DNS="$(tailscale status --json 2>/dev/null | python3 -c 'import json,sys; d=json.load(sys.stdin); print((d.get("Self",{}).get("DNSName","") or "").rstrip("."))' 2>/dev/null || true)"
TS_IP="$(tailscale ip -4 2>/dev/null | head -n 1 || true)"

cat <<EOF

====================================================================
Secure Remote HTTPS Access Enabled!
====================================================================

Private HTTPS URL (works ONLY when Tailscale is ON on your phone/Mac):
  COCO Dashboard : https://${TS_DNS:-${TS_IP:-your-pi.ts.net}}
  AdGuard Home   : https://${TS_DNS:-${TS_IP:-your-pi.ts.net}}:3000

Security in place:
  1. Zero router ports exposed to the public internet (Tailscale WireGuard mesh)
  2. Automatic trusted HTTPS certificate (valid padlock in Safari/Chrome)
  3. Dashboard PIN + HttpOnly SameSite=Strict session cookie + 5-attempt lockout
     (Set/change PIN anytime: $PYTHON $REPO_DIR/webui/server.py --set-pin YOUR_PIN)

Check active serve routes:
  tailscale serve status
EOF
