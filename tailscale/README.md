# 🔐 Tailscale — Connect to COCO Dashboard from Outside Home

Access your **COCO Home Automation Dashboard**, **AdGuard Home**, and home LAN devices securely from anywhere in the world (cellular, coffee shop, travel Wi-Fi) with **zero router port-forwarding** and **automatic trusted HTTPS**.

Tailscale uses ~45 MB RAM and <1% CPU on your Raspberry Pi 4 and creates an encrypted WireGuard mesh private to your account.

---

## What You Can Do Away from Home
- **Open the COCO Dashboard** (`https://<pi-name>.<tailnet>.ts.net`) from your phone or laptop — check CO₂, Govee temp, Litter-Robot 4, network devices, and uptime watchdog.
- **Upload photos to your e-ink frame** directly from your phone while traveling.
- **Trigger Wake-on-LAN** to turn on your home PC remotely.
- **Check AdGuard Home** (`https://<pi-name>.<tailnet>.ts.net:3000`).
- **Use your home internet as a private Exit Node** on untrusted hotel/airport Wi-Fi.

---

## Step-by-Step Setup

### Step 1 — Install Tailscale on Your Raspberry Pi
SSH into your Raspberry Pi at home and run:
```bash
cd ~/rp-inky
git pull
./tailscale/install-tailscale.sh
```
During installation, Tailscale prints a login URL (`https://login.tailscale.com/a/...`). Open it on your phone or computer and sign in (Google, Apple, GitHub, Microsoft, etc.).

### Step 2 — Enable MagicDNS & HTTPS (One-Time in Admin Console)
1. Open the **[Tailscale Admin Console → DNS](https://login.tailscale.com/admin/dns)**.
2. Make sure **MagicDNS** is enabled.
3. Scroll down to **HTTPS Certificates** and click **Enable HTTPS**.
4. *(Recommended)* Go to **[Machines](https://login.tailscale.com/admin/machines)**, click **`...`** next to your Raspberry Pi, and select **Disable key expiry** so the Pi never disconnects after 180 days.

### Step 3 — Enable Private HTTPS + Dashboard PIN on the Pi
Run the included helper script to set up a private HTTPS URL (`tailscale serve`) and lock the dashboard with a PIN (HttpOnly `SameSite=Strict` session cookie + 5-attempt brute-force lockout):
```bash
./tailscale/enable-remote-https.sh --pin 2468
```
*(Replace `2468` with your own PIN. You can change it anytime with `~/.virtualenvs/pimoroni/bin/python ~/rp-inky/webui/server.py --set-pin NEW_PIN`.)*

At the end, the script prints your personal private URLs, for example:
- **COCO Dashboard:** `https://raspberrypi.tailXXXX.ts.net`
- **AdGuard Home:** `https://raspberrypi.tailXXXX.ts.net:3000`

### Step 4 — Connect from Your Phone or Mac (Outside Home)
1. Install the official **Tailscale** app from the App Store (iPhone/iPad), Google Play (Android), or [tailscale.com/download](https://tailscale.com/download) (macOS/Windows).
2. Sign in with the **same Tailscale account** you used on the Raspberry Pi.
3. Toggle Tailscale **ON** in the app.
4. Open your private HTTPS URL (`https://raspberrypi.tailXXXX.ts.net`) in Safari or Chrome and enter your PIN.
5. **Pin to Home Screen (Recommended):**
   - **iPhone (Safari):** Tap **Share** (`↑`) → **Add to Home Screen** → **Add**.
   - **Android (Chrome):** Tap **`⋮`** → **Add to Home screen**.
   - Now you have a one-tap **COCO** app icon on your phone that works both at home and away!

> **Note:** Your URL is **private to your Tailscale account**. If someone without your Tailscale account tries to open it, it will not load at all.

---

## Optional: Access Whole Home LAN & Use as Exit Node

If you also want to reach other home devices by their local IP (e.g. `192.168.86.x` router, NAS, printer) or route your phone's internet through your home connection while traveling:

1. Open **[Tailscale Admin Console → Machines](https://login.tailscale.com/admin/machines)**.
2. Click **`...` → Edit route settings** next to your Raspberry Pi.
3. Check **Subnet routes** (e.g. `192.168.86.0/24`) and **Use as exit node** → **Save**.
4. In the Tailscale app on your phone, you can now:
   - Reach local IPs directly (e.g. `http://192.168.86.1`).
   - Tap **Exit Node → raspberrypi** whenever you want to browse through your home internet.

---

## How It Coexists with `Home-VPN` & AdGuard Home
- **`--accept-dns=false`**: Keeps Tailscale from overwriting `/etc/resolv.conf`, so AdGuard Home and `rp-vpn` continue resolving DNS normally.
- **Separate Routing Table**: `rp-vpn` isolates `wlan0` (`Home-VPN`) traffic in routing table `52000`, while Tailscale uses its own `tailscale0` table (`52`) on the host — they do not conflict.
- You can monitor Tailscale status (IP, MagicDNS name, online peers) live inside the **🌐 Network** tab of the COCO Dashboard.

---

## Troubleshooting

| Issue | Fix |
|---|---|
| **Page won't load away from home** | Make sure the **Tailscale app is toggled ON** on your phone/Mac and your Pi shows **Connected** in [Admin Console → Machines](https://login.tailscale.com/admin/machines). |
| **`tailscale serve` says HTTPS not enabled** | Enable **MagicDNS** and **HTTPS Certificates** in [Admin Console → DNS](https://login.tailscale.com/admin/dns), then re-run `./tailscale/enable-remote-https.sh`. |
| **Check what URLs are active on the Pi** | Run `tailscale serve status` and `tailscale status` on the Pi. |
| **Pi went offline after ~6 months** | Disable key expiry in [Admin Console → Machines](https://login.tailscale.com/admin/machines) (`...` → **Disable key expiry**), or re-authenticate with `sudo tailscale up`. |
| **Disable Tailscale Serve (revert to LAN-only)** | Run `sudo tailscale serve reset` on the Pi. |
