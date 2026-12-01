<p align="center">
  <img src="docs/coco-badge.png" alt="COCO Home Automation Dashboard" width="160">
</p>

# 🐈‍⬛ COCO Home Automation Dashboard

![Release](https://img.shields.io/badge/branch-release-2dd4bf?style=flat-square)
![Platform](https://img.shields.io/badge/platform-Raspberry%20Pi%204-f59e0b?style=flat-square)
![Python](https://img.shields.io/badge/python-3.9%2B-38bdf8?style=flat-square)
![License](https://img.shields.io/badge/license-MIT-22c55e?style=flat-square)

An all-in-one, lightweight **Raspberry Pi 4** home automation appliance and mobile-friendly web dashboard (`http://<pi-ip>:8080`) with zero external CDN dependencies and minimal memory footprint (~15–30 MB RAM).

---

## Features

| Module | What It Does | Guide |
| :--- | :--- | :--- |
| **Web Control Dashboard** (`webui/`) | Unified mobile-friendly control center with optional PIN lock, live Pi System Health Bar (CPU temp, RAM, SD card, throttling, Log2RAM), and instant actions. | [webui/README.md](webui/README.md) |
| **E-Ink Photo & Weather Frame** (`photoframe/`) | Portrait 480×800 digital photo frame (with EXIF location/date) + high-contrast Hourly Weather, Rain Chance, editorial Quote/Fun Fact card & live **COCO Home indoor sensor strip** (CO₂, Temp/RH, Litter-Robot %). | [photoframe/README.md](photoframe/README.md) |
| **Multi-Country VPN & 5 GHz Hotspot** (`vpn/`) | Always-on WireGuard/OpenVPN router with 1-tap country switcher, leak-proof `nftables` kill-switch, 5 GHz `VHT80` hotspot (editable SSID & password in UI), and 500+ Mbps LAN gateway mode. | [vpn/README.md](vpn/README.md) |
| **Home Network & Bandwidth Scanner** (`webui/`) | Discovers LAN & hotspot devices with OUI vendor + mDNS/Bonjour names, live per-client hotspot Mbps & totals, custom nicknames, and **New-Device push alerts**. | [webui/README.md](webui/README.md) |
| **Aranet4 Air Quality / CO₂ Monitor** (`webui/`) | Passive Bluetooth Low Energy (BLE) readout of CO₂ (ppm), Temperature, Humidity, Pressure & Battery, interactive SVG trend chart, and high-CO₂ push alerts. | [webui/README.md](webui/README.md) |
| **Govee H5103 Thermometer** (`webui/`) | Official Govee Open API readout of Temperature (°F/°C) & Humidity (%), interactive SVG trend chart, and high/low comfort alerts (zero extra packages). | [webui/README.md](webui/README.md) |
| **Litter-Robot 4 Dashboard** (`webui/`) | Live Waste Drawer %, Clean Litter %, **Gholi & Coco two-cat weight trends** (auto-clustering heavier vs. lighter cat), 7-day cycle chart, 1-tap controls, and full-drawer alerts via `pylitterbot`. | [webui/README.md](webui/README.md) |
| **Uptime Watchdog, Speed History & Digest** (`webui/`) | 60s ISP/VPN/LAN/System probes, **ISP/VPN Speed History chart**, **Daily Morning Digest & Quiet Hours**, phone push alerts (**Telegram, ntfy.sh, Pushover, Webhook**), and 1-tap Wake-on-LAN. | [webui/README.md](webui/README.md) |
| **AdGuard Home DNS Blocker** (`adguard/`) | Whole-home ad & tracker blocking on port `53` (Web UI on `:3000`) with automatic coexistence for your VPN hotspot. | [adguard/README.md](adguard/README.md) |
| **Tailscale Remote HTTPS** (`tailscale/`) | Zero-config private HTTPS (`tailscale serve`) + PIN sessions with brute-force protection to reach your COCO dashboard securely from anywhere. | [tailscale/README.md](tailscale/README.md) |
| **`log2ram` SD Card Protector** (`log2ram/`) | Mounts `/var/log` in a 128 MB RAM disk with a 64 MB `journald` cap to dramatically extend microSD card lifespan. | [log2ram/README.md](log2ram/README.md) |
| **USB Storage Offload & Nightly Backups** (`usb/`) | Offloads photos, state, AdGuard data & journal logs to `/mnt/coco-usb`, includes an interactive **USB Drive Explorer**, and automated **nightly `.tar.gz` backups** (keeps last 7). | [usb/README.md](usb/README.md) |

---

## Requirements

- **Raspberry Pi 4** (or compatible Pi) running **Raspberry Pi OS Lite (Bookworm or later)**
- **Optional hardware** (every module is independent — install only what you use):
  - 7.3" 6-color Spectra e-ink display (PIM773) on the 40-pin GPIO header for `photoframe/`
  - Aranet4 CO₂ monitor (Bluetooth Low Energy) for the Air / CO₂ tab
  - Whisker Litter-Robot 4 account for the Litter-Robot tab
  - WireGuard (`.conf`) or OpenVPN (`.ovpn`) configs for the VPN tab

---

## Quick Start (Shareable `release` Branch)

### 1. Clone the `release` branch on your Raspberry Pi
```bash
sudo apt-get update && sudo apt-get install -y git python3-venv
git clone -b release https://github.com/kiagithub/rp-inky.git coco-dashboard
cd coco-dashboard
```

### 2. Install the COCO Web Dashboard (Core)
```bash
./webui/install-webui.sh
```
*(Optional: add `--pin 2468` to require a PIN in the browser, or `--port 8080` to pick a custom port.)*

Open **`http://<your-pi-ip>:8080`** from your phone or computer!
*(Tip: On iPhone Safari, tap **Share → Add to Home Screen** to pin COCO as a full-screen app.)*

### 3. Install Optional Modules (Pick Any You Want)

- **E-Ink Photo & Weather Frame** (if you have a 7.3" Spectra 6 panel attached):
  ```bash
  ./install.sh
  ./photoframe/install-service.sh --city "Your City" --country US --state "Your State"
  ```
- **Multi-Country VPN & 5 GHz Hotspot**:
  ```bash
  sudo ./vpn/install-vpn.sh
  sudo rp-vpn import /path/to/your/configs/
  ```
- **AdGuard Home (Whole-Home Ad Blocker)**:
  ```bash
  ./adguard/install-adguard.sh
  ```
- **Tailscale (Remote Access from Anywhere)**:
  ```bash
  ./tailscale/install-tailscale.sh
  ./tailscale/enable-remote-https.sh --pin 2468
  ```
- **`log2ram` (MicroSD Card Protection)**:
  ```bash
  ./log2ram/install-log2ram.sh && sudo reboot
  ```
- **Aranet4 CO₂ Bluetooth Support** (`~2 MB`):
  ```bash
  ~/.virtualenvs/pimoroni/bin/pip install --no-cache-dir bleak
  sudo rfkill unblock bluetooth && sudo systemctl enable --now bluetooth && sudo bluetoothctl power on
  sudo usermod -aG bluetooth $USER && sudo systemctl restart inky-webui
  ```
- **Litter-Robot 4 Support**:
  ```bash
  ~/.virtualenvs/pimoroni/bin/pip install --no-cache-dir pylitterbot
  sudo systemctl restart inky-webui
  ```

---

## 🔐 Remote Access from Outside Home (Tailscale)

You can securely open your COCO Dashboard from your phone or laptop anywhere in the world (cellular, travel Wi-Fi) with **zero router port-forwarding** and **automatic HTTPS**:

1. **Install Tailscale on your Raspberry Pi:**
   ```bash
   ./tailscale/install-tailscale.sh
   ```
   Open the printed login link to sign in, then enable **MagicDNS** & **HTTPS Certificates** in [Tailscale Admin Console → DNS](https://login.tailscale.com/admin/dns) *(and disable key expiry for your Pi under **Machines**)*.
2. **Enable Private HTTPS + Dashboard PIN on the Pi:**
   ```bash
   ./tailscale/enable-remote-https.sh --pin 2468
   ```
   This prints your private HTTPS URL (e.g. `https://raspberrypi.tailXXXX.ts.net`).
3. **Connect from your Phone / Mac:**
   Install the **Tailscale** app, sign in with the same account, toggle Tailscale **ON**, and open your `https://…ts.net` URL *(pin it to your iPhone/Android Home Screen for 1-tap access)*.

See the full step-by-step guide (including Subnet Routing, Exit Node, and troubleshooting) in **[tailscale/README.md](tailscale/README.md)**.

---

## 🐈‍⬛ Custom COCO Artwork & Emojis

The dashboard uses custom COCO Home iconography stored in `webui/static/img/`:
- **App Icon, Favicon & Header Badge**: `webui/static/img/coco-badge.png`
- **Custom Tab & Modal Emojis**: `webui/static/img/emoji/{lights,night,locked,cozy,alert,away}.png`

<p align="center">
  <img src="docs/coco-emoji-set.jpg" alt="COCO Smart Home Emoji Set" width="420">
</p>

---

## Repository Layout

```text
.
├── webui/            COCO Home Automation Dashboard web server, SPA UI & integrations
│   ├── server.py         HTTP server & REST API (default port 8080)
│   ├── photos.py         camera-roll 480x800 crop uploader & instant frame trigger
│   ├── vpn_bridge.py     multi-country VPN switcher, hotspot SSID/password & benchmark
│   ├── network.py        LAN/Hotspot device scanner, OUI/mDNS names & new-device alerts
│   ├── aranet.py         Aranet4 CO2 BLE monitor, trend history & high-CO2 alerts
│   ├── litterrobot.py    Whisker Litter-Robot 4 dashboard & alerts (pylitterbot)
│   ├── system_health.py  Pi CPU temp, RAM, SD card, throttling & Log2RAM telemetry
│   ├── adguard.py        AdGuard Home local status bridge
│   ├── tailscale.py      Tailscale remote access status bridge
│   └── monitor.py        ISP/VPN/LAN/System uptime monitor, push alerts & Wake-on-LAN
├── photoframe/       E-ink photo frame & Weather/Quote dashboard application
├── vpn/              Always-on multi-country VPN, 5 GHz hotspot & failover watchdog
├── adguard/          AdGuard Home installer & router DNS coexistence guide
├── tailscale/        Tailscale remote access installer & subnet router guide
├── log2ram/          log2ram SD card protector installer & tuning guide
├── tests/            Offline unit tests (70 tests covering all modules)
└── pyproject.toml    Ruff linter & Python project configuration
```

---

## Local Development & Testing (macOS / Linux)

Run the entire dashboard locally on your Mac without Raspberry Pi hardware:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install pillow pytest ruff==0.15.20

# Preview the Web Dashboard locally
python webui/server.py --port 8080
open http://127.0.0.1:8080

# Preview the 480x800 e-ink frame offline
python photoframe/photoframe.py --preview /tmp/frame.png --offline

# Run all tests & linter
python -m pytest tests/test_photoframe.py tests/test_vpn.py tests/test_webui.py -q
ruff check photoframe vpn webui tests/test_photoframe.py tests/test_vpn.py tests/test_webui.py
```

### Personal Overrides (`config.local.json`)
All personal credentials, PINs, city overrides, VPN profiles, device nicknames, and alert tokens are stored in **git-ignored** `config.local.json` / `.state/` files — safe to keep private across `git pull` updates and when sharing this repository.

## License

MIT — see [LICENSE](LICENSE).
