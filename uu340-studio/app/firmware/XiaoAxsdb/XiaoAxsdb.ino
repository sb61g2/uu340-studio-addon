// XiaoAxsdb: All-in-One UU340 AXSDB Flasher + Wired/Wireless Galileo Hub Bridge + Standalone Phone Web Studio
// Hardware: Seeed XIAO ESP32-S3 (8 MB Flash, Wi-Fi AP+STA, mDNS http://uu340.local)
//
// Right header (jig stays plugged in untouched):
//   D7 / GPIO44 = RESET_N (Orange -> A5)
//   D8 / GPIO7  = DBG_EN  (Yellow -> A4)
//   D9 / GPIO8  = DBG_DATA (Green -> B4)
//   D10 / GPIO9 = DBG_CLK  (Blue  -> B5)
//   3V3 / GND   = Power & common ground for Galileo Hub Tag (top of right header)
//
// Left header (Galileo Hub UART — zero conflict with D7..D10):
//   D5 / GPIO6  = Hub TX -> Galileo PB5 / RX (AX8052 pin 23)
//   D6 / GPIO43 = Hub RX <- Galileo PB4 / TX (AX8052 pin 22)
//
// Modes (automatic & simultaneous):
//   1. USB AXSDB Flasher (D7..D10) + passive ADC contact probe ('A') + atomic connect ('C')
//   2. USB Wired Galileo Bridge ('U [baud]', escape via ESC ESC ESC)
//   3. Wireless TCP Galileo Bridge (TCP :3400 -> socket://uu340.local:3400 for Mac/PC ShelfKit-Server)
//   4. Standalone Mobile Web App (HTTP :80 at http://uu340.local/ or AP UU340-Hub -> http://192.168.4.1/)
//      Works with ZERO Mac mini, powered by a wall USB-C charger OR an iPhone USB-C port!
//   5. USB Wi-Fi config ('W' to query, 'W <ssid>\t<pass>' to save & join home Wi-Fi)

#include <Arduino.h>
#include <WiFi.h>
#include <WebServer.h>
#include <ESPmDNS.h>
#include <DNSServer.h>
#include <Preferences.h>
#include "soc/gpio_struct.h"
#include "esp_adc/adc_oneshot.h"
#include "esp_adc/adc_cali_scheme.h"
#include "driver/rtc_io.h"
#include <algorithm>
#include <cstring>
#include <cstdlib>
#include <cerrno>
#include "MobileWebUI.h"

constexpr int PIN_RST_N  = 44;  // D7  Orange -> A5 (RESET_N)
constexpr int PIN_DBG_EN = 7;   // D8  Yellow -> A4 (DBG_EN)
constexpr int PIN_DATA   = 8;   // D9  Green  -> B4 (DBG_DATA)
constexpr int PIN_CLK    = 9;   // D10 Blue   -> B5 (DBG_CLK)
constexpr int PIN_HUB_TX = 6;   // D5 -> Galileo Hub PB5 / RX (AX8052 pin 23)
constexpr int PIN_HUB_RX = 43;  // D6 <- Galileo Hub PB4 / TX (AX8052 pin 22)

constexpr uint8_t MASK_DBG_EN    = 0x01u;
constexpr uint8_t MASK_RST_N     = 0x02u;
constexpr uint8_t MASK_DATA_PULL = 0x04u;
constexpr uint8_t MASK_PB3       = 0x08u;

constexpr uint8_t  BIN_MAGIC             = 0x02u;
constexpr uint8_t  BIN_OK                = 0x00u;
constexpr uint8_t  BIN_ERR               = 0x01u;
constexpr size_t   BIN_MAX_PAYLOAD       = 4096u;
constexpr size_t   MAX_SEND_BYTES        = 32u;
constexpr uint32_t MAX_READ_CLOCKS       = 1024u;
constexpr uint32_t MAX_IDLE_CLOCKS       = 1000000u;
constexpr uint16_t REPLY_TIMEOUT_CLKS    = 128u;
constexpr uint16_t AUTO_TAIL_CLKS        = 32u;
constexpr uint32_t FLASH_TIMEOUT_MS      = 2000u;
constexpr uint32_t USB_RX_TIMEOUT_MS     = 2000u;

constexpr uint8_t BIN_OP_EXCHANGE         = 0x01u;
constexpr uint8_t BIN_OP_BATCH            = 0x02u;
constexpr uint8_t BIN_OP_READ_CODE        = 0x10u;
constexpr uint8_t BIN_OP_READ_XRAM        = 0x11u;
constexpr uint8_t BIN_OP_WRITE_XRAM       = 0x12u;
constexpr uint8_t BIN_OP_READ_IRAM        = 0x13u;
constexpr uint8_t BIN_OP_WRITE_IRAM       = 0x14u;
constexpr uint8_t BIN_OP_READ_SFR         = 0x15u;
constexpr uint8_t BIN_OP_WRITE_SFR        = 0x16u;
constexpr uint8_t BIN_OP_FLASH_ERASE_PAGE = 0x20u;
constexpr uint8_t BIN_OP_FLASH_PROGRAM    = 0x21u;

constexpr uint8_t BATCH_COUNT_MASK = 0x0Fu;
constexpr uint8_t BATCH_OMIT_REPLY = 0x40u;
constexpr uint8_t BATCH_CHECK_ACK  = 0x80u;

constexpr uint8_t AX_OP_READ_PC_L      = 0x5Cu;
constexpr uint8_t AX_OP_READ_PC_H      = 0x5Du;
constexpr uint8_t AX_OP_WRITE_PC_L     = 0x5Eu;
constexpr uint8_t AX_OP_WRITE_PC_H     = 0x5Fu;
constexpr uint8_t AX_OP_EXEC_INSTR1    = 0x60u;
constexpr uint8_t AX_OP_EXEC_INSTR2    = 0x61u;
constexpr uint8_t AX_OP_EXEC_INSTR3    = 0x62u;

constexpr uint8_t AX_SFR_DPL           = 0x82u;
constexpr uint8_t AX_SFR_DPH           = 0x83u;
constexpr uint8_t AX_SFR_DPL1          = 0x84u;
constexpr uint8_t AX_SFR_DPH1          = 0x85u;
constexpr uint8_t AX_SFR_DPS           = 0x86u;
constexpr uint8_t AX_SFR_WBTEST        = 0x8Fu;
constexpr uint8_t AX_SFR_NVSTATUS      = 0x91u;
constexpr uint8_t AX_SFR_NVADDR0       = 0x92u;
constexpr uint8_t AX_SFR_NVADDR1       = 0x93u;
constexpr uint8_t AX_SFR_NVDATA0       = 0x94u;
constexpr uint8_t AX_SFR_NVDATA1       = 0x95u;
constexpr uint8_t AX_SFR_NVKEY         = 0x96u;
constexpr uint8_t AX_SFR_CODECONFIG    = 0x97u;
constexpr uint8_t AX_SFR_PSW           = 0xD0u;
constexpr uint8_t AX_SFR_ACC           = 0xE0u;

constexpr uint8_t AX_NV_BUSY           = 0x01u;
constexpr uint8_t AX_NV_UNLOCK         = 0x02u;
constexpr uint8_t AX_NV_CMD_PAGE_ERASE = 0x20u;
constexpr uint8_t AX_NV_CMD_WORD_WRITE = 0x30u;

static uint8_t  curMask = MASK_RST_N | MASK_PB3;
static bool     wireActive = false;
static bool     dataIsOut = false;
static unsigned txNops = 18;
static unsigned idleNops = 10;
static unsigned rxSpin = 220;
static unsigned rxTurnUs = 2;

static uint8_t  binRx[BIN_MAX_PAYLOAD];
static uint8_t  binTx[4u + BIN_MAX_PAYLOAD];
static uint8_t  sendBuf[MAX_SEND_BYTES];
static uint8_t  readBuf[MAX_READ_CLOCKS / 8u];
static char     lineBuf[200];
static size_t   lineLen = 0;
static bool     lineOverflow = false;
static bool     bridgeMode = false;
static uint32_t bridgeBaud = 115200;
static uint8_t  bridgeEscCount = 0;
static uint8_t  bridgeBuf[512];

// ── Wi-Fi + Captive Portal + TCP Hub Bridge (:3400) + Standalone Phone Hub (:80) ──
static const char* AP_SSID = "UU340-Hub";
static const char* AP_PASS = "uu340hub";
static const char* MDNS_NAME = "uu340";
static const uint16_t TCP_HUB_PORT = 3400;

static Preferences prefs;
static WebServer   httpServer(80);
static DNSServer   dnsServer;
static WiFiServer  tcpHubServer(TCP_HUB_PORT);
static WiFiClient  tcpHubClient;

static String   savedSsid;
static String   savedPass;
static bool     staTrying = false;
static uint32_t staStartMs = 0;
static bool     mdnsStarted = false;
static bool     apRunning = false;
static bool     hubUartReady = false;
static uint32_t hubUartBaud = 115200;
static bool     hubOnline = false;
static uint32_t hubLastRxMs = 0;
static uint32_t hubLastPingMs = 0;
static uint32_t hubPingSentMs = 0;
static uint32_t hubRttMs = 0;
static int      hubD5Mv = 0;
static int      hubD6Hi = 0;
static bool     hubPinPwr = false;
static bool     hubPinGnd = false;
static bool     hubPinRx = false;
static bool     hubPinTx = false;
static uint32_t hubLastProbeMs = 0;
static char     hubLine[320];
static size_t   hubLineLen = 0;
static char     tcpUartLine[128];
static size_t   tcpUartLineLen = 0;

struct SeenTag {
  uint16_t addr;
  int      rssi;
  uint32_t lastSeenMs;
  uint32_t polls;
};
static constexpr int MAX_TAGS = 24;
static SeenTag seenTags[MAX_TAGS];
static int seenTagCount = 0;

// Standalone BWR image queue (Callisto 2.2": 2 x 2,756 bytes = 5,512 bytes)
static constexpr size_t PLANE_BYTES = 2756;
static constexpr size_t IMAGE_BYTES = PLANE_BYTES * 2;
static constexpr int MAX_QUEUE = 4;
struct QueuedImg {
  bool     used;
  uint16_t addr;
  uint8_t  data[IMAGE_BYTES];
};
static QueuedImg imgQueue[MAX_QUEUE];

enum PushState {
  PUSH_IDLE = 0,
  PUSH_SETTLE_POLL,
  PUSH_SEND_BEGIN,
  PUSH_WAIT_BEGIN,
  PUSH_SETTLE_BEGIN,
  PUSH_SEND_BATCH,
  PUSH_WAIT_BATCH,
  PUSH_SEND_END,
  PUSH_WAIT_END
};
static PushState pushState = PUSH_IDLE;
static int       pushSlot = -1;
static uint16_t  pushAddr = 0;
static uint8_t   pushPlane = 0;
static uint16_t  pushOff = 0;
static uint8_t   pushRetries = 0;
static uint32_t  pushTimerMs = 0;
static int       pushPct = 0;
static String    pushMsg;
static uint32_t  pushDoneMs = 0;

