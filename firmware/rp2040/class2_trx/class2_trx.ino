/*
 * Buick Century — Class 2 收发一体（ADC 接收 + 三极管发送）
 *
 * 为什么用 ADC 接收：
 *   台架总线偏置很弱（单独一块表，约 11 kΩ 到 7 V），10 kΩ 级分压会被
 *   逻辑分析仪的输入阻抗拖到阈值附近，读出来全是抖动。
 *   RP2040 的 ADC 输入阻抗高得多，直接从分压中点采样最干净，
 *   而且顺便就是以后 car_sim 应答轮询所需的接收端。
 *
 * 接线：
 *   B2 ──10k──●──20k── GND
 *              │
 *             A0 (GP26)        ← 分压中点直接进 ADC
 *   GP2 ──1k── 2N3904 基极（发射极 GND，集电极接 B2）
 *
 * 采样：紧密循环 analogRead()，实测约 2 µs/次；每 64 次校一次时钟。
 *       转成「电平段长度」后通过串口吐出来，由 PC 端 vpw_class2 解码。
 *
 * 命令：
 *   RX <ms>        采样一段（默认 2000 ms），结果存缓冲
 *   DUMP           把缓冲里的电平段打印出来：L,d L,d ...（d 单位 µs）
 *   STATS          打印采样率/阈值/缓冲占用
 *   TH <0-4095>    设置判决阈值（默认 1800 ≈ 1.45 V）
 *   MEAS           读 A0/A1/A2 瞬时电压
 *   HB ON|OFF      2 s 一次发 PCM 心跳 E8 FF 10 03
 *   SEND <hex>     发一帧（自动 CRC）
 *   RAW  <hex>     原样发
 *   PIN 0|1        直接控制三极管
 *   POL 0|1        反相 / 非反相
 *   STATUS
 */

#include <Arduino.h>
#include <hardware/gpio.h>
#include <pico/time.h>

static const uint8_t PIN_BUS = 2;
static const uint8_t PIN_AN  = A0;
static const uint8_t LED_PIN = LED_BUILTIN;

static const uint32_t SHORT_US = 64, LONG_US = 128, SOF_US = 200, EOD_US = 200, IDLE_US = 400;

static bool polInvert = true;
static bool hbEnabled = false;
static uint32_t lastHb = 0;
static const uint32_t HB_PERIOD_MS = 2000;
static const uint8_t  HB_FRAME[] = {0xE8, 0xFF, 0x10, 0x03};

static int   adcThreshold = 1800;          // ≈1.45 V
static const int HYST = 150;

#define MAX_RUNS 6000
static uint16_t runDur[MAX_RUNS];          // µs
static uint8_t  runLvl[MAX_RUNS >> 3];
static uint16_t runCount = 0;
static float    usPerSample = 2.0f;

// ---------------------------------------------------------------- 发送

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
    if (i == n) { if (!withCrc) break; byte = crc8_j1850(data, n); }
    else byte = data[i];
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

// ---------------------------------------------------------------- 接收

static inline uint8_t runLevel(uint16_t i) { return (runLvl[i >> 3] >> (i & 7)) & 1; }
static inline void setRunLevel(uint16_t i, uint8_t v) {
  if (v) runLvl[i >> 3] |= (1u << (i & 7));
  else   runLvl[i >> 3] &= ~(1u << (i & 7));
}

static void capture(uint32_t ms) {
  runCount = 0;
  uint32_t deadline = millis() + ms;
  // 先测一次采样周期
  uint32_t t0 = micros();
  for (int i = 0; i < 2000; i++) (void)analogRead(PIN_AN);
  usPerSample = (micros() - t0) / 2000.0f;

  int hi = adcThreshold + HYST, lo = adcThreshold - HYST;
  bool level = analogRead(PIN_AN) > adcThreshold;
  uint16_t count = 0;
  uint16_t n = 0;
  while (n < MAX_RUNS) {
    int raw = analogRead(PIN_AN);
    bool v = level ? (raw > lo) : (raw > hi);     // 带回差，抑制抖动
    count++;
    if (v != level) {
      uint32_t d = (uint32_t)(count * usPerSample + 0.5f);
      runDur[n] = (uint16_t)(d > 65000 ? 65000 : d);
      setRunLevel(n, level);
      n++;
      level = v;
      count = 0;
      if (millis() > deadline) break;
    } else if ((count & 0x3F) == 0 && millis() > deadline) {
      uint32_t d = (uint32_t)(count * usPerSample + 0.5f);
      runDur[n] = (uint16_t)(d > 65000 ? 65000 : d);
      setRunLevel(n, level);
      n++;
      break;
    }
  }
  runCount = n;
  Serial.printf("RX done: %u runs, samplerate=%.2f us/sample, th=%d\n",
                (unsigned)runCount, usPerSample, adcThreshold);
}

