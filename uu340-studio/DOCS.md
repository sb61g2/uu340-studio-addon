# UU340 Studio — Home Assistant Add-on

All-in-one 24/7 host for compatible **2.2" BWR AX8052-based (UU340)** e-paper shelf tags running ShelfKit Callisto/Galileo firmware on Raspberry Pi (`aarch64`) or `amd64`.

> **Disclaimer:** Independent open-source community project. Not affiliated with, endorsed by, or sponsored by VusionGroup / SES-imagotag, onsemi, or Espressif. All product names and trademarks belong to their respective owners and are referenced solely to describe hardware compatibility.

## What's Included

- **UU340 Studio** in the Home Assistant Sidebar (**Ingress**) and `http://<ha-ip>:8749/`
- **ShelfKit-Server** (US 915 MHz Galileo Hub controller + Home Assistant MQTT) on `http://<ha-ip>:8765/`
- **Persistent `/data` storage** for `shelfkit.db`, custom label styles, and batch inventory (automatically included in HA Backups)
- **Optional built-in Cloudflare Tunnel** (`cloudflared`) so your Cloudflare Access hostnames stay online 24/7
- **Bring-your-own firmware images for USB flashing:** To keep this public repository free of third-party SDK binaries, build or download `callisto-full.hex` / `galileo-full.hex` from [BeatSkip/ShelfKit](https://github.com/BeatSkip/ShelfKit) and place them in `/data/uu340/firmware/` if you want to USB-flash tags directly from Home Assistant.

## Configuration

| Option | Default | Notes |
| --- | --- | --- |
| `auto_start_hub` | `true` | Automatically starts ShelfKit-Server on boot |
| `hub_mode` | `wifi` | `wifi` (`socket://uu340.local:3400`), `wired` (shared XIAO USB), or `dedicated` (USB path) |
| `hub_wifi_host` | `uu340.local` | Hostname or IP of your XIAO ESP32-S3 bridge on Wi-Fi |
| `hub_usb_port` | `""` | Optional Linux USB port (e.g. `/dev/ttyACM0`) for `dedicated` mode |
| `fleet_public_url` | `""` | Optional HTTPS URL (e.g. `https://uu340-fleet.example.com/`) for the embedded Fleet tab when using Nabu Casa or Cloudflare |
| `cloudflare_tunnel_token` | `""` | Optional Cloudflare Tunnel token (masked as password) |
