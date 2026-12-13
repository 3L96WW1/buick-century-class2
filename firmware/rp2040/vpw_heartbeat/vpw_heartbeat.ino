/*
 * Buick Century (W-body) — GM Class 2 / J1850 VPW 发送器
 * Target: Raspberry Pi Pico (RP2040), Arduino-Pico core
 *
 * 2026-12-14：按实测波形重写编码（旧版按「一位一个脉冲」是错的）。
 *
 * 物理层（实测，见 docs/frames.md）：
 *   - 空闲 = recessive（三极管关断，总线被上拉到 7V）
 *   - SOF  = dominant 200 µs
 *   - 之后电平每段交替，**每段承载 1 bit**：
 *         recessive 段：短 64 µs = 0，长 128 µs = 1
 *         dominant  段：短 64 µs = 1，长 128 µs = 0
 *     即 bit = long ^ dominant；等价 long = bit ^ dominant。
 *   - 一个「dominant+recessive」对 = 2 bit，字节 MSB-first。
 *   - EOD = recessive 200 µs 收尾；帧间至少再空 300 µs。
 *   - 校验：J1850 CRC-8（poly 0x1D, init 0xFF, 末位取反），末字节。
 *
 * 接线：
 *   GP2 --1k-- 2N3904 base, emitter GND, collector -> 总线 (B2)
 *   总线 --10k--+--10k-- GND         （分压给分析仪 D0 / Pico ADC）
 *               |
 *              D0
 *
 * 串口命令（115200）：
 *   HB ON | HB OFF          以 2 s 周期发 PCM 广播帧（E8 FF 10 03）
 *   SEND E8 FF 10 03        自动补 CRC 后发送
 *   RAW  E8 FF 10 03 B3     原样发送（不再补 CRC）
 *   CRC  E8 FF 10 03        只打印 CRC
 *   PIN 0 | PIN 1           直接控制三极管（1 = 总线拉低）
 *   POL 0 | POL 1           非反相 / 反相驱动
 *   MEAS                    读 A0/A1/A2（可用作简易电压表，见 README）
 *   STATUS                  打印当前状态
 */

#include <Arduino.h>
#include <hardware/gpio.h>
#include <pico/time.h>

static const uint8_t PIN_BUS = 2;
static const uint8_t LED_PIN = LED_BUILTIN;

// 时序（µs）。实测短段 58–72、长段 120–137，取标称 64 / 128。
static const uint32_t SHORT_US = 64;
static const uint32_t LONG_US  = 128;
static const uint32_t SOF_US   = 200;
static const uint32_t EOD_US   = 200;
static const uint32_t IDLE_US  = 400;

static bool hbEnabled = false;
static bool polInvert = true;          // NPN 开漏：GPIO=1 → 总线低
static uint32_t lastHb = 0;
static const uint32_t HB_PERIOD_MS = 2000;
static const uint8_t  HB_FRAME[] = {0xE8, 0xFF, 0x10, 0x03};   // PCM → 广播

// ---------------------------------------------------------------- 驱动

static inline void setBus(bool dominant) {
  gpio_put(PIN_BUS, polInvert ? (dominant ? 1 : 0) : (dominant ? 0 : 1));
}

static inline void hold(bool dominant, uint32_t us) {
  setBus(dominant);
  busy_wait_us_32(us);
}

// ---------------------------------------------------------------- CRC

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

// ---------------------------------------------------------------- 编码

// 发送 n 字节；withCrc=true 时自动追加 CRC。
static void sendFrame(const uint8_t *data, size_t n, bool withCrc) {
  noInterrupts();
  hold(false, IDLE_US);          // 保证空闲
  hold(true, SOF_US);            // SOF
  bool dominant = false;         // SOF 之后第一段是 recessive
  for (size_t i = 0; i <= n; i++) {
    uint8_t byte;
    size_t len = n;
    if (i == n) {
      if (!withCrc) break;
      byte = crc8_j1850(data, n);
    } else {
      byte = data[i];
      (void)len;
    }
    for (int b = 7; b >= 0; b--) {
      bool bit   = (byte >> b) & 1;
      bool isLong = bit ^ dominant;            // long = bit ^ dominant
      hold(dominant, isLong ? LONG_US : SHORT_US);
      dominant = !dominant;
    }
  }
  hold(false, EOD_US);           // EOD
  interrupts();
}

static uint32_t frameDurationUs(size_t n, bool withCrc) {
  size_t bytes = n + (withCrc ? 1 : 0);
  size_t bits = bytes * 8;
  // 最坏情况全部为长段
  return IDLE_US + SOF_US + bits * LONG_US + EOD_US;
}