static void dumpRuns() {
  Serial.printf("RUNS %u\n", (unsigned)runCount);
  for (uint16_t i = 0; i < runCount; i++) {
    Serial.printf("%u,%u ", runLevel(i), runDur[i]);
    if ((i & 7) == 7) Serial.println();
  }
  Serial.println("END");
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
  pinMode(PIN_AN, INPUT);
  Serial.begin(115200);
  delay(200);
  Serial.println();
  Serial.println("Class 2 TRX ready (ADC RX + open-drain TX).");
  Serial.println("RX 2000 | DUMP | MEAS | HB ON | SEND .. | TH 1800 | STATUS");
}

void loop() {
  if (Serial.available()) {
    String line = Serial.readStringUntil('\n');
    line.trim();
    String up = line; up.toUpperCase();
    uint8_t buf[32];

    if (up == "STATUS") {
      Serial.printf("hb=%d pol=%d th=%d runs=%u %.3fus/sample\n",
                    hbEnabled, polInvert, adcThreshold, (unsigned)runCount, usPerSample);
    }
    else if (up == "MEAS") {
      int a0 = analogRead(A0), a1 = analogRead(A1), a2 = analogRead(A2);
      Serial.printf("A0=%d (%.2fV) A1=%.2fV A2=%.2fV\n", a0, a0 * 3.3f / 4095,
                    a1 * 3.3f / 4095, a2 * 3.3f / 4095);
    }
    else if (up.startsWith("TH ")) {
      int v = up.substring(3).toInt();
      if (v > 100 && v < 4000) { adcThreshold = v; Serial.printf("th=%d (%.2fV)\n", v, v * 3.3f / 4095); }
    }
    else if (up.startsWith("RX")) {
      uint32_t ms = up.length() > 2 ? (uint32_t)up.substring(2).toInt() : 2000;
      if (ms == 0) ms = 2000;
      capture(ms);
    }
    else if (up == "DUMP") dumpRuns();
    else if (up == "HB ON")  { hbEnabled = true;  lastHb = millis() - HB_PERIOD_MS; Serial.println("hb ON"); }
    else if (up == "HB OFF") { hbEnabled = false; Serial.println("hb OFF"); }
    else if (up == "PIN 1")  { setBus(true);  Serial.println("dominant"); }
    else if (up == "PIN 0")  { setBus(false); Serial.println("recessive"); }
    else if (up == "POL 1")  { polInvert = true;  Serial.println("pol=invert"); }
    else if (up == "POL 0")  { polInvert = false; Serial.println("pol=direct"); }
    else if (up.startsWith("SEND ")) {
      size_t n = parseHex(line.substring(5), buf, sizeof(buf));
      if (n) { Serial.printf("SEND %u\n", (unsigned)n); sendFrame(buf, n, true); }
    }
    else if (up.startsWith("RAW ")) {
      size_t n = parseHex(line.substring(4), buf, sizeof(buf));
      if (n) { Serial.printf("RAW %u\n", (unsigned)n); sendFrame(buf, n, false); }
    }
    else if (up.length()) Serial.println("? RX ms | DUMP | MEAS | TH n | HB ON/OFF | SEND hex | PIN | POL | STATUS");
  }

  digitalWrite(LED_PIN, ((millis() / (hbEnabled ? 200 : 1000)) & 1) ? HIGH : LOW);
  if (hbEnabled && (millis() - lastHb >= HB_PERIOD_MS)) {
    lastHb = millis();
    sendFrame(HB_FRAME, sizeof(HB_FRAME), true);
  }
}