static uint32_t hubSilencedUntilMs = 0;

static void silenceHubPins(uint32_t durationMs = 5000u) {
  if (hubUartReady) {
    Serial1.flush();
    Serial1.end();
    hubUartReady = false;
  }
  rtc_gpio_deinit(gpio_num_t(PIN_HUB_TX));
  pinMode(PIN_HUB_TX, INPUT);
  pinMode(PIN_HUB_RX, INPUT);
  hubOnline = false;
  hubPinPwr = hubPinGnd = hubPinRx = hubPinTx = false;
  hubSilencedUntilMs = millis() + durationMs;
}

static void ensureHubUart(uint32_t baud = 115200) {
  if (!hubUartReady) {
    Serial1.setRxBufferSize(4096);
    Serial1.begin(baud, SERIAL_8N1, PIN_HUB_RX, PIN_HUB_TX);
    hubUartReady = true;
    hubUartBaud = baud;
  } else if (hubUartBaud != baud) {
    Serial1.flush();
    Serial1.updateBaudRate(baud);
    hubUartBaud = baud;
  }
}

static void hubInitUS() {
  ensureHubUart(115200);
  Serial1.print("F10\nP\n");
}

static int findOrAddTag(uint16_t addr) {
  for (int i = 0; i < seenTagCount; i++) {
    if (seenTags[i].addr == addr) return i;
  }
  if (seenTagCount < MAX_TAGS) {
    int idx = seenTagCount++;
    seenTags[idx] = {addr, 0, millis(), 0};
    return idx;
  }
  int oldest = 0;
  for (int i = 1; i < MAX_TAGS; i++) {
    if (seenTags[i].lastSeenMs < seenTags[oldest].lastSeenMs) oldest = i;
  }
  seenTags[oldest] = {addr, 0, millis(), 0};
  return oldest;
}

static int findQueueSlot(uint16_t addr) {
  for (int i = 0; i < MAX_QUEUE; i++) {
    if (imgQueue[i].used && imgQueue[i].addr == addr) return i;
  }
  return -1;
}

static int allocQueueSlot(uint16_t addr) {
  int idx = findQueueSlot(addr);
  if (idx >= 0) return idx;
  for (int i = 0; i < MAX_QUEUE; i++) {
    if (!imgQueue[i].used) return i;
  }
  return 0;
}

static void sendGalileoSingle(uint16_t addr, const uint8_t* payload, size_t len) {
  static const char hx[] = "0123456789abcdef";
  uint8_t sum = uint8_t(addr & 0xFFu) + uint8_t(addr >> 8);
  String out = "S";
  out.reserve(8 + len * 2);
  auto putByte = [&](uint8_t b) { out += hx[b >> 4]; out += hx[b & 0x0Fu]; };
  putByte(uint8_t(addr & 0xFFu));
  putByte(uint8_t(addr >> 8));
  for (size_t i = 0; i < len; i++) {
    sum = uint8_t(sum + payload[i]);
    putByte(payload[i]);
  }
  putByte(uint8_t((-int(sum)) & 0xFF));
  out += '\n';
  Serial1.print(out);
}

static void sendGalileoBatch(uint16_t addr, uint8_t plane, uint16_t startOff, const uint8_t* planeData, uint16_t* nextOffOut) {
  static const char hx[] = "0123456789abcdef";
  constexpr uint8_t MAX_FRAMES = 12;
  constexpr uint8_t CHUNK_SZ = 28;
  uint8_t count = 0;
  uint16_t off = startOff;
  while (count < MAX_FRAMES && off < PLANE_BYTES) {
    uint16_t rem = PLANE_BYTES - off;
    off += (rem < CHUNK_SZ) ? rem : CHUNK_SZ;
    count++;
  }
  *nextOffOut = off;

  uint8_t sum = uint8_t(addr & 0xFFu) + uint8_t(addr >> 8) + count;
  String out = "B";
  out.reserve(16 + count * 68);
  auto putByte = [&](uint8_t b) { out += hx[b >> 4]; out += hx[b & 0x0Fu]; };
  putByte(uint8_t(addr & 0xFFu));
  putByte(uint8_t(addr >> 8));
  putByte(count);

  off = startOff;
  for (uint8_t f = 0; f < count; f++) {
    uint16_t rem = PLANE_BYTES - off;
    uint8_t n = (rem < CHUNK_SZ) ? uint8_t(rem) : CHUNK_SZ;
    uint8_t flen = uint8_t(4 + n);
    uint8_t hdr[5] = {flen, 0x02u, plane, uint8_t(off & 0xFFu), uint8_t(off >> 8)};
    for (int k = 0; k < 5; k++) { sum = uint8_t(sum + hdr[k]); putByte(hdr[k]); }
    for (uint8_t k = 0; k < n; k++) {
      uint8_t b = planeData[off + k];
      sum = uint8_t(sum + b);
      putByte(b);
    }
    off += n;
  }
  putByte(uint8_t((-int(sum)) & 0xFF));
  out += '\n';
  Serial1.print(out);
}

static bool decodeBase64(const String& in, uint8_t* out, size_t maxOut, size_t* outLen) {
  static const int8_t T[128] = {
    -1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,
    -1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,
    -1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,62,-1,-1,-1,63,
    52,53,54,55,56,57,58,59,60,61,-1,-1,-1,-1,-1,-1,
    -1, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9,10,11,12,13,14,
    15,16,17,18,19,20,21,22,23,24,25,-1,-1,-1,-1,-1,
    -1,26,27,28,29,30,31,32,33,34,35,36,37,38,39,40,
    41,42,43,44,45,46,47,48,49,50,51,-1,-1,-1,-1,-1
  };
  uint32_t val = 0;
  int valb = -8;
  size_t pos = 0;
  for (size_t i = 0; i < in.length(); i++) {
    uint8_t c = uint8_t(in[i]);
    if (c == '=' || c == '\r' || c == '\n' || c == ' ') continue;
    if (c >= 128 || T[c] < 0) return false;
    val = (val << 6) | uint32_t(T[c]);
    valb += 6;
    if (valb >= 0) {
      if (pos >= maxOut) return false;
      out[pos++] = uint8_t((val >> valb) & 0xFFu);
      valb -= 8;
    }
  }
  *outLen = pos;
  return true;
}

static void startPushForSlot(int slot) {
  pushSlot = slot;
  pushAddr = imgQueue[slot].addr;
  pushPlane = 0;
  pushOff = 0;
  pushRetries = 0;
  pushPct = 5;
  pushState = PUSH_SETTLE_POLL;
  pushTimerMs = millis() + 80;
  char buf[64];
  snprintf(buf, sizeof(buf), "Tag #%04X woke up — starting transfer…", pushAddr);
  pushMsg = buf;
}

static void handleStandaloneHubLine(const char* s) {
  if (!*s) return;
  hubLastRxMs = millis();
  if (strstr(s, "ShelfKit hub") != nullptr) {
    hubOnline = true;
    Serial1.print("F10\n");
    // Re-arm any queued tags after a hub reset
    for (int i = 0; i < MAX_QUEUE; i++) {
      if (imgQueue[i].used) Serial1.printf("Q%04x\n", imgQueue[i].addr);
    }
    return;
  }
  if (strcmp(s, "PONG") == 0 || strncmp(s, "OK ", 3) == 0) {
    hubOnline = true;
    if (strcmp(s, "PONG") == 0 && hubPingSentMs > 0) {
      hubRttMs = millis() - hubPingSentMs;
      hubPingSentMs = 0;
    }
    hubPinPwr = hubPinGnd = hubPinRx = hubPinTx = true;
    hubD6Hi = 10;
    return;
  }
  if (strncmp(s, "POLL src=", 9) == 0) {
    hubOnline = true;
    unsigned addr = 0;
    if (sscanf(s + 9, "%4x", &addr) == 1) {
      int ti = findOrAddTag(uint16_t(addr));
      seenTags[ti].lastSeenMs = millis();
      seenTags[ti].polls++;
      const char* rp = strstr(s, "hubrssi=");
      if (!rp) rp = strstr(s, "rssi=");
      if (rp) {
        const char* eq = strchr(rp, '=');
        if (eq) seenTags[ti].rssi = atoi(eq + 1);
      }
      if (pushState == PUSH_IDLE) {
        int q = findQueueSlot(uint16_t(addr));
        if (q >= 0) startPushForSlot(q);
      }
    }
    return;
  }
  if (strncmp(s, "SENT ", 5) == 0 && pushState != PUSH_IDLE) {
    unsigned addr = 0;
    char res[12] = {};
    if (sscanf(s + 5, "%4x %11s", &addr, res) == 2 && uint16_t(addr) == pushAddr) {
      bool ok = (strcmp(res, "ok") == 0);
      if (pushState == PUSH_WAIT_BEGIN) {
        if (ok) {
          pushState = PUSH_SETTLE_BEGIN;
          pushTimerMs = millis() + 1800;
          pushRetries = 0;
          pushPct = 10;
          pushMsg = "Waking e-paper panel…";
        } else if (++pushRetries < 3) {
          pushState = PUSH_SEND_BEGIN;
        } else {
          pushState = PUSH_IDLE;
          pushMsg = "Tag missed start — still queued for next poll";
          Serial1.printf("Q%04x\n", pushAddr);
        }
      } else if (pushState == PUSH_WAIT_BATCH) {
        if (ok) {
          uint16_t nextOff = pushOff;
          constexpr uint8_t MAX_FRAMES = 12;
          constexpr uint8_t CHUNK_SZ = 28;
          for (uint8_t f = 0; f < MAX_FRAMES && nextOff < PLANE_BYTES; f++) {
            uint16_t rem = PLANE_BYTES - nextOff;
            nextOff += (rem < CHUNK_SZ) ? rem : CHUNK_SZ;
          }
          pushOff = nextOff;
          pushRetries = 0;
          if (pushOff >= PLANE_BYTES) {
            if (pushPlane == 0) {
              pushPlane = 1;
              pushOff = 0;
              pushState = PUSH_SEND_BATCH;
            } else {
              pushState = PUSH_SEND_END;
            }
          } else {
            pushState = PUSH_SEND_BATCH;
          }
          size_t doneBytes = size_t(pushPlane) * PLANE_BYTES + pushOff;
          pushPct = 10 + int((doneBytes * 85) / IMAGE_BYTES);
          char b[64];
          snprintf(b, sizeof(b), "Sending to #%04X — %d%%", pushAddr, pushPct);
          pushMsg = b;
        } else if (++pushRetries < 3) {
          pushState = PUSH_SEND_BATCH;
        } else {
          pushState = PUSH_IDLE;
          pushMsg = "Radio glitch — still queued for next poll";
          Serial1.printf("Q%04x\n", pushAddr);
        }
      } else if (pushState == PUSH_WAIT_END) {
        if (ok) {
          if (pushSlot >= 0) imgQueue[pushSlot].used = false;
          pushSlot = -1;
          pushState = PUSH_IDLE;
          pushPct = 100;
          pushDoneMs = millis();
          char b[80];
          snprintf(b, sizeof(b), "Sent to #%04X! Screen refreshing (~15 s)", pushAddr);
          pushMsg = b;
        } else if (++pushRetries < 3) {
          pushState = PUSH_SEND_END;
        } else {
          pushState = PUSH_IDLE;
          pushMsg = "End frame missed — will retry next poll";
          Serial1.printf("Q%04x\n", pushAddr);
        }
      }
    }
  }
}