// ---------------------------------------------------------------- 工具

static int hexNibble(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  return -1;
}

static size_t parseHex(const String &s, uint8_t *out, size_t maxLen) {
  size_t n = 0;
  int hi = -1;
  for (size_t i = 0; i < s.length(); i++) {
    char c = s[i];
    if (c == ' ' || c == ',' || c == ':') continue;
    int v = hexNibble(c);
    if (v < 0) continue;
    if (hi < 0) hi = v;
    else {
      if (n < maxLen) out[n++] = (uint8_t)((hi << 4) | v);
      hi = -1;
    }
  }
  return n;
}

static void printHex(const uint8_t *b, size_t n) {
  for (size_t i = 0; i < n; i++) Serial.printf("%02X%s", b[i], i + 1 < n ? " " : "");
}

void setup() {
  pinMode(PIN_BUS, OUTPUT);
  pinMode(LED_PIN, OUTPUT);
  setBus(false);                 // 空闲：三极管关断
  Serial.begin(115200);
  delay(200);
  Serial.println();
  Serial.println("Class 2 TX ready (2-bit/symbol VPW).");
  Serial.println("HB ON | SEND E8 FF 10 03 | RAW ... | CRC ... | PIN 0 | MEAS | STATUS");
}

void loop() {
  if (Serial.available()) {
    String line = Serial.readStringUntil('\n');
    line.trim();
    String up = line;
    up.toUpperCase();
    uint8_t buf[32];

    if (up == "HB ON")       { hbEnabled = true;  lastHb = millis() - HB_PERIOD_MS; Serial.println("heartbeat ON"); }
    else if (up == "HB OFF") { hbEnabled = false; Serial.println("heartbeat OFF"); }
    else if (up == "STATUS") {
      Serial.printf("hb=%d pol=%d pin=%u sof=%lu short=%lu long=%lu\n",
                    hbEnabled, polInvert, PIN_BUS,
                    (unsigned long)SOF_US, (unsigned long)SHORT_US, (unsigned long)LONG_US);
    }
    else if (up == "PIN 1")  { hbEnabled = false; setBus(true);  Serial.println("bus dominant (low)"); }
    else if (up == "PIN 0")  { hbEnabled = false; setBus(false); Serial.println("bus recessive (release)"); }
    else if (up == "POL 1")  { polInvert = true;  Serial.println("pol=invert (NPN)"); }
    else if (up == "POL 0")  { polInvert = false; Serial.println("pol=direct"); }
    else if (up == "MEAS") {
      int a0 = analogRead(A0), a1 = analogRead(A1), a2 = analogRead(A2);
      // 12 bit, 3.3 V 参考
      Serial.printf("A0=%d (%.2fV) A1=%d (%.2fV) A2=%d (%.2fV)\n",
                    a0, a0 * 3.3f / 4095, a1, a1 * 3.3f / 4095, a2, a2 * 3.3f / 4095);
    }
    else if (up.startsWith("RAW ")) {
      size_t n = parseHex(line.substring(4), buf, sizeof(buf));
      if (n) {
        Serial.printf("RAW %u bytes (~%lu us)\n", (unsigned)n, (unsigned long)frameDurationUs(n, false));
        sendFrame(buf, n, false);
      }
    }
    else if (up.startsWith("SEND ")) {
      size_t n = parseHex(line.substring(5), buf, sizeof(buf));
      if (n) {
        uint8_t crc = crc8_j1850(buf, n);
        Serial.printf("SEND %u+CRC (%02X)\n", (unsigned)n, crc);
        sendFrame(buf, n, true);
      }
    }
    else if (up.startsWith("CRC ")) {
      size_t n = parseHex(line.substring(4), buf, sizeof(buf));
      if (n) {
        uint8_t crc = crc8_j1850(buf, n);
        Serial.printf("CRC of "); printHex(buf, n); Serial.printf(" = %02X\n", crc);
      }
    }
    else if (up.length()) {
      Serial.println("? commands: HB ON|OFF, SEND, RAW, CRC, PIN 0|1, POL 0|1, MEAS, STATUS");
    }
  }

  // LED: 1 s 慢闪 = 空闲；发帧时快闪
  digitalWrite(LED_PIN, ((millis() / (hbEnabled ? 200 : 1000)) & 1) ? HIGH : LOW);

  if (hbEnabled && (millis() - lastHb >= HB_PERIOD_MS)) {
    lastHb = millis();
    digitalWrite(LED_PIN, HIGH);
    sendFrame(HB_FRAME, sizeof(HB_FRAME), true);
    digitalWrite(LED_PIN, LOW);
  }
}
