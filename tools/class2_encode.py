#!/usr/bin/env python3
"""
class2_encode.py — GM Class 2 / J1850 VPW 编码器（与固件同一套规则）

把一帧字节编成「电平段」列表，可直接喂给逻辑分析仪/示波器做验证，
也是固件 sendFrame() 的参考实现。

规则（2026-12-14 实测）：
    idle  = recessive
    SOF   = dominant 200 µs
    之后每段交替，每段 1 bit：
        recessive 短 64 = 0，长 128 = 1
        dominant  短 64 = 1，长 128 = 0
    EOD   = recessive 200 µs

用法：
    python3 class2_encode.py E8 FF 10 03          # 打印段表 + 总时长
    python3 class2_encode.py --selftest           # 编码→解码 自检
"""
import sys
from collections import Counter

SHORT, LONG, SOF, EOD, IDLE = 64, 128, 200, 200, 400
DOMINANT, RECESSIVE = 1, 0          # 与抓包一致：dominant 在 CSV 里是 1


def crc8_j1850(data):
    reg = 0xFF
    for byte in data:
        for i in range(8):
            if (byte >> (7 - i)) & 1:
                poly = 1 if (reg & 0x80) else 0x1C
                reg = ((reg << 1) | 1) & 0xFF
                reg ^= poly
            else:
                poly = 0x1D if (reg & 0x80) else 0
                reg = (reg << 1) & 0xFF
                reg ^= poly
    return (~reg) & 0xFF


def encode_frame(data, with_crc=True, idle_us=IDLE):
    """返回 [(level, duration_us)]，level: 1=dominant（总线低），0=recessive。"""
    payload = bytes(data) + (bytes([crc8_j1850(data)]) if with_crc else b'')
    segs = [(RECESSIVE, idle_us), (DOMINANT, SOF)]
    dominant = RECESSIVE
    for byte in payload:
        for b in range(7, -1, -1):
            bit = (byte >> b) & 1
            is_long = bit ^ dominant
            segs.append((dominant, LONG if is_long else SHORT))
            dominant ^= 1
    segs.append((RECESSIVE, EOD))
    segs.append((RECESSIVE, idle_us))       # 帧间空闲
    return segs


def bits_to_frame(data):
    return bytes(data) + bytes([crc8_j1850(data)])


def selftest():
    sys.path.insert(0, __file__.rsplit('/', 1)[0])
    from vpw_class2 import decode, hexs

    samples = [
        bytes.fromhex('E8 FF 10 03'),          # PCM 广播
        bytes.fromhex('89 48 60 10'),          # 仪表广播
        bytes.fromhex('A8 EB 60 20 94 A6 1D'[:0] or 'A8 EB 60 20 94 A6'),  # 6 字节
        bytes.fromhex('00 00 00'),
        bytes.fromhex('FF FF FF FF FF'),
    ]
    fs = 2_000_000.0
    ok = True
    for data in samples:
        segs = encode_frame(data)
        # 段 → 游程（合并相邻同电平）
        runs = []
        for lv, us in segs:
            n = int(round(us * fs / 1e6))
            if runs and runs[-1][0] == lv:
                runs[-1] = (lv, runs[-1][1] + n)
            else:
                runs.append((lv, n))
        frames = decode(runs, fs)
        good = [f for f in frames if f.crc_ok and f.data == bits_to_frame(data)]
        status = 'ok' if good else 'FAIL'
        ok &= bool(good)
        print(f'  {status:4s} {hexs(bits_to_frame(data)):20s} -> decoded '
              f'{[hexs(f.data) for f in frames]}')
    print('SELFTEST', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


def main(argv):
    if '--selftest' in argv:
        return selftest()
    hexstr = ' '.join(a for a in argv[1:] if not a.startswith('-'))
    data = bytes.fromhex(hexstr.replace(' ', ''))
    segs = encode_frame(data)
    total = sum(us for _, us in segs)
    print(f'frame  : {data.hex(" ").upper()} + CRC {crc8_j1850(data):02X}')
    print(f'segments: {len(segs)}  total: {total} us')
    print('  ' + ' '.join(f'{"D" if lv else "R"}{us}' for lv, us in segs))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