static void probeHubElectrical(bool waitPong) {
  // When Galileo is already answering PONGs recently, never disturb Serial1 (zero dropped POLLs!)
  uint32_t now = millis();
  if (hubOnline && (now - hubLastRxMs) <= 2600) {
    hubPinPwr = hubPinGnd = hubPinRx = hubPinTx = true;
    hubD6Hi = 10;
    if (pushState == PUSH_IDLE && (now - hubLastPingMs) >= 1200) {
      hubLastPingMs = now;
      hubPingSentMs = now;
      Serial1.print("P\n");
    }
    return;
  }
  if (hubOnline && (now - hubLastRxMs) > 2600) {
    hubOnline = false;
  }

  // Galileo not yet responding: run fast ~10 ms electrical pin contact check on D5 (A2/RX) & D6 (A3/TX)
  if (hubUartReady) {
    Serial1.flush();
    Serial1.end();
    hubUartReady = false;
  }
  // 1) D6 (GPIO43 <- A3 PB4 Hub TX): powered Galileo drives PB4 push-pull HIGH, overpowering weak pull-down.
  pinMode(PIN_HUB_RX, INPUT_PULLDOWN);
  delayMicroseconds(350);
  int d6 = 0;
  for (int i = 0; i < 10; i++) { d6 += digitalRead(PIN_HUB_RX) ? 1 : 0; delayMicroseconds(80); }
  hubD6Hi = d6;
  pinMode(PIN_HUB_RX, INPUT);

  // 2) D5 (GPIO6 -> A2 PB5 Hub RX): briefly pull down via weak internal pull-down & sample ADC1_CH5.
  //    Floating wire drops near 0 mV; connected powered AX8052 PB5 (I/PU) pulls D5 up (>= 300 mV).
  pinMode(PIN_HUB_TX, INPUT_PULLDOWN);
  delayMicroseconds(300);
  int d5mv = 0;
  adc_oneshot_unit_handle_t unit = nullptr;
  adc_oneshot_unit_init_cfg_t init = {};
  init.unit_id = ADC_UNIT_1;
  if (adc_oneshot_new_unit(&init, &unit) == ESP_OK) {
    adc_oneshot_chan_cfg_t cfg = {};
    cfg.bitwidth = ADC_BITWIDTH_12;
    cfg.atten = ADC_ATTEN_DB_12;
    if (adc_oneshot_config_channel(unit, ADC_CHANNEL_5, &cfg) == ESP_OK) {
      adc_cali_curve_fitting_config_t fit = {};
      fit.unit_id = ADC_UNIT_1; fit.chan = ADC_CHANNEL_5; fit.atten = cfg.atten; fit.bitwidth = cfg.bitwidth;
      adc_cali_handle_t cal = nullptr;
      if (adc_cali_create_scheme_curve_fitting(&fit, &cal) == ESP_OK) {
        int sum = 0, raw = 0;
        for (int i = 0; i < 4; i++) {
          adc_oneshot_read(unit, ADC_CHANNEL_5, &raw);
          int mv = 0;
          adc_cali_raw_to_voltage(cal, raw, &mv);
          sum += mv;
          delayMicroseconds(80);
        }
        d5mv = sum / 4;
        adc_cali_delete_scheme_curve_fitting(cal);
      }
    }
    adc_oneshot_del_unit(unit);
  }
  rtc_gpio_deinit(gpio_num_t(PIN_HUB_TX));
  hubD5Mv = d5mv;

  // Restore UART1 and ping Galileo for bidirectional PONG confirmation
  ensureHubUart(115200);
  delayMicroseconds(300);
  hubPingSentMs = millis();
  hubLastPingMs = hubPingSentMs;
  Serial1.print("F10\nP\n");
  if (waitPong) {
    uint32_t dl = millis() + 75;
    while (millis() < dl && !hubOnline) {
      while (Serial1.available() > 0) {
        int c = Serial1.read();
        if (c < 0) break;
        if (c == '\r') continue;
        if (c == '\n') {
          hubLine[hubLineLen] = '\0';
          handleStandaloneHubLine(hubLine);
          hubLineLen = 0;
        } else if (hubLineLen < sizeof(hubLine) - 1) {
          hubLine[hubLineLen++] = char(c);
        }
      }
      delay(2);
    }
  }
  hubPinTx = hubOnline || (hubD6Hi >= 8);
  hubPinRx = hubOnline || (hubD5Mv >= 300);
  hubPinPwr = hubOnline || hubPinTx || hubPinRx;
  hubPinGnd = hubOnline || (hubPinTx && (hubD5Mv >= 0));
  hubLastProbeMs = millis();
}

static void stepStandaloneHub() {
  if (hubSilencedUntilMs && (int32_t)(millis() - hubSilencedUntilMs) < 0) {
    return;
  }
  hubSilencedUntilMs = 0;
  ensureHubUart(115200);
  while (Serial1.available() > 0) {
    int c = Serial1.read();
    if (c < 0) break;
    if (c == '\r') continue;
    if (c == '\n') {
      hubLine[hubLineLen] = '\0';
      handleStandaloneHubLine(hubLine);
      hubLineLen = 0;
    } else if (hubLineLen < sizeof(hubLine) - 1) {
      hubLine[hubLineLen++] = char(c);
    }
  }

  uint32_t now = millis();
  if (pushState == PUSH_IDLE) {
    if (hubOnline) {
      if (now - hubLastPingMs >= 1500) {
        hubLastPingMs = now;
        hubPingSentMs = now;
        Serial1.print("P\n");
      }
      if (now - hubLastRxMs > 3500) {
        hubOnline = false;
        hubPinPwr = hubPinGnd = hubPinRx = hubPinTx = false;
      }
    } else if (now - hubLastProbeMs >= 700) {
      probeHubElectrical(false);
    }
  }

  if (pushState == PUSH_SETTLE_POLL && (int32_t)(now - pushTimerMs) >= 0) {
    pushState = PUSH_SEND_BEGIN;
  } else if (pushState == PUSH_SEND_BEGIN) {
    uint8_t op = 0x01u;
    sendGalileoSingle(pushAddr, &op, 1);
    pushState = PUSH_WAIT_BEGIN;
    pushTimerMs = now + 5500;
  } else if (pushState == PUSH_SETTLE_BEGIN && (int32_t)(now - pushTimerMs) >= 0) {
    pushState = PUSH_SEND_BATCH;
  } else if (pushState == PUSH_SEND_BATCH) {
    uint16_t nextOff = 0;
    const uint8_t* pdata = imgQueue[pushSlot].data + (pushPlane ? PLANE_BYTES : 0);
    sendGalileoBatch(pushAddr, pushPlane, pushOff, pdata, &nextOff);
    pushState = PUSH_WAIT_BATCH;
    pushTimerMs = now + 6000;
  } else if (pushState == PUSH_SEND_END) {
    uint8_t op = 0x03u;
    sendGalileoSingle(pushAddr, &op, 1);
    pushState = PUSH_WAIT_END;
    pushTimerMs = now + 5500;
  } else if ((pushState == PUSH_WAIT_BEGIN || pushState == PUSH_WAIT_BATCH || pushState == PUSH_WAIT_END) &&
             (int32_t)(now - pushTimerMs) >= 0) {
    if (++pushRetries < 3) {
      if (pushState == PUSH_WAIT_BEGIN) pushState = PUSH_SEND_BEGIN;
      else if (pushState == PUSH_WAIT_BATCH) pushState = PUSH_SEND_BATCH;
      else pushState = PUSH_SEND_END;
    } else {
      pushState = PUSH_IDLE;
      pushMsg = "Hub timeout — still queued for next poll";
      Serial1.printf("Q%04x\n", pushAddr);
    }
  }
}

