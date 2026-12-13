/*
 * Buick Century (W-body) Class 2 / J1850 VPW transmitter — skeleton
 * Target: Raspberry Pi Pico (RP2040), Arduino-Pico core
 *
 * Wiring:
 *   GP2 --1k-- 2N3904 base, emitter GND, collector -> bus (B2)
 *   bus --1k-- +7V bias
 *
 * Serial commands (115200):
 *   HB ON | HB OFF
 *   RAW 5B 9E FD
 *   CRC 5B 9E
 *   STATUS
 */

#include <Arduino.h>
#include <pico/time.h>
#include <hardware/gpio.h>

static const uint8_t PIN_BUS = 2;
static const uint32_t SOF_US   = 210;
static const uint32_t BIT1_LO  = 60;
static const uint32_t BIT1_HI  = 125;
static const uint32_t BIT0_LO  = 120;
static const uint32_t BIT0_HI  = 60;
static const uint32_t EOD_US   = 300;

static bool hbEnabled = false;
static uint32_t lastHb = 0;
static const uint8_t LED_PIN = LED_BUILTIN;

// pol=true: NPN 反相（GPIO 高 -> 总线低）；pol=false: 直连/非反相
static bool polInvert = true;
static inline void busLow(uint32_t us)  { gpio_put(PIN_BUS, polInvert ? 1 : 0); busy_wait_us_32(us); }
static inline void busHigh(uint32_t us) { gpio_put(PIN_BUS, polInvert ? 0 : 1); busy_wait_us_32(us); }

static uint8_t crcJ1850(const uint8_t *data, size_t n) {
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

static void sendByte(uint8_t b) {
  for (int i = 7; i >= 0; i--) {
    if (b & (1u << i)) { busLow(BIT1_LO); busHigh(BIT1_HI); }
    else               { busLow(BIT0_LO); busHigh(BIT0_HI); }
  }
}

static void sendRaw(const uint8_t *data, size_t n, bool withCrc) {
  noInterrupts();
  busHigh(300);            // ensure idle
  busLow(SOF_US);          // SOF
  busHigh(60);             // SOF 后的被动段，避免和第一位粘连
  for (size_t i = 0; i < n; i++) sendByte(data[i]);
  if (withCrc) sendByte(crcJ1850(data, n));
  busHigh(EOD_US);         // EOD/EOF
  interrupts();
}

static void sendHeartbeat() {
  static const uint8_t hb[] = {0x5B, 0x9E, 0xFD};
  sendRaw(hb, sizeof(hb), false);
}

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
    if (c == ' ' || c == ',') continue;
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

void setup() {
  pinMode(PIN_BUS, OUTPUT);
  pinMode(LED_PIN, OUTPUT);
  gpio_put(PIN_BUS, 0);     // 三极管关断，总线空闲为高
  Serial.begin(115200);
  Serial.println("VPW skeleton ready. HB ON | RAW 5B 9E FD | CRC 5B 9E | STATUS");
}

void loop() {
  if (Serial.available()) {
    String line = Serial.readStringUntil('\n');
    line.trim();
    String up = line;
    up.toUpperCase();

    if (up == "HB ON")       { hbEnabled = true;  Serial.println("heartbeat ON"); }
    else if (up == "HB OFF") { hbEnabled = false; Serial.println("heartbeat OFF"); }
    else if (up == "STATUS") { Serial.printf("hb=%d pin=%u\n", hbEnabled, PIN_BUS); }
    else if (up == "PIN 1") { hbEnabled = false; gpio_put(PIN_BUS, 1); Serial.println("PIN high (ON)"); }
    else if (up == "PIN 0") { hbEnabled = false; gpio_put(PIN_BUS, 0); Serial.println("PIN low (OFF)"); }
    else if (up == "MEAS") { int a0=analogRead(A0), a1=analogRead(A1), a2=analogRead(A2); Serial.printf("A0=%d A1=%d A2=%d\n", a0, a1, a2); }
    else if (up == "POL 1") { polInvert = true;  Serial.println("pol=invert"); }
    else if (up == "POL 0") { polInvert = false; Serial.println("pol=direct"); }
    else if (up.startsWith("RAW ")) {
      uint8_t buf[32];
      size_t n = parseHex(line.substring(4), buf, sizeof(buf));
      if (n) { sendRaw(buf, n, false); Serial.printf("sent raw %u bytes\n", (unsigned)n); }
    }
    else if (up.startsWith("CRC ")) {
      uint8_t buf[32];
      size_t n = parseHex(line.substring(4), buf, sizeof(buf));
      if (n) { sendRaw(buf, n, true); Serial.printf("sent %u bytes + crc\n", (unsigned)n); }
    }
  }

  // LED: HB ON = 快闪；HB OFF = 慢闪；发送时短亮
  if (hbEnabled) {
    digitalWrite(LED_PIN, ((millis() / 200) & 1) ? HIGH : LOW);
  } else {
    digitalWrite(LED_PIN, ((millis() / 1000) & 1) ? HIGH : LOW);
  }

  if (hbEnabled && (millis() - lastHb >= 500)) {
    lastHb = millis();
    digitalWrite(LED_PIN, HIGH);
    sendHeartbeat();
    digitalWrite(LED_PIN, LOW);
  }
}
