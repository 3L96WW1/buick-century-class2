/*
 * Buick Century (W-body) — 台架整车仿真器（先把「车还在」演出来）
 *
 * 目标：仪表在台架上会不断轮询其它节点（PCM/EBCM/BCM…）。本固件按实车周期
 * 主动广播这些节点的 SOH（每 2 s）和 EBCM 的 500 ms 状态帧，让仪表认为车还在。
 *
 * 编码/CRC 与 vpw_heartbeat 相同（2026-12-14 实测）：
 *   空闲 recessive → SOF dominant 200 µs → 每段 1 bit（短 64 / 长 128）→ EOD 200 µs
 *   recessive 短=0 长=1；dominant 短=1 长=0
 *   帧 = 优先级|目标|源|数据…|CRC(J1850 CRC-8)
 *
 * 串口命令（115200）：
 *   SIM ON | SIM OFF          开/关整车广播
 *   GEAR P|R|N|D|3|2|1        发档位帧（68 EA 10 0A xx + 88 3B 10 03 xx）
 *   SEND E8 FF 10 03          手动发一帧（自动 CRC）
 *   STATUS / MEAS / PIN 0|1 / POL 0|1
 */

#include <Arduino.h>
#include <hardware/gpio.h>
#include <pico/time.h>

static const uint8_t PIN_BUS = 2;
static const uint8_t LED_PIN = LED_BUILTIN;

static const uint32_t SHORT_US = 64;
static const uint32_t LONG_US  = 128;
static const uint32_t SOF_US   = 200;
static const uint32_t EOD_US   = 200;
static const uint32_t IDLE_US  = 400;

static bool polInvert = true;
static bool simEnabled = false;

// ---------------------------------------------------------------- 驱动

static inline void setBus(bool dominant) {
  gpio_put(PIN_BUS, polInvert ? (dominant ? 1 : 0) : (dominant ? 0 : 1));
}
static inline void hold(bool dominant, uint32_t us) {
  setBus(dominant);
  busy_wait_us_32(us);
}

static uint8_t crc8_j1850(const uint8_t *data, size_t n) {
  uint8_t reg = 0xFF;
  for (size_t i = 0; i < n; i++) {
    uint8_t b = data[i];
    for (int k = 0; k < 8; k++) {
      bool one = (b & 0x80) != 0;
      b <<= 1;
      if (one) {
        uint8_t poly = (reg & 0x80) ? 0x01 : 0x1C;
        reg = (uint8_t)(((reg << 1) | 1) ^ poly);
      } else {
        uint8_t poly = (reg & 0x80) ? 0x1D : 0x00;
        reg = (uint8_t)((reg << 1) ^ poly);
      }
    }
  }
  return (uint8_t)~reg;
}

static void sendFrame(const uint8_t *data, size_t n, bool withCrc = true) {
  noInterrupts();
  hold(false, IDLE_US);
  hold(true, SOF_US);
  bool dominant = false;
  for (size_t i = 0; i <= n; i++) {
    uint8_t byte;
    if (i == n) {
      if (!withCrc) break;
      byte = crc8_j1850(data, n);
    } else {
      byte = data[i];
    }
    for (int b = 7; b >= 0; b--) {
      bool bit = (byte >> b) & 1;
      bool isLong = bit ^ dominant;
      hold(dominant, isLong ? LONG_US : SHORT_US);
      dominant = !dominant;
    }
  }
  hold(false, EOD_US);
  interrupts();
}

// ---------------------------------------------------------------- 广播表
// 数据来自实车抓包（见 docs/frames.md），CRC 发送时自动补。

struct TxMsg {
  uint32_t periodMs;
  uint32_t lastMs;
  uint8_t  len;
  uint8_t  data[10];
  const char *name;
};

static TxMsg txs[] = {
  {2000, 0, 4, {0xE8, 0xFF, 0x10, 0x03}, "PCM SOH"},
  {2000, 0, 4, {0xE8, 0xFF, 0x28, 0x03}, "EBCM SOH"},
  {2000, 0, 4, {0xE8, 0xFF, 0x40, 0x03}, "BCM SOH"},
  {2000, 0, 4, {0xE8, 0xFF, 0x58, 0x03}, "HVAC SOH"},
  { 500, 0, 5, {0x88, 0x25, 0x28, 0x07, 0x00}, "EBCM status"},
};
static const size_t TX_COUNT = sizeof(txs) / sizeof(txs[0]);
static size_t txNext = 0;

