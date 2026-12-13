#!/usr/bin/env python3
"""
rx_read.py — 用 Pico 的 ADC 当接收端，读一段 Class 2 并解帧

前提：固件 class2_trx 已烧入，分压中点接到 Pico 的 GP26(A0)。

用法：
    python3 rx_read.py [毫秒] [端口]
    python3 rx_read.py 2000            # 采 2 秒
    python3 rx_read.py 2000 /dev/ttyACM0
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vpw_class2 as vc  # noqa: E402

try:
    import serial
except ImportError:
    print('需要 pyserial: pip install pyserial')
    raise SystemExit(1)


def read_until(ser, token, timeout=30.0):
    buf = []
    t0 = time.time()
    while time.time() - t0 < timeout:
        line = ser.readline().decode(errors='replace').strip()
        if line:
            buf.append(line)
        if token in line:
            return buf
    raise TimeoutError(f'等 {token} 超时，收到: {buf[-3:]}')


def main():
    ms = int(sys.argv[1]) if len(sys.argv) > 1 else 2000
    port = sys.argv[2] if len(sys.argv) > 2 else '/dev/ttyACM0'
    ser = serial.Serial(port, 115200, timeout=2)
    time.sleep(0.4)
    ser.reset_input_buffer()

    ser.write(f'RX {ms}\n'.encode())
    info = read_until(ser, 'RX done', timeout=ms / 1000 + 10)
    print(info[-1])

    ser.write(b'DUMP\n')
    lines = read_until(ser, 'END', timeout=60)
    runs = []
    for line in lines:
        if line.startswith('RUNS') or line == 'END':
            continue
        for tok in line.split():
            if ',' not in tok:
                continue
            lv, dur = tok.split(',')
            runs.append((int(lv), int(dur)))
    print(f'收到 {len(runs)} 段电平')

    if not runs:
        return 1

    frames = vc.decode(runs, 1e6)          # fs=1e6 → dur 单位就是 µs
    ok = [f for f in frames if f.crc_ok]
    print(f'帧数={len(frames)}  CRC_OK={len(ok)}')
    for f in ok:
        print(f'  {f.t:8.3f}s  {f}   {vc.fmt_header(f)}')
    bad = [f for f in frames if not f.crc_ok]
    if bad:
        print(f'（另有 {len(bad)} 帧 CRC 不过，可能是丢位/干扰）')
    ser.close()
    return 0 if ok else 2


if __name__ == '__main__':
    sys.exit(main())