static void startWifiStack() {
  prefs.begin("uu340", true);
  savedSsid = prefs.getString("ssid", "");
  savedPass = prefs.getString("pass", "");
  prefs.end();

  WiFi.setHostname(MDNS_NAME);
  if (savedSsid.length() > 0) {
    WiFi.mode(WIFI_AP_STA);
    WiFi.softAP(AP_SSID, AP_PASS);
    apRunning = true;
    WiFi.begin(savedSsid.c_str(), savedPass.c_str());
    staTrying = true;
    staStartMs = millis();
  } else {
    WiFi.mode(WIFI_AP);
    WiFi.softAP(AP_SSID, AP_PASS);
    apRunning = true;
    staTrying = false;
  }
  dnsServer.start(53, "*", WiFi.softAPIP());
  tcpHubServer.begin();
  tcpHubServer.setNoDelay(true);

  httpServer.on("/", HTTP_GET, []() {
    httpServer.send_P(200, "text/html; charset=utf-8", MOBILE_HTML);
  });
  httpServer.on("/api/status", HTTP_GET, []() {
    bool tcpOn = tcpHubClient && tcpHubClient.connected();
    const char* mode = bridgeMode ? "usb-bridge" : (tcpOn ? "tcp-bridge" : "standalone");
    String staIp = (WiFi.status() == WL_CONNECTED) ? WiFi.localIP().toString() : "";
    String apIp = apRunning ? WiFi.softAPIP().toString() : "";
    String pState = "idle";
    String pMsg = pushMsg;
    int pPct = pushPct;
    if (pushState != PUSH_IDLE) {
      pState = "sending";
    } else {
      int qCount = 0;
      for (int i = 0; i < MAX_QUEUE; i++) if (imgQueue[i].used) qCount++;
      if (qCount > 0) {
        pState = "queued";
        if (pMsg.isEmpty()) pMsg = "Queued — tap NFC or wait for check-in";
      } else if (pushDoneMs > 0 && millis() - pushDoneMs < 25000) {
        pState = "done";
      }
    }
    String j = "{\"hubOnline\":";
    j += hubOnline ? "true" : "false";
    j += ",\"mode\":\""; j += mode;
    j += "\",\"wifiSsid\":\""; j += savedSsid;
    j += "\",\"staIp\":\""; j += staIp;
    j += "\",\"apIp\":\""; j += apIp;
    j += "\",\"mdns\":\"http://uu340.local/\",\"hubPins\":{\"pwr\":";
    j += (hubPinPwr || bridgeMode || tcpOn) ? "true" : "false";
    j += ",\"gnd\":"; j += (hubPinGnd || bridgeMode || tcpOn) ? "true" : "false";
    j += ",\"rx\":";  j += (hubPinRx  || bridgeMode || tcpOn) ? "true" : "false";
    j += ",\"tx\":";  j += (hubPinTx  || bridgeMode || tcpOn) ? "true" : "false";
    j += ",\"pong\":"; j += hubOnline ? "true" : "false";
    j += ",\"d5Mv\":"; j += String(hubD5Mv);
    j += ",\"d6Hi\":"; j += String(hubD6Hi);
    j += ",\"rttMs\":"; j += String(hubRttMs);
    j += "},\"tags\":[";
    uint32_t now = millis();
    for (int i = 0; i < seenTagCount; i++) {
      if (i) j += ',';
      char tb[96];
      snprintf(tb, sizeof(tb), "{\"id\":\"%04x\",\"rssi\":%d,\"age\":%lu,\"polls\":%lu}",
               seenTags[i].addr, seenTags[i].rssi,
               (unsigned long)((now - seenTags[i].lastSeenMs) / 1000u),
               (unsigned long)seenTags[i].polls);
      j += tb;
    }
    j += "],\"push\":{\"state\":\""; j += pState;
    j += "\",\"pct\":"; j += String(pPct);
    j += ",\"msg\":\"";
    for (size_t i = 0; i < pMsg.length(); i++) {
      char c = pMsg[i];
      j += (c == '"' || c == '\\') ? '\'' : c;
    }
    j += "\"}}";
    httpServer.send(200, "application/json", j);
  });
  httpServer.on("/api/ping", HTTP_POST, []() {
    if (!bridgeMode && !(tcpHubClient && tcpHubClient.connected())) hubInitUS();
    httpServer.send(200, "application/json", "{\"ok\":true}");
  });
  httpServer.on("/api/queue", HTTP_POST, []() {
    String tagStr = httpServer.arg("tag");
    unsigned addr = 0;
    if (tagStr.length() == 0 || sscanf(tagStr.c_str(), "%4x", &addr) != 1 || addr == 0) {
      httpServer.send(400, "application/json", "{\"ok\":false,\"msg\":\"Invalid tag ID\"}");
      return;
    }
    int slot = allocQueueSlot(uint16_t(addr));
    size_t got = 0;
    if (!decodeBase64(httpServer.arg("plain"), imgQueue[slot].data, IMAGE_BYTES, &got) || got != IMAGE_BYTES) {
      httpServer.send(400, "application/json", "{\"ok\":false,\"msg\":\"Bad image payload\"}");
      return;
    }
    imgQueue[slot].used = true;
    imgQueue[slot].addr = uint16_t(addr);
    pushPct = 5;
    char msg[96];
    snprintf(msg, sizeof(msg), "Queued for #%04X — tap iPhone NFC on tag or wait for check-in", uint16_t(addr));
    pushMsg = msg;
    if (!bridgeMode && !(tcpHubClient && tcpHubClient.connected())) {
      ensureHubUart(115200);
      Serial1.printf("Q%04x\n", uint16_t(addr));
    }
    httpServer.send(200, "application/json", String("{\"ok\":true,\"msg\":\"") + msg + "\"}");
  });
  httpServer.on("/api/wifi", HTTP_POST, []() {
    String ssid = httpServer.arg("ssid");
    String pass = httpServer.arg("pass");
    prefs.begin("uu340", false);
    prefs.putString("ssid", ssid);
    prefs.putString("pass", pass);
    prefs.end();
    savedSsid = ssid;
    savedPass = pass;
    if (ssid.length() > 0) {
      WiFi.mode(WIFI_AP_STA);
      WiFi.begin(ssid.c_str(), pass.c_str());
      staTrying = true;
      staStartMs = millis();
      httpServer.send(200, "application/json", "{\"ok\":true,\"msg\":\"Connecting to " + ssid + "… Check http://uu340.local in ~5 s!\"}");
    } else {
      WiFi.disconnect(true);
      WiFi.mode(WIFI_AP);
      staTrying = false;
      httpServer.send(200, "application/json", "{\"ok\":true,\"msg\":\"Cleared home Wi-Fi · Hotspot UU340-Hub active\"}");
    }
  });
  httpServer.onNotFound([]() {
    httpServer.sendHeader("Location", String("http://") + WiFi.softAPIP().toString() + "/", true);
    httpServer.send(302, "text/plain", "");
  });
  httpServer.begin();
}

static void stepNetworkAndHub() {
  if (staTrying) {
    if (WiFi.status() == WL_CONNECTED) {
      staTrying = false;
      if (!mdnsStarted) {
        mdnsStarted = MDNS.begin(MDNS_NAME);
        if (mdnsStarted) {
          MDNS.addService("http", "tcp", 80);
          MDNS.addService("uu340hub", "tcp", TCP_HUB_PORT);
        }
      }
    } else if (millis() - staStartMs > 15000) {
      // Stop background STA scan churn so AP UU340-Hub stays rock-solid when away from home
      WiFi.disconnect(false);
      WiFi.mode(WIFI_AP);
      staTrying = false;
    }
  } else if (WiFi.status() == WL_CONNECTED && !mdnsStarted) {
    mdnsStarted = MDNS.begin(MDNS_NAME);
    if (mdnsStarted) {
      MDNS.addService("http", "tcp", 80);
      MDNS.addService("uu340hub", "tcp", TCP_HUB_PORT);
    }
  }

  dnsServer.processNextRequest();
  httpServer.handleClient();

  if (bridgeMode) return;

  // Accept Wireless Mac/PC TCP Hub Bridge (:3400)
  if (tcpHubServer.hasClient()) {
    hubSilencedUntilMs = 0;
    releaseAllPins();
    if (tcpHubClient && tcpHubClient.connected()) tcpHubClient.stop();
    tcpHubClient = tcpHubServer.accept();
    tcpHubClient.setNoDelay(true);
    pushState = PUSH_IDLE;
    tcpUartLineLen = 0;
    ensureHubUart(115200);
  }

  if (tcpHubClient) {
    if (tcpHubClient.connected()) {
      int availNet = tcpHubClient.available();
      if (availNet > 0) {
        int n = tcpHubClient.read(bridgeBuf, min(availNet, (int)sizeof(bridgeBuf)));
        if (n > 0) Serial1.write(bridgeBuf, n);
      }
      int availUart = Serial1.available();
      if (availUart > 0) {
        int n = Serial1.readBytes(bridgeBuf, min(availUart, (int)sizeof(bridgeBuf)));
        if (n > 0) {
          tcpHubClient.write(bridgeBuf, n);
          // Track Galileo fastbaud negotiation (OK baud 460800 / OK baud 115200) over TCP!
          for (int i = 0; i < n; i++) {
            char c = char(bridgeBuf[i]);
            if (c == '\r') continue;
            if (c == '\n') {
              tcpUartLine[tcpUartLineLen] = '\0';
              if (strncmp(tcpUartLine, "OK baud 460800", 14) == 0) {
                delay(5);
                ensureHubUart(460800);
              } else if (strncmp(tcpUartLine, "OK baud 115200", 14) == 0) {
                delay(5);
                ensureHubUart(115200);
              }
              tcpUartLineLen = 0;
            } else if (tcpUartLineLen < sizeof(tcpUartLine) - 1) {
              tcpUartLine[tcpUartLineLen++] = c;
            }
          }
        }
      }
      return;
    } else {
      tcpHubClient.stop();
      if (hubUartBaud != 115200) {
        Serial1.print("H1\n");
        Serial1.flush();
        delay(25);
        ensureHubUart(115200);
      }
    }
  }

  stepStandaloneHub();
}

// ── AXSDB Flasher Core (hardware-verified 4x turbo timing on D7..D10) ──

static inline void spinCycles(unsigned n) {
  for (volatile unsigned i = 0; i < n; i++) __asm__ __volatile__("nop");
}

static void releaseAllPins() {
  for (int p : {PIN_RST_N, PIN_DBG_EN, PIN_DATA, PIN_CLK}) pinMode(p, INPUT);
  wireActive = false;
  dataIsOut = false;
  curMask = MASK_RST_N | MASK_PB3;
}

static inline void ensureClockLow() {
  if (!wireActive) {
    digitalWrite(PIN_CLK, LOW);
    pinMode(PIN_CLK, OUTPUT);
    pinMode(PIN_DATA, INPUT_PULLUP);
    GPIO.out_w1ts = 1UL << PIN_DATA;
    wireActive = true;
    dataIsOut = false;
    delayMicroseconds(2);
  }
}

static inline void setDataOutHigh() {
  ensureClockLow();
  if (!dataIsOut) {
    constexpr uint32_t datBit = 1UL << PIN_DATA;
    GPIO.out_w1ts = datBit;
    GPIO.enable_w1ts = datBit;
    dataIsOut = true;
    spinCycles(txNops);
  }
}

static inline void setDataInPullup() {
  ensureClockLow();
  if (dataIsOut) {
    constexpr uint32_t datBit = 1UL << PIN_DATA;
    GPIO.enable_w1tc = datBit;
    dataIsOut = false;
    if (rxTurnUs) delayMicroseconds(rxTurnUs);
  }
}

static inline void clockOutBit(int bit) {
  constexpr uint32_t clkBit = 1UL << PIN_CLK;
  constexpr uint32_t datBit = 1UL << PIN_DATA;
  if (bit) {
    GPIO.out_w1ts = clkBit | datBit;
  } else {
    GPIO.out_w1ts = clkBit;
    GPIO.out_w1tc = datBit;
  }
  spinCycles(txNops);
  GPIO.out_w1tc = clkBit;
  spinCycles(txNops);
}

static inline int clockInBit() {
  constexpr uint32_t clkBit = 1UL << PIN_CLK;
  GPIO.out_w1ts = clkBit;
  spinCycles(24);
  GPIO.out_w1tc = clkBit;
  spinCycles(rxSpin);
  return (GPIO.in >> PIN_DATA) & 1;
}

static void wireSendByte(uint8_t value) {
  setDataOutHigh();
  uint16_t bits = 0x803Fu | (uint16_t(value) << 7);
  for (int i = 0; i < 16; i++) clockOutBit((bits >> i) & 1);
}

static const char *wireReadReply(uint16_t timeoutClocks, uint8_t *out, bool *timedOut = nullptr) {
  setDataInPullup();
  if (timedOut) *timedOut = false;
  int bit = 1;
  uint16_t i = 0;
  for (; i < timeoutClocks; i++) {
    bit = clockInBit();
    if (!bit) break;
  }
  if (bit) {
    if (timedOut) *timedOut = true;
    return "target reply timeout";
  }
  uint8_t val = 0;
  for (int b = 0; b < 8; b++) {
    if (clockInBit()) val |= (1u << b);
  }
  int stopBit = clockInBit();
  if (!stopBit) return "target reply has a zero stop bit";
  *out = val;
  return nullptr;
}

