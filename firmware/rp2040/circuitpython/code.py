"""
Class 2 / J1850 VPW transmitter for Raspberry Pi Pico (CircuitPython).
Uses pulseio (hardware-timed) for accurate 60/120/210 us pulses.

GP2 -> 1k -> 2N3904 base, emitter GND, collector -> bus B2.
Bus pulled up to +7V through 1k.

USB CDC data port commands:
  HB ON | HB OFF | RAW 5B 9E FD | CRC 5B 9E | STATUS
"""

import time
import board
import digitalio
import pulseio
import usb_cdc
import array

pin = digitalio.DigitalInOut(board.GP2)
pin.direction = digitalio.Direction.OUTPUT
pin.value = True

SER = usb_cdc.data

SOF = 210
B1 = (60, 125)
B0 = (120, 60)
IDLE = 300


def crc_j1850(data):
    reg = 0xFF
    for b in data:
        for _ in range(8):
            one = b & 0x80
            b = (b << 1) & 0xFF
            if one:
                poly = 0x01 if (reg & 0x80) else 0x1C
                reg = ((reg << 1) | 1) & 0xFF
                reg ^= poly
            else:
                poly = 0x1D if (reg & 0x80) else 0x00
                reg = (reg << 1) & 0xFF
                reg ^= poly
    return (~reg) & 0xFF


def build(data, add_crc=False):
    d = [SOF]
    for b in data:
        for i in range(7, -1, -1):
            d.extend(B1 if (b & (1 << i)) else B0)
    if add_crc:
        b = crc_j1850(data)
        for i in range(7, -1, -1):
            d.extend(B1 if (b & (1 << i)) else B0)
    d.append(IDLE)
    return array.array("H", d)


def send(data, add_crc=False):
    buf = build(data, add_crc)
    p = pulseio.PulseOut(pin, buf)
    pin.value = False          # start with low (SOF)
    p.send(buf)
    pin.value = True


def ack(msg):
    if SER:
        try:
            SER.write((msg + "\r\n").encode())
        except Exception:
            pass


def parse_hex(s):
    out = bytearray()
    hi = -1
    for c in s:
        if c in " ,":
            continue
        try:
            v = int(c, 16)
        except ValueError:
            continue
        if hi < 0:
            hi = v
        else:
            out.append((hi << 4) | v)
            hi = -1
    return bytes(out)


hb = False
last = 0
ack("VPW pulseio ready")

while True:
    if SER and SER.in_waiting:
        try:
            line = SER.readline().decode("utf-8", "ignore").strip()
        except Exception:
            line = ""
        up = line.upper()
        if up == "HB ON":
            hb = True; ack("heartbeat ON")
        elif up == "HB OFF":
            hb = False; ack("heartbeat OFF")
        elif up == "STATUS":
            ack("hb=%d" % hb)
        elif up.startswith("RAW "):
            data = parse_hex(line[4:])
            if data:
                send(data); ack("raw %d" % len(data))
        elif up.startswith("CRC "):
            data = parse_hex(line[4:])
            if data:
                send(data, True); ack("crc %d" % len(data))

    if hb and (time.monotonic() - last) >= 0.5:
        last = time.monotonic()
        send(bytes([0x5B, 0x9E, 0xFD]))
