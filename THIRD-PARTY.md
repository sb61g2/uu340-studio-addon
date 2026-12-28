# Third-Party Components & Attribution

This project builds upon and includes the following open-source work. Each component remains subject to its original license and copyright notice.

---

## 1. BeatSkip/ShelfKit

- **Source:** https://github.com/BeatSkip/ShelfKit
- **Upstream Commit:** `25a29d3`
- **Included Components:**
  - `ShelfKit/ShelfKit-Server/` — ShelfKit fleet server, web UI, and `inkapps` (verbatim upstream `LICENSE` and `THIRD-PARTY.md` included alongside `shelfkit-server.py`)
  - `axsdb_tool/` — AXSDB Python client (minor `FLASH_WRITE_CHUNK = 256` adjustment for ESP32-S3 USB-CDC chunking)
  - `firmware/XiaoAxsdb/` — ESP32-S3 implementation of the ShelfKit AXSDB serial/binary protocol
- **License (verbatim MIT License):**

```text
MIT License

Copyright (c) 2026 BeatSkip and the ShelfKit contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### Upstream Credits Carried From ShelfKit

Per `BeatSkip/ShelfKit`'s `THIRD-PARTY.md`:
- **DejaVu Fonts** (`ShelfKit-Server/shelfkit/fonts/`): Bitstream Vera / Arev license (verbatim `LICENSE` included in `shelfkit/fonts/LICENSE`).
- **OpenEPaperLink** (https://github.com/OpenEPaperLink/OpenEPaperLink) & `dovjonu` — protocol inspiration and check-in backoff concepts.
- **atc1441** — G1 e-paper panel drive research.
- **Pervasive Displays (PDLS)** — panel start-up sequences.
- **Mark Arvidson (`sagacis`)** — Callisto firmware and `meds` / `slogan` inkapps.

*(Note: Prebuilt AX8052 firmware binaries `callisto-full.hex` and `galileo-full.hex` link portions of onsemi's non-MIT `libmf` SDK and are intentionally omitted from the public Home Assistant Add-on repository; build or obtain them directly from [BeatSkip/ShelfKit](https://github.com/BeatSkip/ShelfKit).)*

---

## 2. Runtime Dependencies (Fetched at Container Build Time)

- **Python packages** (`pyserial`, `Pillow`, `paho-mqtt`, `esptool`): Installed via `pip` under their respective open-source licenses (BSD / HPND / EPL-2.0 / GPL-2.0+).
- **Cloudflare `cloudflared`** (Apache-2.0): Fetched at Docker build time from official GitHub releases (`cloudflare/cloudflared`).
- **Espressif `arduino-esp32` (LGPL-2.1) & `ESP-IDF` (Apache-2.0):** Used when compiling `firmware/XiaoAxsdb/XiaoAxsdb.ino` for Seeed XIAO ESP32-S3.

---

## Trademark Disclaimer

This is an independent open-source community project. It is not affiliated with, endorsed by, or sponsored by **VusionGroup / SES-imagotag**, **onsemi**, **Espressif**, or **Cloudflare**. All product names, model numbers, and trademarks are the property of their respective owners and are used strictly for factual hardware-compatibility identification.