static const char *transport_send(const uint8_t *data, size_t len) {
  if (!data || !len || len > MAX_SEND_BYTES) return "invalid send length";
  for (size_t i = 0; i < len; i++) wireSendByte(data[i]);
  setDataInPullup();
  return nullptr;
}

static const char *transport_read(uint32_t clocks, uint8_t *out, size_t *outLen) {
  if (!clocks || (clocks & 31u) || clocks > MAX_READ_CLOCKS) return "invalid read clock count";
  setDataInPullup();
  size_t bytes = clocks / 8u;
  memset(out, 0, bytes);
  for (uint32_t i = 0; i < clocks; i++) {
    if (clockInBit()) out[i >> 3] |= (1u << (i & 7u));
  }
  *outLen = bytes;
  return nullptr;
}

static const char *transport_idle(uint32_t clocks, bool driveHigh) {
  if (!clocks || clocks > MAX_IDLE_CLOCKS) return "invalid idle clock count";
  constexpr uint32_t clkBit = 1UL << PIN_CLK;
  if (driveHigh) {
    setDataOutHigh();
    for (uint32_t i = 0; i < clocks; i++) clockOutBit(1);
    setDataInPullup();
  } else {
    setDataInPullup();
    for (uint32_t i = 0; i < clocks; i++) {
      GPIO.out_w1ts = clkBit;
      spinCycles(idleNops);
      GPIO.out_w1tc = clkBit;
      spinCycles(idleNops);
      if ((i & 0x3FFFu) == 0x3FFFu) yield();
    }
  }
  return nullptr;
}

static const char *transport_set_pins(uint8_t mask) {
  bool prevEn = (curMask & MASK_DBG_EN) != 0;
  bool prevRst = (curMask & MASK_RST_N) != 0;
  bool nextEn = (mask & MASK_DBG_EN) != 0;
  bool nextRst = (mask & MASK_RST_N) != 0;
  bool wakePulse = (!prevEn && nextEn && nextRst && ((mask & MASK_PB3) == 0));

  if (wakePulse) {
    digitalWrite(PIN_DBG_EN, LOW);
    pinMode(PIN_DBG_EN, OUTPUT);
    digitalWrite(PIN_RST_N, LOW);
    pinMode(PIN_RST_N, OUTPUT_OPEN_DRAIN);
    digitalWrite(PIN_CLK, LOW);
    pinMode(PIN_CLK, OUTPUT);
    pinMode(PIN_DATA, INPUT_PULLUP);
    wireActive = true;
    dataIsOut = false;
    delay(8);

    digitalWrite(PIN_RST_N, HIGH);
    int waited = 0;
    while (!digitalRead(PIN_RST_N) && waited < 5000) {
      delayMicroseconds(50);
      waited += 50;
    }
    if (!digitalRead(PIN_RST_N)) {
      releaseAllPins();
      return "RESET_N stuck low after release";
    }
    digitalWrite(PIN_DBG_EN, HIGH);
    delayMicroseconds(100);
    if (!digitalRead(PIN_DATA)) {
      releaseAllPins();
      return "DBG_DATA stuck low after DBG_EN high (check D8/A4)";
    }
    wireSendByte(0xFF);
    setDataInPullup();
  } else {
    if (nextRst != prevRst) {
      if (nextRst) {
        digitalWrite(PIN_RST_N, HIGH);
        pinMode(PIN_RST_N, INPUT);
      } else {
        digitalWrite(PIN_RST_N, LOW);
        pinMode(PIN_RST_N, OUTPUT_OPEN_DRAIN);
      }
    }
    if (nextEn != prevEn) {
      digitalWrite(PIN_DBG_EN, nextEn ? HIGH : LOW);
      pinMode(PIN_DBG_EN, OUTPUT);
    }
    if (!nextEn) {
      pinMode(PIN_DATA, INPUT);
      pinMode(PIN_CLK, INPUT);
      wireActive = false;
      dataIsOut = false;
    } else {
      ensureClockLow();
    }
  }
  curMask = mask;
  return nullptr;
}

static const char *transport_disconnect() {
  if (curMask & MASK_DBG_EN) {
    pinMode(PIN_RST_N, OUTPUT_OPEN_DRAIN);
    digitalWrite(PIN_RST_N, LOW);
    pinMode(PIN_DBG_EN, OUTPUT);
    digitalWrite(PIN_DBG_EN, LOW);
    pinMode(PIN_DATA, INPUT);
    pinMode(PIN_CLK, INPUT);
    delay(8);
  }
  releaseAllPins();
  return nullptr;
}

static const char *fast_exchange(const uint8_t *tx, size_t txLen,
                                 uint8_t expectedReplies, uint16_t timeoutClocks,
                                 uint8_t *rx, size_t *rxLen) {
  if (!tx || !txLen || txLen > MAX_SEND_BYTES) return "invalid send length";
  if (expectedReplies != 0xFFu && expectedReplies > 16u) return "invalid expected reply count";
  if (!timeoutClocks) timeoutClocks = REPLY_TIMEOUT_CLKS;

  for (size_t i = 0; i < txLen; i++) wireSendByte(tx[i]);
  setDataInPullup();

  if (expectedReplies == 0u) {
    if (rxLen) *rxLen = 0;
    return nullptr;
  }

  if (expectedReplies == 0xFFu) {
    const char *err = wireReadReply(timeoutClocks, &rx[0]);
    if (err) return err;
    bool timedOut = false;
    err = wireReadReply(AUTO_TAIL_CLKS, &rx[1], &timedOut);
    if (timedOut) {
      if (rxLen) *rxLen = 1;
      return nullptr;
    }
    if (err) return err;
    if (rxLen) *rxLen = 2;
    return nullptr;
  }

  for (uint8_t i = 0; i < expectedReplies; i++) {
    const char *err = wireReadReply(timeoutClocks, &rx[i]);
    if (err) return err;
  }
  if (rxLen) *rxLen = expectedReplies;
  return nullptr;
}

static inline const char *ax_cmd1(uint8_t op, uint8_t *reply) {
  return fast_exchange(&op, 1u, 1u, REPLY_TIMEOUT_CLKS, reply, nullptr);
}
static inline const char *ax_cmd2_ack(uint8_t b0, uint8_t b1) {
  uint8_t tx[2] = {b0, b1}, rx[1];
  const char *err = fast_exchange(tx, 2u, 1u, REPLY_TIMEOUT_CLKS, rx, nullptr);
  return err ? err : (rx[0] == 0x01u ? nullptr : "unexpected target ack");
}
static inline const char *ax_exec1_ack(uint8_t ins0) {
  uint8_t tx[2] = {AX_OP_EXEC_INSTR1, ins0}, rx[1];
  const char *err = fast_exchange(tx, 2u, 1u, REPLY_TIMEOUT_CLKS, rx, nullptr);
  return err ? err : (rx[0] == 0x01u ? nullptr : "unexpected instruction ack");
}
static inline const char *ax_exec2_ack(uint8_t ins0, uint8_t ins1) {
  uint8_t tx[3] = {AX_OP_EXEC_INSTR2, ins0, ins1}, rx[1];
  const char *err = fast_exchange(tx, 3u, 1u, REPLY_TIMEOUT_CLKS, rx, nullptr);
  return err ? err : (rx[0] == 0x01u ? nullptr : "unexpected instruction ack");
}
static inline const char *ax_exec2_val(uint8_t ins0, uint8_t ins1, uint8_t *val) {
  uint8_t tx[3] = {AX_OP_EXEC_INSTR2, ins0, ins1}, rx[2];
  const char *err = fast_exchange(tx, 3u, 2u, REPLY_TIMEOUT_CLKS, rx, nullptr);
  if (err) return err;
  if (rx[1] != 0x01u) return "unexpected WBTEST reply";
  *val = rx[0];
  return nullptr;
}
static inline const char *ax_exec3_ack(uint8_t ins0, uint8_t ins1, uint8_t ins2) {
  uint8_t tx[4] = {AX_OP_EXEC_INSTR3, ins0, ins1, ins2}, rx[1];
  const char *err = fast_exchange(tx, 4u, 1u, REPLY_TIMEOUT_CLKS, rx, nullptr);
  return err ? err : (rx[0] == 0x01u ? nullptr : "unexpected instruction ack");
}
static inline const char *ax_exec3_val(uint8_t ins0, uint8_t ins1, uint8_t ins2, uint8_t *val) {
  uint8_t tx[4] = {AX_OP_EXEC_INSTR3, ins0, ins1, ins2}, rx[2];
  const char *err = fast_exchange(tx, 4u, 2u, REPLY_TIMEOUT_CLKS, rx, nullptr);
  if (err) return err;
  if (rx[1] != 0x01u) return "unexpected WBTEST reply";
  *val = rx[0];
  return nullptr;
}
static inline const char *ax_read_direct(uint8_t addr, uint8_t *val) {
  return ax_exec3_val(0x85u, addr, AX_SFR_WBTEST, val);
}
static inline const char *ax_write_direct(uint8_t addr, uint8_t val) {
  return ax_exec3_ack(0x75u, addr, val);
}

static const char *ax_require_flash_unlocked() {
  uint8_t status = 0;
  const char *err = ax_read_direct(AX_SFR_NVSTATUS, &status);
  if (err) return err;
  if (!(status & AX_NV_UNLOCK)) {
    err = ax_write_direct(AX_SFR_NVKEY, 0x41u);
    if (!err) err = ax_write_direct(AX_SFR_NVKEY, 0x78u);
    if (!err) err = ax_read_direct(AX_SFR_NVSTATUS, &status);
    if (err) return err;
  }
  return (status & AX_NV_UNLOCK) ? nullptr : "the flash controller is locked (NVUNLOCK is clear)";
}

static const char *ax_wait_flash() {
  unsigned long start = millis();
  uint8_t status = 0;
  uint32_t polls = 0;
  for (;;) {
    const char *err = ax_read_direct(AX_SFR_NVSTATUS, &status);
    if (err) return err;
    if (!(status & AX_NV_UNLOCK)) return "the flash controller lost NVUNLOCK during the operation";
    if (!(status & AX_NV_BUSY)) return nullptr;
    if (millis() - start >= FLASH_TIMEOUT_MS) return "timed out waiting for NVBUSY to clear";
    if ((++polls & 15u) == 0u) yield();
  }
}

