# 💽 USB Storage Offload Guide (32 GB+ USB Drive)

Moves photos, sensor/watchdog state, AdGuard Home query logs, and systemd journal logs off your microSD card onto a plugged-in USB flash drive or SSD (`/mnt/coco-usb`).

## What Gets Offloaded Safely
| Data | Moved To | Why |
| :--- | :--- | :--- |
| **Photo Album** (`photoframe/image`) | `/mnt/coco-usb/photos` | Store thousands of photos with zero SD card pressure |
| **Dashboard & Sensor State** (`webui/.state`, `photoframe/.state`) | `/mnt/coco-usb/state/` | Aranet4 CO₂ history, Watchdog history, known devices, caches |
| **AdGuard Home Logs & Filters** (`/opt/AdGuardHome/data`) | `/mnt/coco-usb/adguard-data` | Keeps frequent DNS query-log writes off the SD card |
| **Systemd Journal Logs** (`/var/log/journal`) | `/mnt/coco-usb/logs/journal` | Prevents log growth from filling a 4 GB SD card |

## 1. Find Your USB Drive Partition

Plug the USB drive into a Raspberry Pi USB port and run:
```bash
lsblk -o NAME,SIZE,FSTYPE,LABEL,MOUNTPOINTS
```
Look for your 32 GB drive (typically `sda` → partition **`/dev/sda1`**).

## 2. Run the Offload Script

- **Recommended (brand-new or empty USB drive — formats as Linux `ext4`):**
  ```bash
  cd ~/rp-inky
  git pull
  ./usb/setup-usb-offload.sh --device /dev/sda1 --format
  ```
- **If the drive is already formatted as `ext4` and you want to keep its existing files:**
  ```bash
  ./usb/setup-usb-offload.sh --device /dev/sda1
  ```

The script mounts by `UUID` with `nofail,noatime` in `/etc/fstab` (so your Pi still boots cleanly even if the USB drive is unplugged), migrates all existing files with `rsync` before creating symlinks, and restarts your services.

Once mounted, a live **`💽 USB: X/Y GB (%)`** badge automatically appears in the **COCO System Health Bar**!

---

## 3. Automated Nightly Backups (`coco-backup.timer`)

Install the nightly 3:15 AM systemd backup timer (archives all `config.local.json` files, VPN profiles, sensor history, and photo metadata to `/mnt/coco-usb/backups/`, automatically keeping the last 7 snapshots):

```bash
./usb/install-backup-timer.sh
```

You can also trigger an instant backup anytime from the **💽 USB Drive Explorer** modal (**💾 Backup Now**) in your COCO Dashboard and download the `.tar.gz` straight to your Mac or phone.
