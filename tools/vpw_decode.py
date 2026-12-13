#!/usr/bin/env python3
# ⚠️ 已过时（2026-12-14）：本脚本假设「SOF 后每个 dominant 脉冲 = 1 bit」，
# 这个假设是错的，解出来的 3 字节片段全部无效。请改用 vpw_class2.py。
"""
vpw_decode.py — 解析 J1850 VPW / GM Class 2 逻辑分析仪抓包

用法:
    python3 vpw_decode.py capture.csv [--hist]

支持的 CSV:
    - Saleae Logic 导出:  "Time [s], Channel 0, ..."
    - sigrok/PulseView:   "time(s), channel1, ..."
    - 任意两列: 第一列时间(秒)，第二列电平(0/1 或模拟值)

电平约定: 分析仪读到的高电平 = 总线 passive(7V)，低电平 = active(0V)。
如果接反了，用 --invert。

输出: 每帧的 十六进制 + CRC 校验结果；--hist 打印脉宽直方图用于校准。
"""
import sys
import csv
import re
from collections import Counter, defaultdict

SOF_MIN, SOF_MAX = 150e-6, 260e-6     # SOF 低电平
GAP = 300e-6                          # 帧间静默
SHORT_MAX = 96e-6                     # 短脉宽上限（标称 64us）
LONG_MIN = 97e-6                      # 长脉宽下限（标称 128us）


def _parse_rate(text):
    m = re.search(r'Samplerate:\s*([0-9.]+)\s*([kKmM]?)Hz', text)
    if not m: return None
    v = float(m.group(1)); u = m.group(2).lower()
    return v * (1e3 if u=='k' else 1e6 if u=='m' else 1)

def iter_transitions(path, invert=False):
    """流式读取 CSV，支持两种格式：
       - PulseView/Saleae: 第一列时间(秒)，第二列电平
       - sigrok-cli: 只有一列电平，时间 = 采样序号 / 采样率（从注释读取）
    """
    fs = None
    with open(path, encoding='utf-8-sig', errors='ignore') as f:
        for i, line in enumerate(f):
            if line.startswith(';'):
                r = _parse_rate(line)
                if r: fs = r
            if i > 50: break
    if fs is None: fs = 1e6

    prev_t = prev_v = None
    idx = 0
    with open(path, newline='', encoding='utf-8-sig', errors='ignore') as f:
        for row in csv.reader(f):
            if not row: continue
            first = row[0].strip()
            if first.startswith(';'): continue
            try:
                if len(row) >= 2 and re.match(r'^-?\d+(\.\d+)?([eE][-+]?\d+)?$', first):
                    t = float(row[0]); v = float(row[1])
                else:
                    v = float(first); t = idx / fs
            except ValueError:
                continue
            idx += 1
            v = 1 if (v > 0.5) != invert else 0
            if prev_v is None:
                prev_t, prev_v = t, v
                continue
            if v != prev_v:
                yield (prev_t, prev_v, t - prev_t)
                prev_t, prev_v = t, v

def edges(samples):
    """[(t, level, duration_of_previous_level)]"""
    res = []
    if not samples:
        return res
    prev_t, prev_v = samples[0]
    for t, v in samples[1:]:
        if v != prev_v:
            res.append((prev_t, prev_v, t - prev_t))
            prev_t, prev_v = t, v
    return res


def split_frames(ed, idle_level):
    frames, cur = [], []
    for t, v, d in ed:
        if v == idle_level and d > GAP:
            if cur:
                frames.append(cur)
                cur = []
        else:
            cur.append((t, v, d))
    if cur:
        frames.append(cur)
    return frames


def bits_to_bytes(bits):
    data=bytearray()
    for i in range(0,len(bits)-7,8):
        b=0
        for k in range(8): b=(b<<1)|bits[i+k]
        data.append(b)
    return bytes(data)

def decode_stream(ed, verbose=True):
    """ed: [(t, level, duration)]，已按 idle=1 归一化。返回 [(bytes, ok)]"""
    out=[]; i=0; n=len(ed)
    while i < n:
        t,v,d = ed[i]
        if v==0 and 160e-6 <= d <= 260e-6:          # SOF
            bits=[]; j=i+1; stop=False
            while j+1 < n:
                ht,hv,hd = ed[j]                     # passive (high)
                lt,lv,ld = ed[j+1]                   # active (low)
                if hv!=1 or lv!=0: break
                if hd > 240e-6:                      # EOD/EOF
                    j += 1; stop=True; break
                if hd < 30e-6 or ld < 30e-6:         # noise
                    break
                bits.append(1 if (hd > 96e-6 and ld < 96e-6) else 0)
                j += 2
            data=bits_to_bytes(bits)
            if len(data)>=3:
                ok = (crc_j1850(data[:-1]) == data[-1])
                out.append((data, ok))
                if verbose:
                    tag='OK ' if ok else 'BAD'
                    print(f'  {tag} {hexs(data)}')
            i = j if j>i else i+1
        else:
            i += 1
    return out

def crc_j1850(data):
    reg = 0xFF
    for byte in data:
        for i in range(8):
            bit = (byte >> (7 - i)) & 1
            if bit:
                poly = 1 if (reg & 0x80) else 0x1C
                reg = ((reg << 1) | 1) & 0xFF
                reg ^= poly
            else:
                poly = 0x1D if (reg & 0x80) else 0
                reg = (reg << 1) & 0xFF
                reg ^= poly
    return (~reg) & 0xFF


def hexs(b):
    return ' '.join(f'{x:02X}' for x in b)


def main():
    path = sys.argv[1]
    invert = '--invert' in sys.argv
    hist = '--hist' in sys.argv
    ed = list(iter_transitions(path, invert))
    if not ed:
        print('no edges'); return
    idle = max(ed, key=lambda e: e[2])[1]
    if idle == 0:
        ed = [(t, 1-v, d) for t, v, d in ed]
        idle = 1
    print(f'edges={len(ed)} idle_level={idle}')
    if hist:
        c = Counter()
        for _, v, d in ed:
            c[(v, round(d * 1e6 / 4) * 4)] += 1
        for (v, us), n in sorted(c.items(), key=lambda x: -x[1])[:10]:
            print(f'  {"PASSIVE" if v==1 else "ACTIVE ":7s} ~{us:4d}us  x{n}')
    frames = decode_stream(ed)
    ok = sum(1 for _, o in frames if o)
    print(f'frames={len(frames)}  crc_ok={ok}')
    if frames:
        from collections import Counter as C2
        c=C2((d[1],d[2]) for d,o in frames if len(d)>=3)
        print('top target/source (even bad CRC):')
        for (tgt,src),n in c.most_common(6):
            print(f'  target=0x{tgt:02X} source=0x{src:02X}  x{n}')

if __name__ == '__main__':
    main()