static const char *transport_batch(const uint8_t *cmds, size_t cmdsLen,
                                   uint8_t *out, size_t outCap, size_t *outLen) {
  size_t pos = 0, outPos = 0;
  while (pos < cmdsLen) {
    if (pos + 2u > cmdsLen) return "truncated batch header";
    uint8_t txLen = cmds[pos++];
    uint8_t ctrl = cmds[pos++];
    if (!txLen || txLen > MAX_SEND_BYTES || pos + txLen > cmdsLen) return "invalid batch command length";
    uint8_t expRx = ctrl & BATCH_COUNT_MASK;
    bool checkAck = (ctrl & BATCH_CHECK_ACK) != 0;
    bool omit = (ctrl & BATCH_OMIT_REPLY) != 0;
    if (checkAck && expRx == 0) return "batch check-ack requires at least one reply byte";
    uint8_t rx[16];
    size_t got = 0;
    const char *err = fast_exchange(&cmds[pos], txLen, expRx, REPLY_TIMEOUT_CLKS, rx, &got);
    pos += txLen;
    if (err) return err;
    size_t emit = 0;
    if (checkAck) {
      if (rx[got - 1u] != 0x01u) return "unexpected batch command ack";
      emit = omit ? 0 : (got - 1u);
    } else {
      emit = omit ? 0 : got;
    }
    if (outPos + emit > outCap) return "batch response overflow";
    for (size_t i = 0; i < emit; i++) out[outPos++] = rx[i];
  }
  *outLen = outPos;
  return nullptr;
}

static const char *transport_read_code(uint16_t addr, uint16_t length, uint8_t *out) {
  if (!length || length > BIN_MAX_PAYLOAD || (uint32_t)addr + length > 0x10000u) return "invalid code read range";
  uint8_t savedPcH = 0, savedPcL = 0, savedAcc = 0, savedCfg = 0;
  const char *err = ax_cmd1(AX_OP_READ_PC_H, &savedPcH);
  if (!err) err = ax_cmd1(AX_OP_READ_PC_L, &savedPcL);
  if (!err) err = ax_read_direct(AX_SFR_ACC, &savedAcc);
  if (!err) err = ax_read_direct(AX_SFR_CODECONFIG, &savedCfg);
  if (err) return err;

  err = ax_write_direct(AX_SFR_CODECONFIG, uint8_t((savedCfg & 0xF0u) | 0x10u));
  for (uint16_t i = 0; !err && i < length; i++) {
    uint16_t cur = addr + i;
    err = ax_cmd2_ack(AX_OP_WRITE_PC_L, uint8_t(cur & 0xFFu));
    if (!err) err = ax_cmd2_ack(AX_OP_WRITE_PC_H, uint8_t(cur >> 8));
    if (!err) err = ax_exec1_ack(0x83u);
    if (!err) err = ax_exec2_val(0xF5u, AX_SFR_WBTEST, &out[i]);
    if ((i & 63u) == 63u) yield();
  }
  const char *r1 = ax_write_direct(AX_SFR_ACC, savedAcc);
  const char *r2 = ax_cmd2_ack(AX_OP_WRITE_PC_L, savedPcL);
  const char *r3 = ax_cmd2_ack(AX_OP_WRITE_PC_H, savedPcH);
  const char *r4 = ax_write_direct(AX_SFR_CODECONFIG, savedCfg);
  if (!err) err = r1 ? r1 : (r2 ? r2 : (r3 ? r3 : r4));
  return err;
}

static const char *transport_read_xram(uint16_t addr, uint16_t length, uint8_t *out) {
  if (!length || length > BIN_MAX_PAYLOAD || (uint32_t)addr + length > 0x10000u) return "invalid xram read range";
  uint8_t dps = 0, savedDpl = 0, savedDph = 0, savedAcc = 0;
  const char *err = ax_read_direct(AX_SFR_DPS, &dps);
  uint8_t dplReg = (dps & 1u) ? AX_SFR_DPL1 : AX_SFR_DPL;
  uint8_t dphReg = (dps & 1u) ? AX_SFR_DPH1 : AX_SFR_DPH;
  if (!err) err = ax_read_direct(dplReg, &savedDpl);
  if (!err) err = ax_read_direct(dphReg, &savedDph);
  if (!err) err = ax_read_direct(AX_SFR_ACC, &savedAcc);
  if (err) return err;

  err = ax_exec3_ack(0x90u, uint8_t(addr >> 8), uint8_t(addr & 0xFFu));
  for (uint16_t i = 0; !err && i < length; i++) {
    err = ax_exec1_ack(0xE0u);
    if (!err) err = ax_exec2_val(0xF5u, AX_SFR_WBTEST, &out[i]);
    if (!err && i + 1u < length) err = ax_exec1_ack(0xA3u);
    if ((i & 63u) == 63u) yield();
  }
  const char *r1 = ax_write_direct(dplReg, savedDpl);
  const char *r2 = ax_write_direct(dphReg, savedDph);
  const char *r3 = ax_write_direct(AX_SFR_ACC, savedAcc);
  if (!err) err = r1 ? r1 : (r2 ? r2 : r3);
  return err;
}

static const char *transport_write_xram(uint16_t addr, const uint8_t *data, uint16_t length) {
  if (!data || !length || (uint32_t)addr + length > 0x10000u) return "invalid xram write range";
  uint8_t dps = 0, savedDpl = 0, savedDph = 0, savedAcc = 0;
  const char *err = ax_read_direct(AX_SFR_DPS, &dps);
  uint8_t dplReg = (dps & 1u) ? AX_SFR_DPL1 : AX_SFR_DPL;
  uint8_t dphReg = (dps & 1u) ? AX_SFR_DPH1 : AX_SFR_DPH;
  if (!err) err = ax_read_direct(dplReg, &savedDpl);
  if (!err) err = ax_read_direct(dphReg, &savedDph);
  if (!err) err = ax_read_direct(AX_SFR_ACC, &savedAcc);
  if (err) return err;

  err = ax_exec3_ack(0x90u, uint8_t(addr >> 8), uint8_t(addr & 0xFFu));
  int lastAcc = -1;
  for (uint16_t i = 0; !err && i < length; i++) {
    if (data[i] != lastAcc) { err = ax_exec2_ack(0x74u, data[i]); lastAcc = data[i]; }
    if (!err) err = ax_exec1_ack(0xF0u);
    if (!err && i + 1u < length) err = ax_exec1_ack(0xA3u);
    if ((i & 63u) == 63u) yield();
  }
  const char *r1 = ax_write_direct(dplReg, savedDpl);
  const char *r2 = ax_write_direct(dphReg, savedDph);
  const char *r3 = ax_write_direct(AX_SFR_ACC, savedAcc);
  if (!err) err = r1 ? r1 : (r2 ? r2 : r3);
  return err;
}

static const char *transport_read_iram(uint8_t addr, uint16_t length, uint8_t *out) {
  if (!length || (uint32_t)addr + length > 0x100u) return "invalid iram read range";
  const char *err = nullptr;
  uint16_t i = 0;
  while (!err && i < length && (uint16_t)addr + i < 0x80u) {
    err = ax_read_direct(uint8_t(addr + i), &out[i]);
    i++;
  }
  if (!err && i < length) {
    uint8_t psw = 0, savedR0 = 0;
    err = ax_read_direct(AX_SFR_PSW, &psw);
    uint8_t r0Addr = psw & 0x18u;
    if (!err) err = ax_read_direct(r0Addr, &savedR0);
    if (!err) {
      err = ax_exec2_ack(0x78u, uint8_t(addr + i));
      for (; !err && i < length; i++) {
        err = ax_exec2_val(0x86u, AX_SFR_WBTEST, &out[i]);
        if (!err && i + 1u < length) err = ax_exec1_ack(0x08u);
      }
      const char *r = ax_write_direct(r0Addr, savedR0);
      if (!err) err = r;
    }
  }
  return err;
}

static const char *transport_write_iram(uint8_t addr, const uint8_t *data, uint16_t length) {
  if (!data || !length || (uint32_t)addr + length > 0x100u) return "invalid iram write range";
  const char *err = nullptr;
  uint16_t i = 0;
  while (!err && i < length && (uint16_t)addr + i < 0x80u) {
    err = ax_write_direct(uint8_t(addr + i), data[i]);
    i++;
  }
  if (!err && i < length) {
    uint8_t psw = 0, savedR0 = 0;
    err = ax_read_direct(AX_SFR_PSW, &psw);
    uint8_t r0Addr = psw & 0x18u;
    if (!err) err = ax_read_direct(r0Addr, &savedR0);
    if (!err) {
      err = ax_exec2_ack(0x78u, uint8_t(addr + i));
      for (; !err && i < length; i++) {
        err = ax_exec2_ack(0x76u, data[i]);
        if (!err && i + 1u < length) err = ax_exec1_ack(0x08u);
      }
      const char *r = ax_write_direct(r0Addr, savedR0);
      if (!err) err = r;
    }
  }
  return err;
}

static const char *transport_read_sfr(uint8_t addr, uint8_t length, uint8_t *out) {
  if (addr < 0x80u || !length || (uint16_t)addr + length > 0x100u) return "invalid sfr read range";
  const char *err = nullptr;
  for (uint8_t i = 0; !err && i < length; i++) err = ax_read_direct(uint8_t(addr + i), &out[i]);
  return err;
}

static const char *transport_write_sfr(uint8_t addr, const uint8_t *data, uint8_t length) {
  if (!data || addr < 0x80u || !length || (uint16_t)addr + length > 0x100u) return "invalid sfr write range";
  const char *err = nullptr;
  for (uint8_t i = 0; !err && i < length; i++) err = ax_write_direct(uint8_t(addr + i), data[i]);
  return err;
}

static const char *transport_flash_erase_page(uint16_t addr) {
  if (addr & 0x03FFu) return "a flash page address must be 1 KiB aligned";
  const char *err = ax_require_flash_unlocked();
  if (!err) err = ax_write_direct(AX_SFR_NVADDR1, uint8_t(addr >> 8));
  if (!err) err = ax_write_direct(AX_SFR_NVADDR0, uint8_t(addr & 0xFFu));
  if (!err) err = ax_write_direct(AX_SFR_NVDATA1, 0u);
  if (!err) err = ax_write_direct(AX_SFR_NVDATA0, 0u);
  if (!err) err = ax_write_direct(AX_SFR_NVSTATUS, AX_NV_CMD_PAGE_ERASE);
  if (!err) err = ax_wait_flash();
  return err;
}

static const char *transport_flash_program(uint16_t addr, const uint8_t *data,
                                           uint16_t length, uint16_t *writtenOut) {
  if ((addr & 1u) || (length & 1u) || (uint32_t)addr + length > 0x10000u)
    return "flash words require an even address and even byte count";
  bool hasData = false;
  for (uint16_t i = 0; i < length; i += 2u) {
    if (data[i] != 0xFFu || data[i + 1u] != 0xFFu) { hasData = true; break; }
  }
  if (!hasData) { if (writtenOut) *writtenOut = 0; return nullptr; }

  uint8_t savedCfg = 0;
  const char *err = ax_require_flash_unlocked();
  if (!err) err = ax_read_direct(AX_SFR_CODECONFIG, &savedCfg);
  if (err) return err;

  err = ax_write_direct(AX_SFR_CODECONFIG, 0xD0u);
  uint16_t written = 0;
  int lastAh = -1, lastDh = -1, lastDl = -1;
  for (uint16_t off = 0; !err && off < length; off += 2u) {
    uint8_t lo = data[off], hi = data[off + 1u];
    if (lo == 0xFFu && hi == 0xFFu) continue;
    uint16_t cur = addr + off;
    uint8_t ah = uint8_t(cur >> 8), al = uint8_t(cur & 0xFFu);
    if (ah != lastAh) { err = ax_write_direct(AX_SFR_NVADDR1, ah); lastAh = ah; }
    if (!err) err = ax_write_direct(AX_SFR_NVADDR0, al);
    if (!err && hi != lastDh) { err = ax_write_direct(AX_SFR_NVDATA1, hi); lastDh = hi; }
    if (!err && lo != lastDl) { err = ax_write_direct(AX_SFR_NVDATA0, lo); lastDl = lo; }
    if (!err) err = ax_write_direct(AX_SFR_NVSTATUS, AX_NV_CMD_WORD_WRITE);
    if (!err) {
      delayMicroseconds(18);
      err = ax_wait_flash();
    }
    if (!err) written++;
    if ((written & 255u) == 0u) yield();
  }
  const char *r = ax_write_direct(AX_SFR_CODECONFIG, savedCfg);
  if (!err) err = r;
  if (!err && writtenOut) *writtenOut = written;
  return err;
}

