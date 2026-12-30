#!/usr/bin/env python3
"""UU340 Studio — Comprehensive, dummy-proof control center for Vusion 2.2" BWR UU340 e-paper tags.

Local web app on http://127.0.0.1:8749/ integrating:
  1. Hub & Hardware: Live 12-pad PCB contact monitor, USB/Wi-Fi Hub bridge, Phone standalone setup
  2. Batch Labels:   Toolbox & drawer inventory studio — custom BWR styles, live pixel preview,
                     bulk paste/CSV import, Tap-to-Pair auto-assignment, 1-click wireless batch push
  3. Bulk Flash:     Assembly-line Bulk Label Flasher (auto-unlock + Callisto US 915),
                     Bulk Unlock-Only (0x54), Hub Flasher (Galileo), Safe Standby + escalating audio
  4. Fleet & Labels: Embedded ShelfKit-Server fleet dashboard (http://127.0.0.1:8765/)
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))

from serial.tools import list_ports  # noqa: E402
from axsdb_tool import protocol as p  # noqa: E402
from axsdb_tool.client import AxdbgClient, DebugError, LockedError  # noqa: E402
from axsdb_tool.image import FLASH_WRITE_CHUNK, full_image, parse_intel_hex  # noqa: E402
from axsdb_tool.serial_transport import SerialTransport  # noqa: E402
import audio_feedback as audio  # noqa: E402
import label_renderer as lr  # noqa: E402

HTTP_PORT = int(os.environ.get("STUDIO_PORT", "8749"))
HUB_HTTP_PORT = int(os.environ.get("HUB_PORT", "8765"))
DEFAULT_FLASHER_PORT = os.environ.get("AXSDB_PORT", "/dev/cu.usbmodem3101" if sys.platform == "darwin" else "")
SHELFKIT_DB = os.environ.get("SHELFKIT_DB", "")
FLEET_PUBLIC_URL = os.environ.get("FLEET_PUBLIC_URL", "")

FW_DIR = APP_DIR / "firmware"
DATA_DIR = Path(os.environ.get("UU340_DATA_DIR", str(APP_DIR / "data")))
RENDER_DIR = DATA_DIR / "rendered"
BATCH_FILE = DATA_DIR / "batch_inventory.json"
STYLES_FILE = DATA_DIR / "styles.json"
UI_FILE = APP_DIR / "studio_ui.html"

def _fw_file(name: str) -> Path:
    custom = DATA_DIR / "firmware" / name
    return custom if custom.is_file() else (FW_DIR / name)


IMAGES = {
    "callisto": _fw_file("callisto-full.hex"),
    "galileo": _fw_file("galileo-full.hex"),
    "galileo-combo": _fw_file("galileo-combo-full.hex"),
    "unlocked": _fw_file("unlocked-badge.hex"),
}
VALID_MODES = (
    "idle",
    "flash-label", "bulk-callisto",
    "flash-unlock", "bulk-unlock",
    "erase-and-flash-galileo", "erase-and-flash-galileo-combo",
)
PAT_A = re.compile(r"D7=(\d+)/(\d+) D8=(-?\d+)/(-?\d+) D9=(-?\d+)/(-?\d+) D10=(-?\d+)/(-?\d+)(?: UP=(\d)(\d)(\d))?")
PAT_W = re.compile(r"sta=(\S+) ap=(\S+) ssid=(\S*) mdns=(\S+) hub=(\d) tcp=(\d)")
PAT_G = re.compile(r"pwr=(\d) gnd=(\d) rx=(\d) tx=(\d) pong=(\d) d5=(-?\d+) d6=(\d+)/(\d+) rtt=(\d+) age=(\d+) tags=(\d+)")
LATEST_XIAO_VER = "020104006800e2"

SAMPLE_TOOLBOX_ITEMS = [
    {"id": "d1", "code": "D1", "title": "Metric Sockets", "items": "8-19mm 3/8\", Deep & Shallow, Ratchets, Extensions, Swivels", "cabinet": "RED CHEST", "icon": "wrench", "tag_id": "3772"},
    {"id": "d2", "code": "D2", "title": "SAE Sockets", "items": "1/4\"-7/8\", 1/4\" & 3/8\" Drive, Breaker Bar, Adapters", "cabinet": "RED CHEST", "icon": "wrench", "tag_id": ""},
    {"id": "d3", "code": "D3", "title": "Screwdrivers", "items": "Phillips #0-#3, Flathead, Torx T8-T30, Precision Drivers", "cabinet": "RED CHEST", "icon": "gear", "tag_id": ""},
    {"id": "d4", "code": "D4", "title": "Pliers & Cutters", "items": "Needle Nose, Flush Cut, Linesman, Channel Locks, Strippers", "cabinet": "RED CHEST", "icon": "cut", "tag_id": ""},
    {"id": "d5", "code": "D5", "title": "Metric Fasteners", "items": "M3 M4 M5 M6 Bolts, Lock Nuts, Washers, Heat-Set Inserts", "cabinet": "PARTS BIN", "icon": "bolt", "tag_id": ""},
    {"id": "d6", "code": "D6", "title": "Electrical & Wire", "items": "Wago Clips, Heat Shrink, Crimp Terminals, Multimeter Leads", "cabinet": "BENCH", "icon": "electric", "tag_id": ""},
    {"id": "d7", "code": "D7", "title": "Batteries & Cells", "items": "CR2450, CR2032, AA / AAA, 18650 Cells, Coin Tester", "cabinet": "BENCH", "icon": "battery", "tag_id": ""},
    {"id": "d8", "code": "D8", "title": "Measuring & Layout", "items": "Digital Calipers, Tape Measures, Square, Scriber, Feeler Gauges", "cabinet": "BENCH", "icon": "measure", "tag_id": ""},
]

state_lock = threading.Lock()
batch_lock = threading.Lock()
state: dict[str, Any] = {
    "adapter": "connecting",
    "flasher_port": DEFAULT_FLASHER_PORT,
    "version": "",
    "stage": "armed",       # idle | armed | running | done | error
    "mode": "flash-label",  # idle | flash-label | bulk-callisto | erase-and-flash-galileo
    "armed": True,
    "pins": {
        "d7": [0, 10, False],
        "d8": [0, 0, False],
        "d9": [0, 0, False],
        "d10": [0, 0, False],
    },
    "gnd_float": False,
    "hub_guard": False,
    "force_overwrite": False,
    "cooldown_until": 0.0,
    "up": "---",
    "ok_count": 0,
    "bulk_count": 0,
    "unlock_count": 0,
    "last_flash_s": 0.0,
    "flash_history": [],
    "page_cur": 0,
    "page_total": 0,
    "wait_lift": False,
    "retry_after": 0.0,
    "stamp": 0.0,
    "headline": "Ready to Flash Label",
    "subline": "Seat jig on any tag — auto-unlocks & flashes Callisto (15s auto-rearm)",
    "last_result": "",
    "log": [],
    "sound_enabled": True,
    "hub_running": False,
    "hub_mode": "wired",    # wired | wifi | dedicated
    "hub_port": "",
    "hub_shared": False,
    "hub_wifi_host": os.environ.get("UU340_HUB_WIFI_HOST", "uu340.local"),
    "hub_url": f"http://127.0.0.1:{HUB_HTTP_PORT}/",
    "fleet_public_url": FLEET_PUBLIC_URL,
    "wifi": {
        "sta": "-",
        "ap": "192.168.4.1",
        "ssid": "-",
        "mdns": "uu340.local",
        "hub": False,
        "tcp": False,
    },
    "wifi_msg": "",
    "hub_pins": {
        "pwr": False,
        "gnd": False,
        "rx": False,
        "tx": False,
        "pong": False,
        "d5_mv": 0,
        "d6_hi": 0,
        "d6_tot": 10,
        "rtt_ms": 0,
        "tags": 0,
        "ok_count": 0,
        "source": "none",
        "headline": "Waiting for Galileo Hub",
        "subline": "Seat your Hub tag on the jig (B6 GND · A2 D5 · A3 D6)",
    },
    "diag": None,
    "live_8pin": True,
    "xiao_fw_outdated": False,
    "xiao_fw_busy": False,
    "xiao_fw_status": "",
    "bridge_status": "Built into your current XIAO (USB + Wi-Fi + Phone Studio!)",
    "bridge_busy": False,
}

session_verified: dict[str, set[int]] = {}
hub_proc: subprocess.Popen | None = None
hub_lock = threading.Lock()
want_bridge_handoff = threading.Event()
flasher_released = threading.Event()
flasher_released.set()
pending_wifi_cmd: list[tuple[str, str]] = []
pending_wifi_lock = threading.Lock()
want_xiao_update = threading.Event()
want_diag = threading.Event()
diag_done = threading.Event()
last_hub_ok_count = 0
pong_lock_streak = 0
hub_grace_until = 0.0
hub_hb_fail_streak = 0
post_flash_epd_quiet_until = 0.0


def chime(name: str) -> None:
    audio.chime(name)


def add_log(msg: str) -> None:
    ts = time.strftime("%H:%M:%S")
    with state_lock:
        state["log"].insert(0, f"[{ts}] {msg}")
        del state["log"][120:]
    print(f"[{ts}] {msg}", flush=True)


# ── Persistent Batch Inventory & Custom Styles ─────────────────────────────

def _clean_item(raw: dict[str, Any]) -> dict[str, Any]:
    tid = re.sub(r"[^0-9A-Fa-f]", "", str(raw.get("tag_id") or "")).upper()[:4]
    return {
        "id": str(raw.get("id") or uuid.uuid4().hex[:8]),
        "code": str(raw.get("code") or "").strip()[:8],
        "title": str(raw.get("title") or "").strip()[:48],
        "items": str(raw.get("items") or "").strip()[:300],
        "cabinet": str(raw.get("cabinet") or "").strip()[:32],
        "icon": str(raw.get("icon") or "").strip()[:16],
        "tag_id": tid,
    }


def load_batch_data() -> dict[str, Any]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with batch_lock:
        if BATCH_FILE.is_file():
            try:
                data = json.loads(BATCH_FILE.read_text("utf-8"))
                style = lr.merge_style(data.get("style"))
                items = [_clean_item(x) for x in (data.get("items") or []) if isinstance(x, dict)]
                return {"style": style, "items": items}
            except Exception:
                pass
        default = {"style": dict(lr.DEFAULT_STYLE), "items": [dict(x) for x in SAMPLE_TOOLBOX_ITEMS[:4]]}
        BATCH_FILE.write_text(json.dumps(default, indent=2), "utf-8")
        return default


def save_batch_data(style: dict[str, Any] | None = None, items: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    cur = load_batch_data()
    if style is not None:
        cur["style"] = lr.merge_style(style)
    if items is not None:
        cur["items"] = [_clean_item(x) for x in items if isinstance(x, dict)]
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with batch_lock:
        BATCH_FILE.write_text(json.dumps(cur, indent=2), "utf-8")
    return cur


def load_saved_styles() -> dict[str, dict[str, Any]]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if STYLES_FILE.is_file():
        try:
            raw = json.loads(STYLES_FILE.read_text("utf-8"))
            if isinstance(raw, dict):
                return {str(k): lr.merge_style(v) for k, v in raw.items() if isinstance(v, dict)}
        except Exception:
            pass
    return {}


def save_named_style(name: str, style: dict[str, Any]) -> dict[str, dict[str, Any]]:
    clean_name = name.strip()[:32]
    if not clean_name:
        raise ValueError("Style name required")
    styles = load_saved_styles()
    st = lr.merge_style(style)
    st["name"] = clean_name
    styles[clean_name] = st
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    STYLES_FILE.write_text(json.dumps(styles, indent=2), "utf-8")
    return styles


def delete_named_style(name: str) -> dict[str, dict[str, Any]]:
    styles = load_saved_styles()
    styles.pop(name, None)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    STYLES_FILE.write_text(json.dumps(styles, indent=2), "utf-8")
    return styles


# ── ShelfKit-Server HTTP Bridge Helpers ────────────────────────────────────

def _sk_request(path: str, payload: dict | None = None, timeout: float = 2.0) -> dict[str, Any]:
    url = f"http://127.0.0.1:{HUB_HTTP_PORT}{path}"
    if payload is None:
        req = urllib.request.Request(url, method="GET")
    else:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_fleet_summary() -> dict[str, Any]:
    """Fetch normalized live tag fleet & queue status from ShelfKit-Server."""
    if not state.get("hub_running"):
        return {"hub_running": False, "hub_ok": False, "tags": [], "queue": []}
    try:
        sk = _sk_request("/api/state", timeout=1.0)
    except Exception as exc:
        return {"hub_running": True, "hub_ok": False, "error": str(exc), "tags": [], "queue": []}

    panes = sk.get("panes") or []
    if isinstance(panes, dict):
        hub_p = panes.get("hub") or next(iter(panes.values()), {})
    else:
        hub_p = next((x for x in panes if isinstance(x, dict) and x.get("key") == "hub"), panes[0] if panes else {})
    hb = hub_p.get("heartbeat") or {}
    hub_ok = bool(hub_p.get("open")) and hb.get("state") == "ok"

    queue_list = sk.get("queue") or []
    q_by_hex: dict[str, dict[str, Any]] = {}
    for job in queue_list:
        hx = str(job.get("hex") or "").upper()
        if not hx and isinstance(job.get("addr"), int):
            hx = f"{job['addr']:04X}"
        if hx:
            # Prefer running > pending > latest
            prev = q_by_hex.get(hx)
            if prev is None or job.get("state") == "running" or (prev.get("state") != "running" and job.get("state") == "pending"):
                q_by_hex[hx] = job

    raw_tags = sk.get("tags") or sk.get("fleet") or []
    if isinstance(raw_tags, dict):
        raw_tags = list(raw_tags.values())
    tags = []
    for t in raw_tags:
        if not isinstance(t, dict):
            continue
        hx = str(t.get("hex") or t.get("id") or "").upper()
        if not hx:
            continue
        qj = q_by_hex.get(hx)
        vdd = t.get("vdd")
        if vdd is None:
            vdd = t.get("voltage")
        tags.append({
            "hex": hx,
            "alias": t.get("alias") or "",
            "notes": t.get("notes") or "",
            "online": bool(t.get("online") or (t.get("state") == "online")),
            "state": t.get("state") or "",
            "age_s": t.get("age_s"),
            "seen_at": t.get("seen_at") or t.get("last_seen") or 0,
            "vdd": vdd,
            "rssi": t.get("rssi"),
            "display": t.get("display") or "vusion-2.2-bwr",
            "queue_state": qj.get("state") if qj else "",
            "queue_label": qj.get("label") if qj else "",
            "queue_error": qj.get("error") if qj else "",
        })
    tags.sort(key=lambda x: (not x["online"], -(x["seen_at"] or 0), x["hex"]))
    return {
        "hub_running": True,
        "hub_ok": hub_ok,
        "rtt_ms": int(hb.get("ms") or 0),
        "tags": tags,
        "queue": queue_list[:40],
    }


def push_batch_labels(items: list[dict[str, Any]], style: dict[str, Any], sync_aliases: bool = True) -> dict[str, Any]:
    if not probe_hub_http():
        return {"ok": False, "error": "Hub Server is stopped. Click 'Start Hub (US 915 MHz)' first so labels can be queued wirelessly."}
    RENDER_DIR.mkdir(parents=True, exist_ok=True)
    merged_style = lr.merge_style(style)
    results = []
    queued = 0
    skipped = 0
    errors = 0

    for raw in items:
        item = _clean_item(raw)
        tid = item["tag_id"]
        if len(tid) != 4:
            skipped += 1
            results.append({"id": item["id"], "tag_id": tid, "ok": False, "status": "unassigned"})
            continue
        try:
            png_bytes = lr.render_png_bytes(item, merged_style)
            safe_code = re.sub(r"[^A-Za-z0-9_-]", "", item["code"] or item["id"])[:16] or "lbl"
            out_path = RENDER_DIR / f"batch_{tid}_{safe_code}_{int(time.time()*1000)}.png"
            out_path.write_bytes(png_bytes)

            # Prune older rendered copies for this tag (keep latest 3)
            old_files = sorted(RENDER_DIR.glob(f"batch_{tid}_*.png"), key=lambda x: x.stat().st_mtime, reverse=True)
            for old in old_files[3:]:
                old.unlink(missing_ok=True)

            if sync_aliases:
                alias = f"{item['code']} · {item['title']}" if item["code"] else item["title"]
                notes = " | ".join(x for x in (item["cabinet"], item["items"]) if x)
                try:
                    _sk_request(f"/api/tags/{tid}", {"alias": alias[:40], "notes": notes[:200]}, timeout=2.0)
                except Exception:
                    pass

            lbl = f"{item['code']} {item['title']}".strip() or f"Label {tid}"
            resp = _sk_request(
                f"/api/tags/{tid}/image",
                {"path": str(out_path), "label": lbl[:48], "fit": "stretch", "dither": "threshold", "source": "batch-studio"},
                timeout=3.0,
            )
            res_obj = resp.get("result") or resp
            if res_obj.get("ok"):
                queued += 1
                results.append({"id": item["id"], "tag_id": tid, "ok": True, "status": "queued"})
            else:
                errors += 1
                results.append({"id": item["id"], "tag_id": tid, "ok": False, "status": "error", "error": res_obj.get("error") or "queue failed"})
        except Exception as exc:
            errors += 1
            results.append({"id": item["id"], "tag_id": tid, "ok": False, "status": "error", "error": str(exc)})

    if queued:
        chime("Glass")
        add_log(f"Batch queued {queued} custom label(s) to ShelfKit-Server ({skipped} unassigned, {errors} errors)")
    return {"ok": errors == 0 and queued > 0, "queued": queued, "skipped": skipped, "errors": errors, "results": results}


# ── XIAO Firmware Update & Hub Pin Polling ─────────────────────────────────

def update_xiao_firmware_worker() -> None:
    try:
        with state_lock:
            state["xiao_fw_busy"] = True
            state["xiao_fw_status"] = "Releasing port & preparing XIAO update…"
            port = state.get("flasher_port") or detect_flasher_port()
        if state.get("hub_shared"):
            stop_hub_server()
        want_xiao_update.set()
        want_bridge_handoff.set()
        flasher_released.wait(timeout=3.0)
        time.sleep(0.25)

        bdir = FW_DIR / "xiao_build"
        bins = [
            ("0x0", bdir / "XiaoAxsdb.ino.bootloader.bin"),
            ("0x8000", bdir / "XiaoAxsdb.ino.partitions.bin"),
            ("0xe000", bdir / "boot_app0.bin"),
            ("0x10000", bdir / "XiaoAxsdb.ino.bin"),
        ]
        if not all(fp.is_file() for _, fp in bins):
            raise RuntimeError("Prebuilt xiao_build binaries missing")

        with state_lock:
            state["xiao_fw_status"] = f"Flashing XiaoAxsdb v1.2.0-93 to {port} (~10 s)…"
        cmd = [
            sys.executable, "-m", "esptool",
            "--chip", "esp32s3", "--port", port, "--baud", "921600",
            "--before", "default_reset", "--after", "hard_reset",
            "write_flash", "-z", "--flash_mode", "dio", "--flash_freq", "80m", "--flash_size", "8MB",
        ]
        for off, fp in bins:
            cmd.extend([off, str(fp)])
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        if res.returncode != 0:
            cli = shutil.which("arduino-cli") or ("/opt/homebrew/bin/arduino-cli" if Path("/opt/homebrew/bin/arduino-cli").exists() else None)
            if cli:
                res2 = subprocess.run(
                    [cli, "upload", "-p", port, "--fqbn", "esp32:esp32:XIAO_ESP32S3", "--input-dir", str(bdir)],
                    capture_output=True, text=True, timeout=90,
                )
                if res2.returncode != 0:
                    raise RuntimeError((res2.stderr or res2.stdout).strip().splitlines()[-1])
            else:
                raise RuntimeError((res.stderr or res.stdout).strip().splitlines()[-1])

        with state_lock:
            state["xiao_fw_status"] = "XIAO updated to v1.2.0-93!"
            state["xiao_fw_outdated"] = False
        add_log(f"Updated XIAO firmware on {port} to v1.2.0-93")
        chime("Hero")
    except Exception as exc:
        with state_lock:
            state["xiao_fw_status"] = f"Update failed: {exc}"
        add_log(f"XIAO update error: {exc}")
    finally:
        want_xiao_update.clear()
        want_bridge_handoff.clear()
        with state_lock:
            state["xiao_fw_busy"] = False


def apply_hub_pins(pwr: bool, gnd: bool, rx: bool, tx: bool, pong: bool,
                   d5_mv: int, d6_hi: int, d6_tot: int, rtt_ms: int, tags: int, source: str) -> None:
    global last_hub_ok_count, pong_lock_streak
    # Only trust noise-free digital signals: D6 (A3) INPUT_PULLDOWN HIGH and bidirectional UART PONG.
    # (ESP32-S3 ADC on D5 floats during conversion and picks up 500-950 mV 60 Hz hum on 2-prong USB chargers.)
    real_tx = bool(pong or (tx and (source != "wifi" or d6_hi >= 8)))
    real_rx = bool(pong)
    real_pwr = bool(pong or real_tx)
    real_gnd = bool(pong or real_tx)
    n_ok = int(real_pwr) + int(real_gnd) + int(real_rx) + int(real_tx)
    if pong:
        hl = f"Galileo Hub Locked · PONG {rtt_ms} ms" if rtt_ms else "Galileo Hub Locked · Ready"
        sub = f"{tags} label(s) heard · Ready to push images"
        pong_lock_streak = min(pong_lock_streak + 1, 10)
    else:
        pong_lock_streak = 0
        if real_tx:
            hl = "Hub Signal Detected (A3 HIGH)"
            sub = "Power, GND & A3 are good — check Blue D5 → A2 for PONG lock"
        else:
            hl = "Waiting for Galileo Hub"
            sub = "Seat your Hub tag on the jig (B6 GND · A2 D5 · A3 D6) — status updates live"
    if pong and last_hub_ok_count < 4:
        chime("Glass")
    elif real_tx and not pong and last_hub_ok_count < 3:
        chime("Pop")
    # Hands-free auto-connect only after 2 consecutive solid PONG checks (~1.5 s)
    if pong and source in ("wifi", "usb") and pong_lock_streak >= 2:
        with state_lock:
            already_up = state["hub_running"]
            in_flash = (state["mode"] != "idle")
            auto_wifi = state.get("hub_wifi_host") or "uu340.local"
        if not already_up and not in_flash:
            threading.Thread(
                target=start_hub_server,
                args=("auto", "", auto_wifi),
                daemon=True,
            ).start()
    last_hub_ok_count = 4 if pong else (3 if real_tx else 0)
    with state_lock:
        state["hub_pins"] = {
            "pwr": real_pwr, "gnd": real_gnd, "rx": real_rx, "tx": real_tx, "pong": bool(pong),
            "d5_mv": d5_mv, "d6_hi": d6_hi, "d6_tot": d6_tot, "rtt_ms": rtt_ms,
            "tags": tags, "ok_count": n_ok, "source": source,
            "headline": hl, "subline": sub,
        }


def poll_remote_hub_pins() -> None:
    global hub_hb_fail_streak
    with state_lock:
        hub_run = state["hub_running"]
        hub_mode = state["hub_mode"]
        wifi_host = state["hub_wifi_host"] or "uu340.local"
    server_tags = 0
    hb_state = None
    if hub_run:
        try:
            sk = _sk_request("/api/state", timeout=0.6)
            panes = sk.get("panes") or []
            if isinstance(panes, dict):
                hub_p = panes.get("hub") or next(iter(panes.values()), {})
            else:
                hub_p = next((x for x in panes if isinstance(x, dict) and x.get("key") == "hub"), panes[0] if panes else {})
            is_open = bool(hub_p.get("open"))
            hb = hub_p.get("heartbeat") or {}
            hb_state = hb.get("state")
            hb_ok = (hb_state == "ok")
            rtt = int(hb.get("ms") or 0)
            server_tags = len(sk.get("tags") or sk.get("fleet") or [])
            ok = is_open and hb_ok
            if ok:
                hub_hb_fail_streak = 0
                apply_hub_pins(True, True, True, True, True, 3300, 10, 10, rtt, server_tags, "server")
                if hub_mode == "wifi":
                    with state_lock:
                        state["wifi"]["online"] = True
                return
            if hub_mode == "wifi" and hb_state == "fail":
                # Do NOT drop the Hub during its 18-second 2.2" BWR screen refresh!
                if time.time() < hub_grace_until:
                    apply_hub_pins(True, True, True, True, True, 3300, 10, 10, rtt, server_tags, "server")
                    return
                hub_hb_fail_streak += 1
                if hub_hb_fail_streak < 4:
                    return
                hub_hb_fail_streak = 0
                # Contact genuinely lost: release TCP :3400 so live pin probing resumes immediately
                add_log("Hub contact lost — returning to live pin monitor")
                stop_hub_server()
                hub_run = False
            elif hub_mode != "wifi":
                apply_hub_pins(False, False, False, False, False, 0, 0, 10, rtt, server_tags, "server")
                return
        except Exception:
            pass
    if hub_mode == "wifi" or state.get("adapter") == "offline":
        with state_lock:
            cached_ip = state["wifi"].get("sta", "")
        seen = []
        # Prefer direct IPv4 first to avoid macOS mDNS (.local) 5-second stalls!
        for host in (
            cached_ip if (cached_ip and cached_ip != "-") else "",
            wifi_host,
            "uu340.local",
        ):
            if host and host not in seen:
                seen.append(host)
        for host in seen:
            try:
                with urllib.request.urlopen(f"http://{host}/api/status", timeout=0.8) as r:
                    st = json.loads(r.read().decode())
                hp = st.get("hubPins") or {}
                with state_lock:
                    state["wifi"]["online"] = True
                    if st.get("staIp"):
                        state["wifi"]["sta"] = st["staIp"]
                    if st.get("wifiSsid"):
                        state["wifi"]["ssid"] = st["wifiSsid"]
                    if st.get("apIp"):
                        state["wifi"]["ap"] = st["apIp"]
                    state["wifi"]["hub"] = bool(st.get("hubOnline"))
                    state["wifi"]["mode"] = st.get("mode", "")
                if hub_run and st.get("mode") == "tcp-bridge":
                    # Server just opened TCP :3400 and is checking first heartbeat
                    if hb_state in (None, "checking"):
                        return
                    apply_hub_pins(False, False, False, False, False, 0, 0, 10, 0, server_tags, "server")
                else:
                    apply_hub_pins(
                        bool(hp.get("pwr")), bool(hp.get("gnd")), bool(hp.get("rx")), bool(hp.get("tx")),
                        bool(hp.get("pong")), int(hp.get("d5Mv", 0)), int(hp.get("d6Hi", 0)), 10,
                        int(hp.get("rttMs", 0)), max(server_tags, len(st.get("tags") or [])), "wifi",
                    )
                return
            except Exception:
                pass
        with state_lock:
            state["wifi"]["online"] = False
        if hub_run:
            apply_hub_pins(False, False, False, False, False, 0, 0, 10, 0, server_tags, "server")


def query_xiao_hub(tr: SerialTransport) -> None:
    try:
        g = tr._command("G")
        mg = PAT_G.search(g)
        if mg:
            pwr, gnd, rx, tx, pong, d5, d6h, d6t, rtt, age, tags = map(int, mg.groups())
            apply_hub_pins(bool(pwr), bool(gnd), bool(rx), bool(tx), bool(pong), d5, d6h, d6t, rtt, tags, "usb")
    except OSError:
        raise
    except Exception:
        pass


def find_shelfkit_server() -> tuple[Path | None, Path | None]:
    for root in (APP_DIR / "ShelfKit", APP_DIR.parent / "ShelfKit"):
        srv = root / "ShelfKit-Server" / "shelfkit-server.py"
        if srv.is_file():
            env_py = os.environ.get("SHELFKIT_PY")
            if env_py and Path(env_py).is_file():
                return srv, Path(env_py)
            return srv, Path(sys.executable)
    return None, None


def list_serial_ports() -> list[dict]:
    out = []
    flasher = state.get("flasher_port", "")
    for info in sorted(list_ports.comports(), key=lambda x: x.device):
        if "Bluetooth" in info.device or "debug-console" in info.device:
            continue
        out.append({
            "device": info.device,
            "desc": info.description or info.device,
            "is_flasher": info.device == flasher,
        })
    return out


def probe_hub_http() -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{HUB_HTTP_PORT}/api/state", timeout=0.6) as r:
            return r.status == 200
    except Exception:
        return False


def reengage_hub_bridge() -> tuple[bool, str]:
    """Ensure ShelfKit-Server hub pane is open on target port + US 915 MHz + bridge active."""
    if not probe_hub_http():
        return False, "ShelfKit-Server is not running"
    try:
        target = state.get("hub_port") or ""
        if target:
            try:
                _sk_request("/api/pane/hub/port", {"port": target, "baud": 115200}, timeout=2.0)
            except Exception:
                pass
            try:
                _sk_request("/api/pane/hub/open", {"port": target, "baud": 115200}, timeout=2.5)
            except Exception:
                pass
        _sk_request("/api/prefs", {"hub_band": "us"}, timeout=2.0)
        try:
            _sk_request("/api/pane/hub/radio", {"band": "us", "profile": 0}, timeout=2.0)
        except Exception:
            pass
        if state.get("hub_shared"):
            _sk_request("/api/pane/hub/send", {"text": "U 115200", "eol": "lf"}, timeout=2.0)
            time.sleep(0.25)
        _sk_request("/api/pane/hub/send", {"text": "F10", "eol": "lf"}, timeout=2.0)
        _sk_request("/api/pane/hub/send", {"text": "P", "eol": "lf"}, timeout=2.0)
        add_log(f"Re-engaged Hub ({target or 'hub'}) + US 915 MHz (F10)")
        return True, f"Bridge re-engaged ({target or 'hub'} · US 915 MHz)"
    except Exception as exc:
        return False, f"Bridge re-engage error: {exc}"


def configure_hub_us_band() -> None:
    for _ in range(25):
        if probe_hub_http():
            target = state.get("hub_port") or ""
            if target:
                # Only re-bind if ShelfKit-Server isn't already open on the exact target port
                already_bound = False
                try:
                    sk = _sk_request("/api/state", timeout=1.5)
                    panes = sk.get("panes") or []
                    hub_p = panes.get("hub") if isinstance(panes, dict) else next(
                        (x for x in panes if isinstance(x, dict) and x.get("key") == "hub"), {}
                    )
                    already_bound = bool(hub_p.get("open")) and (hub_p.get("port") == target)
                except Exception:
                    pass
                if not already_bound:
                    try:
                        _sk_request("/api/pane/hub/close", {}, timeout=2.0)
                    except Exception:
                        pass
                    try:
                        _sk_request("/api/pane/hub/port", {"port": target, "baud": 115200}, timeout=4.0)
                    except Exception:
                        pass
                    try:
                        _sk_request("/api/pane/hub/open", {"port": target, "baud": 115200}, timeout=8.0)
                        add_log(f"Bound ShelfKit-Server hub pane -> {target}")
                    except Exception as exc:
                        if "409" not in str(exc):
                            add_log(f"Hub port bind note ({target}): {exc}")
            try:
                _sk_request("/api/prefs", {"hub_band": "us"}, timeout=2.0)
                _sk_request("/api/pane/hub/radio", {"band": "us", "profile": 0}, timeout=2.0)
                add_log("Configured ShelfKit-Server radio band -> US 915 MHz")
            except Exception as exc:
                add_log(f"US band auto-config note: {exc}")
            try:
                hub_title = "UU340 HUB+FLASHER" if state.get("hub_shared") or state.get("hub_mode") == "wired" else "UU340 HUB"
                _sk_request("/api/hub-display", {
                    "enabled": True,
                    "panel": "2.2",
                    "title": hub_title,
                    "stats": True,
                    "show_alias": True,
                }, timeout=2.0)
                global hub_grace_until, hub_hb_fail_streak
                hub_grace_until = time.time() + 35.0
                hub_hb_fail_streak = 0
                add_log(f"Enabled 2.2\" Hub screen -> '{hub_title}'")
            except Exception as exc:
                add_log(f"Hub display auto-config note: {exc}")
            if state.get("hub_shared"):
                time.sleep(0.9)
                reengage_hub_bridge()
            with state_lock:
                state["hub_running"] = True
            return
        time.sleep(0.3)


def start_hub_server(conn_mode: str, port: str, wifi_host: str) -> tuple[bool, str]:
    global hub_proc
    with hub_lock:
        if hub_proc is not None and hub_proc.poll() is None:
            with state_lock:
                state["hub_running"] = True
            return True, "Hub server already running"
        srv, py = find_shelfkit_server()
        if not srv or not py:
            return False, "ShelfKit-Server folder not found next to UU340-Studio"

        shared = False
        target_port = ""
        # Prefer Wi-Fi over macOS USB-CDC whenever XIAO is online on Wi-Fi
        # (avoids macOS DTR/RTS reset & USB-CDC U+ kernel locks)
        if conn_mode in ("auto", "", None):
            with state_lock:
                usb_ready = (state.get("adapter") == "online")
                wifi_ready = bool(state["wifi"].get("online"))
            conn_mode = "wifi" if wifi_ready else ("wired" if usb_ready else "wifi")
        if conn_mode == "wifi":
            host = (wifi_host or state.get("hub_wifi_host") or "uu340.local").strip()
            with state_lock:
                cached_ip = state["wifi"].get("sta", "")
            # Bypass macOS .local mDNS lag when we already have the XIAO's live IPv4
            if host in ("uu340.local", "uu340.local:3400") and cached_ip and cached_ip != "-":
                host = cached_ip
            if ":" not in host:
                host = f"{host}:3400"
            target_port = f"socket://{host}"
            with state_lock:
                state["hub_wifi_host"] = host.split(":")[0]
        elif conn_mode == "wired" or port == "__SHARED__" or port == state.get("flasher_port"):
            shared = True
            target_port = state.get("flasher_port") or detect_flasher_port()
            if not target_port or not Path(target_port).exists():
                with state_lock:
                    cached_ip = state["wifi"].get("sta", "")
                if cached_ip and cached_ip != "-":
                    conn_mode = "wifi"
                    shared = False
                    target_port = f"socket://{cached_ip}:3400"
                    with state_lock:
                        state["hub_wifi_host"] = cached_ip
                else:
                    return False, "No XIAO found on USB or Wi-Fi"
            if shared:
                with state_lock:
                    state["mode"] = "idle"
                    state["armed"] = False
                    state["stage"] = "idle"
                    state["headline"] = "Wired Hub Bridge Active"
                    state["subline"] = "XIAO is bridging Galileo over USB · Stop Hub before flashing tags"
                want_bridge_handoff.set()
                flasher_released.wait(timeout=3.0)
                time.sleep(0.15)
        else:
            target_port = port

        hub_title = "UU340 HUB+FLASHER" if (shared or conn_mode == "wired") else "UU340 HUB"
        cmd = [
            str(py), str(srv), "--no-browser", "--host", "0.0.0.0", "--port", str(HUB_HTTP_PORT),
            "--hub-display", "--hub-display-title", hub_title,
        ]
        if SHELFKIT_DB:
            Path(SHELFKIT_DB).parent.mkdir(parents=True, exist_ok=True)
            cmd.extend(["--db", SHELFKIT_DB])
        if target_port:
            cmd.append(f"hub={target_port}")
        hub_proc = subprocess.Popen(cmd, cwd=str(srv.parent.parent), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with state_lock:
            state["hub_mode"] = conn_mode
            state["hub_port"] = target_port
            state["hub_shared"] = shared
            state["hub_running"] = True
        label = "Wireless Wi-Fi" if conn_mode == "wifi" else ("Wired USB (Same XIAO)" if shared else "Dedicated USB")
        add_log(f"Started ShelfKit-Server on :{HUB_HTTP_PORT} ({label} -> {target_port})")
        threading.Thread(target=configure_hub_us_band, daemon=True).start()
        return True, "Started"


def stop_hub_server() -> tuple[bool, str]:
    global hub_proc
    with hub_lock:
        if hub_proc is not None and hub_proc.poll() is None:
            # Close serial/socket panes cleanly first so macOS USB-CDC never wedges in U+!
            try:
                _sk_request("/api/pane/hub/close", {}, timeout=1.5)
                time.sleep(0.15)
            except Exception:
                pass
            hub_proc.terminate()
            try:
                hub_proc.wait(timeout=3.0)
            except Exception:
                hub_proc.kill()
        hub_proc = None
        with state_lock:
            state["hub_running"] = False
            state["hub_shared"] = False
            state["hub_port"] = ""
        want_bridge_handoff.clear()
        add_log("Stopped ShelfKit-Server")
        return True, "Stopped"


def flash_bridge_worker(port: str, fqbn: str) -> None:
    try:
        with state_lock:
            state["bridge_busy"] = True
            state["bridge_status"] = f"Flashing bridge to {port}…"
        cli = shutil.which("arduino-cli") or ("/opt/homebrew/bin/arduino-cli" if Path("/opt/homebrew/bin/arduino-cli").exists() else None)
        if not cli:
            raise RuntimeError("arduino-cli not found on PATH")
        prebuilt = APP_DIR.parent / "GalileoBridge" / "build"
        sketch = FW_DIR / "GalileoBridge" / "GalileoBridge.ino"
        if not sketch.is_file():
            sketch = FW_DIR / "GalileoBridge.ino"
        if fqbn == "esp32:esp32:XIAO_ESP32S3" and (prebuilt / "GalileoBridge.ino.bin").is_file():
            cmd = [cli, "upload", "-p", port, "--fqbn", fqbn, "--input-dir", str(prebuilt)]
        else:
            bdir = APP_DIR / "build_bridge"
            bdir.mkdir(exist_ok=True)
            subprocess.run([cli, "compile", "--fqbn", fqbn, "--output-dir", str(bdir), str(sketch)], check=True, capture_output=True, text=True)
            cmd = [cli, "upload", "-p", port, "--fqbn", fqbn, "--input-dir", str(bdir)]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if res.returncode != 0:
            raise RuntimeError((res.stderr or res.stdout).strip().splitlines()[-1])
        with state_lock:
            state["bridge_status"] = f"Bridge flashed cleanly to {port}!"
            state["hub_port"] = port
        add_log(f"GalileoBridge flashed to {port}")
        chime("Hero")
    except Exception as exc:
        with state_lock:
            state["bridge_status"] = f"Bridge flash failed: {exc}"
        add_log(f"Bridge flash error: {exc}")
    finally:
        with state_lock:
            state["bridge_busy"] = False


# ── AXSDB Flasher + Bulk Unlock Engine ─────────────────────────────────────

def drain_serial(tr: SerialTransport, wait_s: float = 0.03) -> None:
    """Drain any stale unread telemetry/reply bytes from USB-CDC to prevent 1-off framing desync."""
    try:
        if wait_s > 0:
            time.sleep(wait_s)
        tr._serial.reset_input_buffer()
    except Exception:
        pass


def atomic_sync_and_unlock(tr: SerialTransport, client: AxdbgClient, key: bytes = b"\xFF" * 8):
    drain_serial(tr, 0.02)
    c_hex = tr._command("C")
    try:
        st_pre = bytes.fromhex(c_hex)
    except ValueError:
        # Stale telemetry line (e.g. 'D7=...') was queued in USB-CDC; drain & resync once
        drain_serial(tr, 0.06)
        c_hex = tr._command("C")
        st_pre = bytes.fromhex(c_hex)
    unlock = tr.exchange(bytes((p.OP_UNLOCK,)) + key, expected_replies=1, timeout_clocks=256)
    if list(unlock) != [0x01]:
        return False, st_pre, b""
    reply = tr.batch([
        (bytes((p.OP_GET_STATUS,)), 1, False, False),
        (bytes((p.OP_GET_VERSION_A,)), 1, False, False),
        (bytes((p.OP_GET_VERSION_B,)), 1, False, False),
        (bytes((p.OP_GET_VERSION_C,)), 1, False, False),
    ])
    if not (reply[0] & p.STATUS_DBGUNLOCK):
        return False, bytes((reply[0], st_pre[1])), b""
    chip_ver = bytes(reply[1:4])
    client._fast = True
    client._exchanges = True
    client._connected = True
    client._halted = False
    client.version = chip_ver
    return True, bytes((reply[0], st_pre[1])), chip_ver


def bulk_erase_0x54(tr: SerialTransport) -> None:
    tr.disconnect()
    time.sleep(0.02)
    tr._command("C")
    tr.send(bytes((p.OP_CFG_SET_BULK_ERASE,)))
    decoder = p.ReplyDecoder()
    deadline = time.time() + 15.0
    while time.time() < deadline:
        bits = tr.read(1024)
        vals = decoder.feed(bits)
        if vals:
            if vals[0] == 0x01:
                return
            raise DebugError(f"0x54 returned 0x{vals[0]:02x}")
    raise DebugError("0x54 erase timed out")


def load_hex_image(img_path: Path, require_bootloader: bool) -> bytes:
    sparse = parse_intel_hex(img_path.read_text())
    if require_bootloader:
        return full_image(sparse)
    if any(addr >= p.CALIBRATION_PAGE for addr in sparse):
        raise DebugError("image touches protected calibration page")
    return bytes(sparse.get(addr, 0xFF) for addr in range(p.CALIBRATION_PAGE))


def flash_target(tr: SerialTransport, client: AxdbgClient, target: str, fresh_erased: bool = False) -> tuple[str, float]:
    img_path = IMAGES[target]
    full_bytes = load_hex_image(img_path, require_bootloader=(target == "callisto"))
    pages = [pg for pg in range(0, len(full_bytes), p.FLASH_PAGE_SIZE)
             if full_bytes[pg:pg + p.FLASH_PAGE_SIZE] != b"\xFF" * p.FLASH_PAGE_SIZE]
    page_data = {pg: full_bytes[pg:pg + p.FLASH_PAGE_SIZE] for pg in pages}

    if fresh_erased:
        session_verified[target] = set()
    done_set = session_verified.setdefault(target, set())

    total = len(pages)
    t_start = time.time()
    total_words = 0
    last_tone = -1
    label = {
        "callisto": "Label (Callisto US 915)",
        "galileo": "Wireless Hub (Galileo 2.2\")",
        "galileo-combo": "Hub+Flasher Combo (Galileo 2.2\")",
        "unlocked": "Unlocked Screen Badge",
    }.get(target, target)

    with state_lock:
        state["page_total"] = total
        state["page_cur"] = len(done_set)

    for idx, page in enumerate(pages, 1):
        if page in done_set:
            with state_lock:
                state["page_cur"] = idx
            continue
        want = page_data[page]
        for attempt in range(3):
            try:
                with state_lock:
                    state["page_cur"] = idx
                    state["headline"] = f"Flashing {label} — {int(idx*100/total)}%"
                    state["subline"] = f"Page {idx} of {total} · Hold steady until Hero chime"
                if not (fresh_erased and attempt == 0):
                    head = client.read_memory("code", page, 16)
                    tail = client.read_memory("code", page + p.FLASH_PAGE_SIZE - 16, 16)
                    if head == want[:16] and tail == want[-16:]:
                        done_set.add(page)
                        break
                    if attempt > 0 or any(b != 0xFF for b in head) or any(b != 0xFF for b in tail):
                        client.erase_page(page)
                for off in range(0, p.FLASH_PAGE_SIZE, FLASH_WRITE_CHUNK):
                    chunk = want[off:off + FLASH_WRITE_CHUNK]
                    if any(b != 0xFF for b in chunk):
                        total_words += tr.flash_program(page + off, chunk)
                chk_h = client.read_memory("code", page, 16)
                chk_t = client.read_memory("code", page + p.FLASH_PAGE_SIZE - 16, 16)
                if chk_h != want[:16] or chk_t != want[-16:]:
                    raise DebugError(f"verify mismatch on 0x{page:04X}")
                done_set.add(page)
                # Escalating-pitch progress tone every step!
                step = min(audio.N_STEPS - 1, int(idx * audio.N_STEPS / total))
                if step > last_tone:
                    audio.progress_tone(step)
                    last_tone = step
                break
            except DebugError as exc:
                if attempt == 2:
                    raise
                add_log(f"Retry page 0x{page:04X} ({attempt+1}/2): {exc}")
                tr.disconnect()
                time.sleep(0.05)
                unlocked, _, _ = atomic_sync_and_unlock(tr, client)
                if not unlocked:
                    raise DebugError("contact slipped")
                client.halt()
        if idx % 6 == 0 or idx == total:
            add_log(f"{label}: {idx}/{total} pages ({time.time()-t_start:.1f}s)")

    session_verified.pop(target, None)
    client.reset_pulse()
    dt = time.time() - t_start
    return f"{label} ready! {total}/{total} pages in {dt:.1f}s ({total_words} words)", dt


def run_job(tr: SerialTransport, mode: str) -> None:
    global post_flash_epd_quiet_until
    client = AxdbgClient(tr, timeout=10.0)
    is_label = mode in ("flash-label", "bulk-callisto")
    is_unlock = mode in ("flash-unlock", "bulk-unlock")
    is_repeat = mode in ("bulk-callisto", "bulk-unlock")
    is_combo_hub = mode == "erase-and-flash-galileo-combo"
    target = "callisto" if is_label else ("unlocked" if is_unlock else ("galileo-combo" if is_combo_hub else "galileo"))
    fresh_erased = False
    t0 = time.time()
    try:
        with state_lock:
            state["stage"] = "running"
            state["armed"] = False
            state["wait_lift"] = False
            state["headline"] = "Connecting to tag…"
            state["subline"] = "Hold steady"
        add_log(f"Contact locked -> starting {mode}")
        audio.progress_tone(0)

        if is_unlock:
            with state_lock:
                state["page_cur"] = 1
                state["page_total"] = 8
                state["headline"] = "Unlocking Tag…"
                state["subline"] = "Hold steady"
            bulk_erase_0x54(tr)
            audio.progress_tone(6)
            tr.disconnect()
            time.sleep(0.05)
            unlocked2, _, _ = atomic_sync_and_unlock(tr, client)
            badge_note = "verified unlocked"
            if unlocked2 and IMAGES["unlocked"].is_file():
                client.halt()
                _, _ = flash_target(tr, client, "unlocked", fresh_erased=True)
                badge_note = "UNLOCKED screen flashed"
            elif not unlocked2:
                badge_note = "erased (pop battery once if needed)"
            audio.progress_tone(audio.N_STEPS - 1)
            dt = time.time() - t0
            res = f"Unlocked in {dt:.1f}s ({badge_note})"
            add_log(res)
            with state_lock:
                state["unlock_count"] += 1
                cnt = state["unlock_count"]
                state["last_flash_s"] = round(dt, 1)
                state["flash_history"].insert(0, {"ts": time.strftime("%H:%M:%S"), "kind": "Unlock", "dur": round(dt, 1), "note": badge_note})
                del state["flash_history"][30:]
                state["last_result"] = res
                state["stage"] = "done"
                if is_repeat:
                    state["wait_lift"] = True
                    state["headline"] = f"Tag #{cnt} Unlocked!"
                    state["subline"] = f"Lift jig & seat Tag #{cnt+1}"
                else:
                    state["mode"] = "idle"
                    state["wait_lift"] = False
                    state["headline"] = f"Tag Unlocked! ({dt:.1f}s)"
                    state["subline"] = "Lift jig — drawing UNLOCKED screen (~18 s)"
            post_flash_epd_quiet_until = time.time() + 26.0
            chime("Hero")
            return

        unlocked, _, _ = atomic_sync_and_unlock(tr, client)
        if not unlocked:
            with state_lock:
                state["headline"] = "Unlocking stock tag (0x54)…"
                state["subline"] = "Erasing stock firmware (~2 s) · Hold steady"
            add_log("Locked stock tag -> sending 0x54 bulk unlock-erase")
            bulk_erase_0x54(tr)
            audio.progress_tone(3)
            tr.disconnect()
            time.sleep(0.05)
            unlocked2, _, _ = atomic_sync_and_unlock(tr, client)
            if not unlocked2:
                raise DebugError("erased — briefly pop & re-insert battery, then re-seat")
            fresh_erased = True
        client.halt()
        res, dt = flash_target(tr, client, target, fresh_erased=fresh_erased)
        add_log(res)
        with state_lock:
            state["last_result"] = res
            state["last_flash_s"] = round(dt, 1)
            state["page_cur"] = state["page_total"]
            if is_label:
                state["bulk_count"] += 1
                cnt = state["bulk_count"]
                state["flash_history"].insert(0, {"ts": time.strftime("%H:%M:%S"), "kind": f"Label #{cnt}", "dur": round(dt, 1), "note": "Callisto US 915"})
                del state["flash_history"][30:]
                state["stage"] = "done"
                if is_repeat:
                    state["wait_lift"] = True
                    state["cooldown_until"] = 0.0
                    state["headline"] = f"Label #{cnt} Done! ({dt:.1f}s)"
                    state["subline"] = f"Lift jig & seat Label #{cnt+1}"
                else:
                    state["wait_lift"] = True
                    state["cooldown_until"] = time.time() + 15.0
                    state["headline"] = f"Label Flashed! ({dt:.1f}s)"
                    state["subline"] = "Lift jig — auto-rearms in 15 s"
            else:
                state["flash_history"].insert(0, {"ts": time.strftime("%H:%M:%S"), "kind": "Hub", "dur": round(dt, 1), "note": "Galileo 915"})
                del state["flash_history"][30:]
                state["stage"] = "done"
                state["mode"] = "idle"
                state["armed"] = False
                state["cooldown_until"] = 0.0
                state["headline"] = f"Hub Flashed! ({dt:.1f}s)"
                state["subline"] = "Drawing 2.2\" Hub screen (~18 s) — auto-paused so Hub can run"
        post_flash_epd_quiet_until = time.time() + 26.0
        chime("Hero")
    except (LockedError, DebugError, Exception) as exc:
        add_log(f"Paused ({exc})")
        chime("Basso")
        with state_lock:
            saved = len(session_verified.get(target, ()))
            state["stage"] = "armed"
            state["armed"] = True
            state["wait_lift"] = False
            state["retry_after"] = time.time() + 0.55
            state["headline"] = "Slipped — Hold steady to resume…"
            state["subline"] = f"{saved} pages saved · auto-resumes on solid contact ({exc})"
            state["last_result"] = str(exc)
    finally:
        try:
            client.disconnect()
        except Exception:
            pass
        drain_serial(tr, 0.04)


def detect_flasher_port() -> str:
    if DEFAULT_FLASHER_PORT and Path(DEFAULT_FLASHER_PORT).exists():
        return DEFAULT_FLASHER_PORT
    busy_hub = state.get("hub_port") if state.get("hub_running") else ""
    for info in list_ports.comports():
        desc = (info.description or "").lower()
        mfr = (info.manufacturer or "").lower()
        is_esp = (info.vid == 0x303A) or ("espressif" in mfr) or ("xiao" in desc) or ("jtag/serial" in desc)
        if is_esp and info.device != busy_hub:
            return info.device
    # No USB XIAO attached — fall back to wireless AXSDB Flasher over Wi-Fi (TCP :3401)
    with state_lock:
        cached_ip = state["wifi"].get("sta", "")
        wifi_host = state.get("hub_wifi_host") or ""
    seen = []
    for host in (
        cached_ip if (cached_ip and cached_ip != "-") else "",
        wifi_host if (wifi_host and wifi_host != "-") else "",
        "uu340.local",
    ):
        if host and host not in seen:
            seen.append(host)
    for host in seen:
        try:
            with socket.create_connection((host, 3401), timeout=0.35):
                return f"socket://{host}:3401"
        except Exception:
            pass
    return ""


def query_xiao_wifi(tr: SerialTransport) -> None:
    try:
        w = tr._command("W")
        mw = PAT_W.search(w)
        if mw:
            sta, ap, ssid, mdns, hub, tcp = mw.groups()
            with state_lock:
                state["wifi"] = {
                    "sta": sta, "ap": ap, "ssid": ssid, "mdns": mdns,
                    "hub": hub == "1", "tcp": tcp == "1",
                    "online": bool(sta and sta != "-"),
                }
                if sta and sta != "-":
                    state["hub_wifi_host"] = sta
    except Exception:
        pass


def worker_loop() -> None:
    last_pop = 0.0
    last_wifi_poll = 0.0
    last_hub_poll = 0.0
    streak = 0
    lift_streak = 0
    while True:
        if want_bridge_handoff.is_set() or want_xiao_update.is_set():
            flasher_released.set()
            with state_lock:
                state["adapter"] = "updating" if want_xiao_update.is_set() else "bridge"
            if not want_xiao_update.is_set() and time.time() - last_hub_poll >= 0.7:
                poll_remote_hub_pins()
                last_hub_poll = time.time()
            time.sleep(0.25)
            continue
        port = detect_flasher_port()
        if not port:
            flasher_released.set()
            with state_lock:
                state["adapter"] = "bridge" if state.get("hub_shared") else "offline"
                state["flasher_port"] = ""
            if time.time() - last_hub_poll >= 1.0:
                poll_remote_hub_pins()
                last_hub_poll = time.time()
            time.sleep(0.5)
            continue
        try:
            flasher_released.clear()
            is_wifi_flasher = port.startswith("socket://")
            with SerialTransport(port, timeout=10.0) as tr:
                if not is_wifi_flasher:
                    time.sleep(0.15)
                    try:
                        tr._serial.write(b"\x1b\x1b\x1b\n")
                        tr._serial.flush()
                        time.sleep(0.12)
                        tr._serial.reset_input_buffer()
                    except Exception:
                        pass
                ver = tr.version()
                tr.probe_fast()
                tr.disconnect()
                query_xiao_wifi(tr)
                with state_lock:
                    state["adapter"] = "online"
                    state["flasher_port"] = port
                    state["version"] = ver.hex()
                    state["xiao_fw_outdated"] = (ver.hex() != LATEST_XIAO_VER)
                add_log(f"XIAO connected on {port} (fw {ver.hex()})")
                while True:
                    if want_bridge_handoff.is_set():
                        if not is_wifi_flasher:
                            try:
                                tr._command("U 115200")
                                add_log(f"Switched {port} into built-in Galileo UART bridge (D5 TX / D6 RX)")
                            except Exception as exc:
                                add_log(f"Bridge handoff note: {exc}")
                        break

                    wifi_req = None
                    with pending_wifi_lock:
                        if pending_wifi_cmd:
                            wifi_req = pending_wifi_cmd.pop(0)
                    if wifi_req is not None:
                        ssid, pw = wifi_req
                        try:
                            tr._command(f"W {ssid}\t{pw}" if ssid else "W ")
                            with state_lock:
                                state["wifi_msg"] = f"Saved '{ssid}' — connecting (~5 s)!" if ssid else "Cleared home Wi-Fi (AP UU340-Hub active)"
                            add_log(f"Updated XIAO Wi-Fi -> {ssid or '(AP only)'}")
                            last_wifi_poll = 0.0
                        except Exception as exc:
                            with state_lock:
                                state["wifi_msg"] = f"Wi-Fi save error: {exc}"

                    if time.time() - last_wifi_poll >= 3.0:
                        query_xiao_wifi(tr)
                        last_wifi_poll = time.time()

                    if time.time() - last_hub_poll >= 0.7:
                        with state_lock:
                            is_flashing = state["stage"] == "running"
                            is_outdated = state["xiao_fw_outdated"]
                            hub_run_now = bool(state.get("hub_running"))
                        # Keep D5 (PB5 = EPD_RST) completely Hi-Z silent for 26 s after flashing
                        # so the newly flashed tag finishes its 18 s BWR splash undisturbed!
                        if time.time() < post_flash_epd_quiet_until:
                            pass
                        elif hub_run_now:
                            poll_remote_hub_pins()
                        elif not is_flashing and not is_outdated:
                            query_xiao_hub(tr)
                        last_hub_poll = time.time()

                    if want_diag.is_set():
                        want_diag.clear()
                        try:
                            g_raw = tr._command("G")
                            a_raw = tr._command("A")
                            mg = PAT_G.search(g_raw)
                            ma = PAT_A.fullmatch(a_raw)
                            res: dict[str, Any] = {"ts": time.strftime("%H:%M:%S"), "g_raw": g_raw, "a_raw": a_raw, "ok": True}
                            if mg:
                                pwr, gnd, rx, tx, pong, d5, d6h, d6t, rtt, age, tags = map(int, mg.groups())
                                res["hub"] = {"d5_mv": d5, "d6_hi": d6h, "d6_tot": d6t, "pong": bool(pong), "rtt_ms": rtt, "age_ms": age, "tags": tags}
                            if ma:
                                d7h, d7t, d8m, d8x, d9m, d9x, d10m, d10x = map(int, ma.groups()[:8])
                                up8, up9, up10 = (int(x) for x in ma.groups()[8:]) if ma.group(9) is not None else (1, 0, 0)
                                res["flash"] = {
                                    "d7": [d7h, d7t, d7t > 0 and d7h == d7t],
                                    "d8": [d8m, d8x, 0 <= d8m <= 20 and d8x <= 40 and up8 == 1],
                                    "d9": [d9m, d9x, (0 <= d9m <= 20 and d9x <= 40) or (d9m >= 1500 and (d9x - d9m) <= 120 and up9 == 1)],
                                    "d10": [d10m, d10x, (0 <= d10m <= 20 and d10x <= 40) or (d10m >= 1500 and (d10x - d10m) <= 120 and up10 == 1)],
                                    "up": f"{up8}{up9}{up10}",
                                }
                            with state_lock:
                                state["diag"] = res
                            add_log(f"8-pin check: {a_raw} | {g_raw}")
                        except Exception as exc:
                            with state_lock:
                                state["diag"] = {"ts": time.strftime("%H:%M:%S"), "ok": False, "error": str(exc)}
                        finally:
                            diag_done.set()

                    # Always probe flash pins so all 8 terminals + Label Ready / Hub Ready stay live continuously
                    resp = tr._command("A")
                    m = PAT_A.fullmatch(resp)
                    if m:
                        d7h, d7t, d8m, d8x, d9m, d9x, d10m, d10x = map(int, m.groups()[:8])
                        up8, up9, up10 = (int(x) for x in m.groups()[8:]) if m.group(9) is not None else (1, 0, 0)
                        with state_lock:
                            mode = state["mode"]
                            armed = state["armed"]
                            wait_lift = state["wait_lift"]
                            retry_after = state["retry_after"]
                            cooldown_until = state.get("cooldown_until", 0.0)
                            hub_pong = bool((state.get("hub_pins") or {}).get("pong"))
                            force_ovw = bool(state.get("force_overwrite"))
                            cnt = state["bulk_count"]
                        ok7 = d7t > 0 and d7h == d7t
                        gnd_float = (1800 <= d8m < 3080 and (d8x - d8m) <= 160)
                        ok8 = 0 <= d8m <= 180 and (d8x - d8m) <= 75 and up8 == 1
                        ok9 = (0 <= d9m <= 180 and (d9x - d9m) <= 75) or (1500 <= d9m < 3120 and (d9x - d9m) <= 240 and up9 == 1)
                        ok10 = (0 <= d10m <= 180 and (d10x - d10m) <= 75) or (1500 <= d10m < 3120 and (d10x - d10m) <= 240 and up10 == 1)
                        n_ok = int(ok7) + int(ok8) + int(ok9) + int(ok10)
                        now_t = time.time()
                        with state_lock:
                            state["pins"] = {
                                "d7": [d7h, d7t, ok7],
                                "d8": [d8m, d8x, ok8],
                                "d9": [d9m, d9x, ok9],
                                "d10": [d10m, d10x, ok10],
                            }
                            state["gnd_float"] = gnd_float
                            state["up"] = f"{up8}{up9}{up10}"
                            state["ok_count"] = n_ok
                            state["stamp"] = now_t
                            if not hub_pong and state.get("hub_guard"):
                                state["hub_guard"] = False
                        in_cd = cooldown_until > now_t
                        if mode != "idle" and (wait_lift or in_cd):
                            if wait_lift:
                                if n_ok <= 1:
                                    lift_streak += 1
                                    if lift_streak >= 3:
                                        lift_streak = 0
                                        with state_lock:
                                            state["wait_lift"] = False
                                else:
                                    lift_streak = 0
                            with state_lock:
                                still_lift = state["wait_lift"]
                                if still_lift and in_cd:
                                    sec = int(max(1, round(cooldown_until - now_t)))
                                    state["subline"] = f"Lift jig · auto-rearms in {sec} s"
                                elif not still_lift and in_cd:
                                    sec = int(max(1, round(cooldown_until - now_t)))
                                    state["headline"] = f"Cooldown · {sec}s"
                                    state["subline"] = "Auto-rearming for next Label — grab next tag"
                                elif not still_lift and not in_cd:
                                    state["cooldown_until"] = 0.0
                                    state["armed"] = True
                                    state["stage"] = "armed"
                                    state["page_cur"] = 0
                                    state["headline"] = f"Ready for Label #{cnt+1}" if mode == "bulk-callisto" else "Ready to Flash Label"
                                    state["subline"] = "Seat jig on next tag — auto-unlocks & flashes"
                                    chime("Tink")
                        elif armed and mode != "idle" and now_t >= retry_after:
                            if n_ok == 4:
                                # Smart Hub Guard: never silently overwrite a live Galileo Hub in auto Label mode
                                if mode in ("flash-label", "bulk-callisto") and hub_pong and not force_ovw:
                                    streak = 0
                                    with state_lock:
                                        state["hub_guard"] = True
                                        state["headline"] = "Hub Tag Protected"
                                        state["subline"] = "Live Galileo Hub detected — click 'Overwrite as Label' if intentional"
                                else:
                                    streak += 1
                                    if streak >= 3 or force_ovw:
                                        streak = 0
                                        with state_lock:
                                            state["hub_guard"] = False
                                            state["force_overwrite"] = False
                                        chime("Glass")
                                        run_job(tr, mode)
                            else:
                                streak = 0
                                if n_ok == 3 and now_t - last_pop >= 0.9:
                                    chime("Pop")
                                    last_pop = now_t
                    time.sleep(0.18)
        except Exception:
            with state_lock:
                state["adapter"] = "bridge" if want_bridge_handoff.is_set() else "offline"
            poll_remote_hub_pins()
            time.sleep(0.5 if want_bridge_handoff.is_set() else 1.2)
        finally:
            flasher_released.set()


# ── HTTP Server ────────────────────────────────────────────────────────────

class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def reply(self, data: Any, ctype: str = "application/json", code: int = 200) -> None:
        raw = json.dumps(data).encode("utf-8") if ctype == "application/json" else (data.encode("utf-8") if isinstance(data, str) else data)
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def read_json(self) -> dict[str, Any]:
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return {}
        try:
            obj = json.loads(self.rfile.read(n).decode("utf-8"))
            return obj if isinstance(obj, dict) else {}
        except Exception:
            return {}

    def do_GET(self) -> None:
        if self.path == "/" or self.path.startswith("/?"):
            html = UI_FILE.read_text("utf-8") if UI_FILE.is_file() else "<h1>studio_ui.html missing</h1>"
            return self.reply(html, "text/html; charset=utf-8")
        if self.path == "/data":
            with state_lock:
                return self.reply(dict(state))
        if self.path == "/api/ports":
            return self.reply(list_serial_ports())
        if self.path == "/api/fleet":
            return self.reply(fetch_fleet_summary())
        if self.path == "/api/batch":
            data = load_batch_data()
            return self.reply({
                **data,
                "presets": lr.STYLE_PRESETS,
                "saved_styles": load_saved_styles(),
                "sample_items": SAMPLE_TOOLBOX_ITEMS,
            })
        if self.path == "/api/batch/export.csv":
            data = load_batch_data()
            buf = io.StringIO()
            wr = csv.writer(buf)
            wr.writerow(["code", "title", "items", "cabinet", "icon", "tag_id"])
            for it in data["items"]:
                wr.writerow([it["code"], it["title"], it["items"], it["cabinet"], it["icon"], it["tag_id"]])
            raw = buf.getvalue().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="uu340-toolbox-inventory.csv"')
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        self.send_error(404)

    def do_POST(self) -> None:
        body = self.read_json()

        if self.path == "/api/mode":
            mode = str(body.get("mode") or "idle")
            if mode not in VALID_MODES:
                return self.reply({"ok": False, "error": "invalid mode"}, code=400)
            if mode != "idle" and (state.get("hub_shared") or state.get("hub_running")):
                stop_hub_server()
            with state_lock:
                state["mode"] = mode
                state["wait_lift"] = False
                state["cooldown_until"] = 0.0
                state["hub_guard"] = False
                state["force_overwrite"] = False
                state["retry_after"] = 0.0
                state["page_cur"] = 0
                state["page_total"] = 0
                if mode == "idle":
                    state["armed"] = False
                    state["stage"] = "idle"
                    state["headline"] = "Paused"
                    state["subline"] = "Auto-flash paused — live terminal monitor still active"
                else:
                    state["armed"] = True
                    state["stage"] = "armed"
                    if mode in ("flash-label", "bulk-callisto"):
                        state["headline"] = "Ready to Flash Label" if mode == "flash-label" else f"Ready for Label #{state['bulk_count']+1} (Bulk)"
                        state["subline"] = "Seat jig on any tag — auto-unlocks & flashes (15s cooldown)" if mode == "flash-label" else "Instant re-arm on lift · auto-unlocks & flashes"
                    else:
                        state["headline"] = "Ready to Flash Hub"
                        state["subline"] = "Seat jig until all 4 flash pins turn green (single tag)"
            chime("Tink")
            add_log(f"Flash mode -> {mode}")
            return self.reply({"ok": True})

        if self.path == "/api/flash/overwrite":
            with state_lock:
                state["force_overwrite"] = True
                state["hub_guard"] = False
                state["armed"] = True
                if state["mode"] == "idle":
                    state["mode"] = "flash-label"
            return self.reply({"ok": True})

        if self.path == "/api/bulk/reset":
            with state_lock:
                state["bulk_count"] = 0
                state["unlock_count"] = 0
                state["flash_history"] = []
            return self.reply({"ok": True})

        if self.path == "/api/sound":
            en = bool(body.get("enabled", True))
            audio.sound_enabled = en
            with state_lock:
                state["sound_enabled"] = en
            if en:
                chime("Tink")
            return self.reply({"ok": True, "sound_enabled": en})

        if self.path == "/api/batch":
            saved = save_batch_data(body.get("style"), body.get("items"))
            return self.reply({"ok": True, **saved})

        if self.path == "/api/batch/render":
            item = _clean_item(body.get("item") or {})
            style = lr.merge_style(body.get("style"))
            png, used_h = lr.render_data_uri_with_meta(item, style)
            return self.reply({"ok": True, "png": png, "used_h": used_h})

        if self.path == "/api/batch/render_all":
            items = body.get("items")
            style = lr.merge_style(body.get("style"))
            if items is None:
                data = load_batch_data()
                items = data["items"]
            out = {}
            for raw in items:
                it = _clean_item(raw)
                out[it["id"]] = lr.render_data_uri(it, style)
            return self.reply({"ok": True, "previews": out})

        if self.path == "/api/batch/push":
            items = body.get("items")
            style = body.get("style")
            if items is None or style is None:
                saved = load_batch_data()
                items = items if items is not None else saved["items"]
                style = style if style is not None else saved["style"]
            else:
                save_batch_data(style, items)
            target_ids = body.get("ids")
            if isinstance(target_ids, list) and target_ids:
                want = set(str(x) for x in target_ids)
                items = [x for x in items if str(x.get("id")) in want]
            res = push_batch_labels(items, style, sync_aliases=bool(body.get("sync_aliases", True)))
            return self.reply(res)

        if self.path == "/api/styles/save":
            try:
                styles = save_named_style(str(body.get("name") or ""), body.get("style") or {})
                return self.reply({"ok": True, "saved_styles": styles})
            except Exception as exc:
                return self.reply({"ok": False, "error": str(exc)}, code=400)

        if self.path == "/api/styles/delete":
            styles = delete_named_style(str(body.get("name") or ""))
            return self.reply({"ok": True, "saved_styles": styles})

        if self.path == "/api/hub/start":
            ok, msg = start_hub_server(
                body.get("conn_mode", "auto"),
                body.get("port", ""),
                body.get("wifi_host", ""),
            )
            return self.reply({"ok": ok, "msg": msg})

        if self.path == "/api/hub/stop":
            ok, msg = stop_hub_server()
            return self.reply({"ok": ok, "msg": msg})

        if self.path == "/api/hub/reengage":
            ok, msg = reengage_hub_bridge()
            return self.reply({"ok": ok, "msg": msg})

        if self.path == "/api/wifi/set":
            ssid = (body.get("ssid") or "").strip()
            pw = body.get("password") or ""
            with state_lock:
                was_shared = bool(state.get("hub_shared"))
                wifi_ip = state["wifi"].get("sta", "")
                usb_online = (state.get("adapter") == "online")
            if not usb_online and not was_shared and wifi_ip and wifi_ip != "-":
                # Update Wi-Fi directly over HTTP when XIAO is wireless
                try:
                    req = urllib.request.Request(
                        f"http://{wifi_ip}/api/wifi",
                        data=json.dumps({"ssid": ssid, "password": pw}).encode(),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=3.0):
                        pass
                    with state_lock:
                        state["wifi_msg"] = f"Saved '{ssid}' — reconnecting…"
                    return self.reply({"ok": True, "msg": f"Saved '{ssid}' — reconnecting…"})
                except Exception as exc:
                    return self.reply({"ok": False, "msg": f"Wi-Fi update failed: {exc}"})

            def _apply_usb_wifi() -> None:
                if was_shared:
                    with state_lock:
                        state["wifi_msg"] = f"Pausing USB Hub to save '{ssid}'…"
                    stop_hub_server()
                    time.sleep(0.4)
                with pending_wifi_lock:
                    pending_wifi_cmd.append((ssid, pw))
                # Wait briefly for IP, then restore Hub (prefers Wi-Fi automatically!)
                if was_shared:
                    for _ in range(22):
                        time.sleep(0.5)
                        with state_lock:
                            sta = state["wifi"].get("sta", "")
                        if sta and sta != "-":
                            break
                    start_hub_server("auto", "", "")

            threading.Thread(target=_apply_usb_wifi, daemon=True).start()
            return self.reply({"ok": True, "msg": f"Saving '{ssid}'…"})

        if self.path == "/api/xiao/update":
            if state.get("xiao_fw_busy"):
                return self.reply({"ok": False, "msg": "Already updating"}, code=409)
            threading.Thread(target=update_xiao_firmware_worker, daemon=True).start()
            return self.reply({"ok": True})

        if self.path == "/api/live8":
            en = bool(body.get("enabled", False))
            with state_lock:
                state["live_8pin"] = en
                if not en and state["mode"] == "idle":
                    state["pins"] = {"d7": [0, 10, False], "d8": [0, 0, False], "d9": [0, 0, False], "d10": [0, 0, False]}
            return self.reply({"ok": True, "live_8pin": en})

        if self.path == "/api/diag":
            if state.get("adapter") != "online":
                return self.reply({"ok": False, "error": "Stop Hub or connect XIAO over USB first."})
            diag_done.clear()
            want_diag.set()
            diag_done.wait(timeout=3.0)
            with state_lock:
                return self.reply(state.get("diag") or {"ok": False, "error": "Timed out waiting for XIAO"})

        if self.path == "/api/bridge/flash":
            port = body.get("port", "")
            fqbn = body.get("fqbn", "esp32:esp32:XIAO_ESP32S3")
            if not port:
                return self.reply({"ok": False, "error": "port required"}, code=400)
            threading.Thread(target=flash_bridge_worker, args=(port, fqbn), daemon=True).start()
            return self.reply({"ok": True})

        self.send_error(404)


if __name__ == "__main__":
    bind_host = os.environ.get("STUDIO_HOST", "127.0.0.1")
    if "--host" in sys.argv:
        bind_host = sys.argv[sys.argv.index("--host") + 1]
    if "--mode" in sys.argv:
        m = sys.argv[sys.argv.index("--mode") + 1]
        if m in VALID_MODES:
            state["mode"] = m
            state["armed"] = (m != "idle")
            state["stage"] = "idle" if m == "idle" else "armed"
            if m == "idle":
                state["headline"] = "Paused"
                state["subline"] = "Auto-flash paused — live terminal monitor still active"
            else:
                state["headline"] = "Ready for Label #1 (Bulk)" if m == "bulk-callisto" else ("Ready to Flash Hub" if "galileo" in m else "Ready to Flash Label")
                state["subline"] = "Seat jig until all 4 flash pins turn green"
    state["hub_running"] = probe_hub_http()
    if (os.environ.get("UU340_AUTO_HUB", "").lower() in ("1", "true", "yes") or "--auto-hub" in sys.argv) and not state["hub_running"]:
        _hm = os.environ.get("UU340_HUB_MODE", "wifi").strip() or "wifi"
        _hp = os.environ.get("UU340_HUB_PORT", "").strip()
        _hw = os.environ.get("UU340_HUB_WIFI_HOST", "uu340.local").strip() or "uu340.local"
        threading.Timer(1.2, lambda: start_hub_server(_hm, _hp, _hw)).start()
    threading.Thread(target=worker_loop, daemon=True).start()
    show_host = "127.0.0.1" if bind_host == "0.0.0.0" else bind_host
    url = f"http://{show_host}:{HTTP_PORT}/"
    print(f"UU340 Studio -> {url} (listening on {bind_host}:{HTTP_PORT})", flush=True)
    if "--open" in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    ThreadingHTTPServer((bind_host, HTTP_PORT), Handler).serve_forever()