// 档位：P=00 R=02 N=03 D=09 3=08 2=07 1=06；PRNDL 开关：01/80/10/08/04/02
struct Gear { char name; uint8_t val; uint8_t sw; };
static const Gear gears[] = {
  {'P', 0x00, 0x01}, {'R', 0x02, 0x80}, {'N', 0x03, 0x10}, {'D', 0x09, 0x08},
  {'3', 0x08, 0x04}, {'2', 0x07, 0x02}, {'1', 0x06, 0x00},
};

static void sendGear(char which) {
  for (size_t i = 0; i < sizeof(gears) / sizeof(gears[0]); i++) {
    if (gears[i].name != which) continue;
    uint8_t a[] = {0x68, 0xEA, 0x10, 0x0A, gears[i].val};
    sendFrame(a, sizeof(a));
    delay(5);
    uint8_t b[] = {0x88, 0x3B, 0x10, 0x03, gears[i].sw};
    sendFrame(b, sizeof(b));
    Serial.printf("GEAR %c: EA 0A %02X / 3B 03 %02X\n", which, gears[i].val, gears[i].sw);
    return;
  }
  Serial.println("? GEAR P|R|N|D|3|2|1");
}

// ---------------------------------------------------------------- 工具

static int hexNibble(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  return -1;
}
static size_t parseHex(const String &s, uint8_t *out, size_t maxLen) {
  size_t n = 0; int hi = -1;
  for (size_t i = 0; i < s.length(); i++) {
    int v = hexNibble(s[i]);
    if (v < 0) continue;
    if (hi < 0) hi = v;
    else { if (n < maxLen) out[n++] = (uint8_t)((hi << 4) | v); hi = -1; }
  }
  return n;
}

void setup() {
  pinMode(PIN_BUS, OUTPUT);
  pinMode(LED_PIN, OUTPUT);
  setBus(false);
  Serial.begin(115200);
  delay(200);
  Serial.println();
  Serial.println("Car simulator ready. SIM ON | GEAR D | SEND .. | MEAS");
}

void loop() {
  if (Serial.available()) {
    String line = Serial.readStringUntil('\n');
    line.trim();
    String up = line; up.toUpperCase();
    uint8_t buf[32];

    if (up == "SIM ON")  { simEnabled = true;  Serial.println("sim ON"); }
    else if (up == "SIM OFF") { simEnabled = false; Serial.println("sim OFF"); }
    else if (up == "STATUS") Serial.printf("sim=%d pol=%d\n", simEnabled, polInvert);
    else if (up == "PIN 1") { setBus(true);  Serial.println("dominant"); }
    else if (up == "PIN 0") { setBus(false); Serial.println("recessive"); }
    else if (up == "POL 1") { polInvert = true;  Serial.println("pol=invert"); }
    else if (up == "POL 0") { polInvert = false; Serial.println("pol=direct"); }
    else if (up == "MEAS") {
      int a0 = analogRead(A0);
      Serial.printf("A0=%d (%.2fV)\n", a0, a0 * 3.3f / 4095);
    }
    else if (up.startsWith("GEAR ")) {
      char c = up.charAt(5);
      sendGear(c);
    }
    else if (up.startsWith("SEND ")) {
      size_t n = parseHex(line.substring(5), buf, sizeof(buf));
      if (n) { Serial.printf("SEND %u bytes\n", (unsigned)n); sendFrame(buf, n, true); }
    }
    else if (up.length()) Serial.println("? SIM ON|OFF, GEAR x, SEND hex, PIN, POL, MEAS, STATUS");
  }

  digitalWrite(LED_PIN, ((millis() / (simEnabled ? 200 : 1000)) & 1) ? HIGH : LOW);

  if (simEnabled) {
    uint32_t now = millis();
    for (size_t i = 0; i < TX_COUNT; i++) {
      if (now - txs[i].lastMs >= txs[i].periodMs) {
        txs[i].lastMs = now;
        digitalWrite(LED_PIN, HIGH);
        sendFrame(txs[i].data, txs[i].len, true);
        digitalWrite(LED_PIN, LOW);
        break;                       // 每轮只发一帧，避免长时间关中断
      }
    }
  }
}