static void handleAdcProbe() {
  releaseAllPins();
  int d7Hi = 0;
  for (int i = 0; i < 10; i++) { d7Hi += digitalRead(PIN_RST_N) ? 1 : 0; delayMicroseconds(200); }

  adc_oneshot_unit_handle_t unit = nullptr;
  adc_oneshot_unit_init_cfg_t init = {};
  init.unit_id = ADC_UNIT_1;
  esp_err_t err = adc_oneshot_new_unit(&init, &unit);
  adc_oneshot_chan_cfg_t cfg = {};
  cfg.bitwidth = ADC_BITWIDTH_12;
  cfg.atten = ADC_ATTEN_DB_12;
  int med[3] = {-1, -1, -1}, hi[3] = {-1, -1, -1};
  for (int i = 0; i < 3 && err == ESP_OK; i++) {
    auto ch = adc_channel_t(6 + i);
    err = adc_oneshot_config_channel(unit, ch, &cfg);
    adc_cali_curve_fitting_config_t fit = {};
    fit.unit_id = ADC_UNIT_1; fit.chan = ch; fit.atten = cfg.atten; fit.bitwidth = cfg.bitwidth;
    adc_cali_handle_t cal = nullptr;
    if (err == ESP_OK) err = adc_cali_create_scheme_curve_fitting(&fit, &cal);
    int v[9] = {};
    for (int j = -1; j < 9 && err == ESP_OK; j++) {
      int raw = 0;
      if (j >= 0) delayMicroseconds(2000);
      else delayMicroseconds(60);
      err = adc_oneshot_read(unit, ch, &raw);
      if (err == ESP_OK && j >= 0) err = adc_cali_raw_to_voltage(cal, raw, &v[j]);
    }
    if (cal) adc_cali_delete_scheme_curve_fitting(cal);
    if (err == ESP_OK) { std::sort(v, v + 9); med[i] = v[4]; hi[i] = v[8]; }
  }
  if (unit) adc_oneshot_del_unit(unit);
  for (int p : {PIN_DBG_EN, PIN_DATA, PIN_CLK}) { rtc_gpio_deinit(gpio_num_t(p)); pinMode(p, INPUT); }
  if (err != ESP_OK) {
    Serial.printf("ERR adc %d\n", int(err));
    return;
  }
  int up[3] = {1, 1, 1};
  const int pp[3] = {PIN_DBG_EN, PIN_DATA, PIN_CLK};
  for (int i = 0; i < 3; i++) {
    pinMode(pp[i], INPUT_PULLUP);
    delayMicroseconds(400);
    up[i] = digitalRead(pp[i]) ? 1 : 0;
    pinMode(pp[i], INPUT);
  }
  Serial.printf("OK D7=%d/10 D8=%d/%d D9=%d/%d D10=%d/%d UP=%d%d%d\n",
                d7Hi, med[0], hi[0], med[1], hi[1], med[2], hi[2], up[0], up[1], up[2]);
}

static void usbWriteAll(const uint8_t *data, size_t len) {
  size_t off = 0;
  unsigned long deadline = millis() + 1000;
  while (off < len && millis() < deadline) {
    size_t n = Serial.write(data + off, len - off);
    if (n) { off += n; deadline = millis() + 1000; }
    else yield();
  }
}

static bool usbReadExact(uint8_t *dst, size_t len, uint32_t timeoutMs) {
  unsigned long deadline = millis() + timeoutMs;
  size_t got = 0;
  while (got < len) {
    int avail = Serial.available();
    if (avail > 0) {
      size_t want = len - got;
      if ((size_t)avail < want) want = (size_t)avail;
      size_t n = Serial.readBytes(dst + got, want);
      got += n;
      deadline = millis() + timeoutMs;
    } else {
      if (millis() >= deadline) return false;
      yield();
    }
  }
  return true;
}

static void respondError(const char *msg) {
  Serial.printf("ERR %s\n", msg ? msg : "unknown error");
}

static void respondOk(const uint8_t *data, size_t len) {
  static const char hex[] = "0123456789abcdef";
  if (!len) { Serial.print("OK\n"); return; }
  Serial.print("OK ");
  for (size_t i = 0; i < len; i++) {
    char pair[2] = {hex[data[i] >> 4], hex[data[i] & 0x0Fu]};
    Serial.write(pair, 2);
  }
  Serial.write('\n');
}

static void respondBinOk(size_t payloadLen) {
  binTx[0] = BIN_MAGIC;
  binTx[1] = BIN_OK;
  binTx[2] = uint8_t(payloadLen & 0xFFu);
  binTx[3] = uint8_t(payloadLen >> 8);
  usbWriteAll(binTx, 4u + payloadLen);
}

static void respondBinErr(const char *msg) {
  const char *txt = msg ? msg : "unknown error";
  size_t len = strlen(txt);
  if (len > BIN_MAX_PAYLOAD) len = BIN_MAX_PAYLOAD;
  binTx[0] = BIN_MAGIC;
  binTx[1] = BIN_ERR;
  binTx[2] = uint8_t(len & 0xFFu);
  binTx[3] = uint8_t(len >> 8);
  memcpy(&binTx[4], txt, len);
  usbWriteAll(binTx, 4u + len);
}

static int hexVal(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return -1;
}

static bool parseHex(const char *s, uint8_t *out, size_t *len) {
  size_t d = strlen(s);
  if (!d || (d & 1u) || d / 2u > MAX_SEND_BYTES) return false;
  for (size_t i = 0; i < d; i += 2) {
    int hi = hexVal(s[i]), lo = hexVal(s[i + 1]);
    if (hi < 0 || lo < 0) return false;
    out[i >> 1] = uint8_t((hi << 4) | lo);
  }
  *len = d >> 1;
  return true;
}

static bool parseU32(const char *s, int base, uint32_t maxVal, uint32_t *out) {
  if (!s || !*s) return false;
  char *end = nullptr;
  errno = 0;
  unsigned long v = strtoul(s, &end, base);
  if (errno == ERANGE || *end || v > maxVal) return false;
  *out = uint32_t(v);
  return true;
}

static void handleBinary() {
  silenceHubPins(8000u);
  uint8_t hdr[3];
  if (!usbReadExact(hdr, 3, USB_RX_TIMEOUT_MS)) { respondBinErr("binary header timeout"); return; }
  uint8_t op = hdr[0];
  uint16_t length = uint16_t(hdr[1]) | (uint16_t(hdr[2]) << 8);
  if (length > BIN_MAX_PAYLOAD) { respondBinErr("binary payload exceeds maximum length"); return; }
  if (length && !usbReadExact(binRx, length, USB_RX_TIMEOUT_MS)) { respondBinErr("binary payload timeout"); return; }

  uint8_t *resp = &binTx[4];
  size_t respLen = 0;
  const char *err = nullptr;

  switch (op) {
    case BIN_OP_EXCHANGE:
      if (length < 4u) err = "exchange expects header and tx bytes";
      else err = fast_exchange(&binRx[3], length - 3u, binRx[0],
                               uint16_t(binRx[1]) | (uint16_t(binRx[2]) << 8), resp, &respLen);
      break;
    case BIN_OP_BATCH:
      err = transport_batch(binRx, length, resp, BIN_MAX_PAYLOAD, &respLen);
      break;
    case BIN_OP_READ_CODE:
      if (length != 4u) err = "read_code expects 4-byte addr/len";
      else {
        uint16_t addr = uint16_t(binRx[0]) | (uint16_t(binRx[1]) << 8);
        uint16_t count = uint16_t(binRx[2]) | (uint16_t(binRx[3]) << 8);
        err = transport_read_code(addr, count, resp);
        respLen = count;
      }
      break;
    case BIN_OP_READ_XRAM:
      if (length != 4u) err = "read_xram expects 4-byte addr/len";
      else {
        uint16_t addr = uint16_t(binRx[0]) | (uint16_t(binRx[1]) << 8);
        uint16_t count = uint16_t(binRx[2]) | (uint16_t(binRx[3]) << 8);
        err = transport_read_xram(addr, count, resp);
        respLen = count;
      }
      break;
    case BIN_OP_WRITE_XRAM:
      if (length < 3u) err = "write_xram expects addr and data";
      else err = transport_write_xram(uint16_t(binRx[0]) | (uint16_t(binRx[1]) << 8), &binRx[2], length - 2u);
      break;
    case BIN_OP_READ_IRAM:
      if (length != 3u) err = "read_iram expects addr and 16-bit len";
      else {
        uint16_t count = uint16_t(binRx[1]) | (uint16_t(binRx[2]) << 8);
        err = transport_read_iram(binRx[0], count, resp);
        respLen = count;
      }
      break;
    case BIN_OP_WRITE_IRAM:
      if (length < 2u) err = "write_iram expects addr and data";
      else err = transport_write_iram(binRx[0], &binRx[1], length - 1u);
      break;
    case BIN_OP_READ_SFR:
      if (length != 2u) err = "read_sfr expects addr and len";
      else { err = transport_read_sfr(binRx[0], binRx[1], resp); respLen = binRx[1]; }
      break;
    case BIN_OP_WRITE_SFR:
      if (length < 2u || length - 1u > 128u) err = "write_sfr expects addr and 1..128 bytes";
      else err = transport_write_sfr(binRx[0], &binRx[1], uint8_t(length - 1u));
      break;
    case BIN_OP_FLASH_ERASE_PAGE:
      if (length != 2u) err = "flash_erase_page expects 2-byte page address";
      else err = transport_flash_erase_page(uint16_t(binRx[0]) | (uint16_t(binRx[1]) << 8));
      break;
    case BIN_OP_FLASH_PROGRAM:
      if (length < 2u) err = "flash_program expects 2-byte address and word data";
      else {
        uint16_t written = 0;
        err = transport_flash_program(uint16_t(binRx[0]) | (uint16_t(binRx[1]) << 8),
                                      &binRx[2], length - 2u, &written);
        if (!err) { resp[0] = uint8_t(written & 0xFFu); resp[1] = uint8_t(written >> 8); respLen = 2; }
      }
      break;
    default:
      err = "unknown binary command";
      break;
  }

  if (err) respondBinErr(err);
  else respondBinOk(respLen);
}

static void handleAtomicConnect() {
  pinMode(PIN_DBG_EN, OUTPUT);
  digitalWrite(PIN_DBG_EN, LOW);
  pinMode(PIN_RST_N, OUTPUT_OPEN_DRAIN);
  digitalWrite(PIN_RST_N, LOW);
  digitalWrite(PIN_CLK, LOW);
  pinMode(PIN_CLK, OUTPUT);
  pinMode(PIN_DATA, INPUT_PULLUP);
  wireActive = true;
  dataIsOut = false;
  delay(10);

  digitalWrite(PIN_RST_N, HIGH);
  int waited = 0;
  while (!digitalRead(PIN_RST_N) && waited < 10000) {
    delayMicroseconds(50);
    waited += 50;
  }
  if (!digitalRead(PIN_RST_N)) {
    releaseAllPins();
    respondError("RESET_N stuck low after release");
    return;
  }
  digitalWrite(PIN_DBG_EN, HIGH);
  delayMicroseconds(100);
  int qLow = 0;
  for (int i = 0; i < 64; i++) { qLow += !digitalRead(PIN_DATA); delayMicroseconds(2); }
  if (qLow > 0) {
    releaseAllPins();
    respondError("DBG_DATA held low after DBG_EN (check D8/A4)");
    return;
  }
  curMask = MASK_RST_N | MASK_DBG_EN | MASK_DATA_PULL | MASK_PB3;

  wireSendByte(0xFF);
  transport_idle(15000, false);
  for (int i = 0; i < 16; i++) wireSendByte(0xFF);
  transport_idle(128, true);
  uint8_t resync[4] = {};
  size_t rlen = 0;
  transport_read(32, resync, &rlen);
  if ((resync[0] & resync[1] & resync[2] & resync[3]) != 0xFFu) {
    releaseAllPins();
    Serial.printf("ERR resync=%02X%02X%02X%02X (check D8/A4 contact)\n", resync[0], resync[1], resync[2], resync[3]);
    return;
  }
  uint8_t st[2] = {};
  const char *err = ax_cmd1(0x35u, &st[0]);
  if (!err) err = ax_cmd1(0x36u, &st[1]);
  if (err) {
    releaseAllPins();
    respondError(err);
    return;
  }
  respondOk(st, 2);
}

static void handleLine(char *text) {
  while (*text == ' ' || *text == '\t') text++;
  size_t len = strlen(text);
  while (len && (text[len - 1] == ' ' || text[len - 1] == '\t')) text[--len] = '\0';
  if (!*text) { respondError("empty command"); return; }

  char cmd = *text++;
  while (*text == ' ' || *text == '\t') text++;
  uint32_t num = 0;
  size_t n = 0;
  const char *err = nullptr;

  switch (cmd) {
    case 'W': {
      // Query or set Home Wi-Fi over USB:
      //   W               -> OK sta=<ip> ap=<ip> ssid=<ssid> mdns=uu340.local hub=<0|1> tcp=<0|1>
      //   W <ssid>\t<pass> -> save to NVS and connect
      if (!*text) {
        String staIp = (WiFi.status() == WL_CONNECTED) ? WiFi.localIP().toString() : "-";
        String apIp = apRunning ? WiFi.softAPIP().toString() : "-";
        String ss = savedSsid.length() ? savedSsid : "-";
        bool tcpOn = tcpHubClient && tcpHubClient.connected();
        Serial.printf("OK sta=%s ap=%s ssid=%s mdns=uu340.local hub=%d tcp=%d\n",
                      staIp.c_str(), apIp.c_str(), ss.c_str(), hubOnline ? 1 : 0, tcpOn ? 1 : 0);
        return;
      }
      char *tab = strchr(text, '\t');
      String ssid, pass;
      if (tab) {
        *tab = '\0';
        ssid = String(text);
        pass = String(tab + 1);
      } else {
        ssid = String(text);
        pass = "";
      }
      prefs.begin("uu340", false);
      prefs.putString("ssid", ssid);
      prefs.putString("pass", pass);
      prefs.end();
      savedSsid = ssid;
      savedPass = pass;
      if (ssid.length() > 0) {
        WiFi.mode(WIFI_AP_STA);
        WiFi.begin(ssid.c_str(), pass.c_str());
        staTrying = true;
        staStartMs = millis();
      } else {
        WiFi.disconnect(true);
        WiFi.mode(WIFI_AP);
        staTrying = false;
      }
      respondOk(nullptr, 0);
      return;
    }
    case 'U': {
      uint32_t baud = 115200;
      if (*text && parseU32(text, 10, 921600u, &num) && num >= 9600u) baud = num;
      hubSilencedUntilMs = 0;
      releaseAllPins();
      if (tcpHubClient && tcpHubClient.connected()) tcpHubClient.stop();
      pushState = PUSH_IDLE;
      bridgeBaud = baud;
      bridgeEscCount = 0;
      ensureHubUart(bridgeBaud);
      respondOk(nullptr, 0);
      Serial.flush();
      bridgeMode = true;
      return;
    }
    case 'G': {
      // Live Galileo Hub physical connection probe (B1=3V3, B6=GND, A2=RX<-D5, A3=TX->D6)
      hubSilencedUntilMs = 0;
      releaseAllPins();
      bool tcpOn = tcpHubClient && tcpHubClient.connected();
      if (!tcpOn && pushState == PUSH_IDLE) {
        probeHubElectrical(true);
      }
      uint32_t age = hubLastRxMs ? (millis() - hubLastRxMs) : 999999u;
      Serial.printf("OK pwr=%d gnd=%d rx=%d tx=%d pong=%d d5=%d d6=%d/10 rtt=%lu age=%lu tags=%d\n",
                    hubPinPwr ? 1 : 0, hubPinGnd ? 1 : 0, hubPinRx ? 1 : 0, hubPinTx ? 1 : 0,
                    hubOnline ? 1 : 0, hubD5Mv, hubD6Hi, (unsigned long)hubRttMs,
                    (unsigned long)age, seenTagCount);
      return;
    }
    case 'A':
      silenceHubPins(5000u);
      handleAdcProbe();
      return;
    case 'C':
      silenceHubPins(8000u);
      handleAtomicConnect();
      return;
    case 'V': {
      const uint8_t ver[7] = {0x02, 1, 2, 0, 95, 0, 0xE2};
      respondOk(ver, sizeof(ver));
      return;
    }
    case 'D':
      err = transport_disconnect();
      break;
    case 'P':
      silenceHubPins(8000u);
      if (!parseU32(text, 16, 0xFFu, &num)) { respondError("P expects an 8-bit hex mask"); return; }
      err = transport_set_pins(uint8_t(num));
      break;
    case 'S':
      silenceHubPins(8000u);
      if (!parseHex(text, sendBuf, &n)) { respondError("S expects an even-length hex byte string"); return; }
      err = transport_send(sendBuf, n);
      break;
    case 'R':
      silenceHubPins(8000u);
      if (!parseU32(text, 10, MAX_READ_CLOCKS, &num) || !num || (num & 31u)) {
        respondError("R expects a positive multiple of 32 clocks"); return;
      }
      err = transport_read(num, readBuf, &n);
      if (!err) respondOk(readBuf, n);
      break;
    case 'I':
    case 'H':
      silenceHubPins(8000u);
      if (!parseU32(text, 10, MAX_IDLE_CLOCKS, &num) || !num) {
        respondError("idle expects a positive clock count"); return;
      }
      err = transport_idle(num, cmd == 'H');
      break;
    case 'F':
      silenceHubPins(8000u);
      if (!parseU32(text, 10, 64u, &num) || !num) { respondError("F expects 1..64"); return; }
      txNops = 18u * num;
      rxSpin = 220u * num;
      rxTurnUs = 2u * num;
      break;
    default:
      respondError("unknown command");
      return;
  }

  if (err) respondError(err);
  else if (cmd != 'R') respondOk(nullptr, 0);
}

void setup() {
  releaseAllPins();
  Serial.setRxBufferSize(2048);
  Serial.begin(115200);
  ensureHubUart(115200);
  startWifiStack();
  delay(80);
  hubInitUS();
}

void loop() {
  if (bridgeMode) {
    uint32_t hostBaud = Serial.baudRate();
    if (hostBaud >= 9600 && hostBaud <= 921600 && hostBaud != bridgeBaud) {
      bridgeBaud = hostBaud;
      ensureHubUart(bridgeBaud);
    }
    int availUsb = Serial.available();
    if (availUsb > 0) {
      int n = Serial.readBytes(bridgeBuf, min(availUsb, (int)sizeof(bridgeBuf)));
      int outN = 0;
      for (int i = 0; i < n; i++) {
        if (bridgeBuf[i] == 0x1Bu) {
          bridgeEscCount++;
          if (bridgeEscCount >= 3) {
            bridgeMode = false;
            bridgeEscCount = 0;
            if (hubUartBaud != 115200) {
              Serial1.print("H1\n");
              Serial1.flush();
              delay(20);
              ensureHubUart(115200);
            }
            lineLen = 0;
            lineOverflow = false;
            while (Serial.available()) Serial.read();
            respondOk(nullptr, 0);
            return;
          }
        } else {
          bridgeEscCount = 0;
          bridgeBuf[outN++] = bridgeBuf[i];
        }
      }
      if (outN > 0) Serial1.write(bridgeBuf, outN);
    }
    int availUart = Serial1.available();
    if (availUart > 0) {
      int n = Serial1.readBytes(bridgeBuf, min(availUart, (int)sizeof(bridgeBuf)));
      if (n > 0) Serial.write(bridgeBuf, n);
    }
    // Keep HTTP status responsive even while USB bridge is active
    dnsServer.processNextRequest();
    httpServer.handleClient();
    return;
  }

  while (Serial.available() > 0) {
    int raw = Serial.read();
    if (raw < 0) break;
    uint8_t c = uint8_t(raw);
    if (lineLen == 0 && !lineOverflow && c == BIN_MAGIC) {
      handleBinary();
      continue;
    }
    if (c == '\r') continue;
    if (c == '\n') {
      if (lineOverflow) {
        respondError("command line is too long");
        lineOverflow = false;
      } else {
        lineBuf[lineLen] = '\0';
        handleLine(lineBuf);
      }
      lineLen = 0;
    } else if (!lineOverflow) {
      if (lineLen < sizeof(lineBuf) - 1u) lineBuf[lineLen++] = char(c);
      else { lineOverflow = true; lineLen = 0; }
    }
  }

  // Only service Wi-Fi/HTTP/TCP/Standalone Hub when not actively bit-banging AXSDB
  if (!wireActive) {
    stepNetworkAndHub();
  }
}
