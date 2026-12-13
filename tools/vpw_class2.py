#!/usr/bin/env python3
"""
vpw_class2.py — GM Class 2 (J1850 VPW) 解码器 · 2026-12-14 实测验证

物理层（台架 + 车上抓包实测，1 MHz / 2 MHz 采样均一致）：
  - 总线空闲：recessive（车上是 7 V；本仓抓包经分压/反相，CSV 里体现为 level=0）
  - SOF：dominant 约 200 µs
  - 之后 **每个电平段承载 1 bit**，电平按 dominant / recessive 严格交替：
        recessive 段：短(~64 µs) = 0 ，长(~128 µs) = 1
        dominant  段：短(~64 µs) = 1 ，长(~128 µs) = 0
    即 bit = (该段为长) ^ (该段为 recessive)
  - 因此一个「dominant + recessive」符号对 = 2 bit；位序 = 先到的段在前，
    字节按 MSB-first 组装（与 CRC 校验一致）
  - 帧结束：EOD = recessive ≥ 200 µs（其后是 IFS）
  - 校验：SAE J1850 CRC-8（poly 0x1D, init 0xFF, 末位取反），最后一字节

帧结构：优先级 / 目标地址 / 源地址 / 数据 0..N / CRC
（目标 0xFF = 广播；源地址 0x10=PCM、0x28=EBCM/ABS、0x40=BCM、0x60=… 实测汇总见 docs/frames.md）

用法：
    python3 vpw_class2.py capture.csv                # 打印每帧
    python3 vpw_class2.py capture.csv --stats        # 只打印统计
    python3 vpw_class2.py capture.csv --csv out.csv  # 导出 帧表
    python3 vpw_class2.py a.csv b.csv --diff         # 对比两份抓包的报文集合
"""
import csv
import os
import re
import sys
from collections import Counter, defaultdict

DEFAULT_FS = 2_000_000.0

# 时间阈值（µs）。容差覆盖探针/分压造成的边沿偏移（实测短段 58–72，长段 120–137）
SHORT_MAX = 96.0
LONG_MAX = 170.0
SOF_MIN, SOF_MAX = 150.0, 320.0
EOD_MIN = 200.0


# --------------------------------------------------------------------------
# 1. 读 CSV → 游程（level, 采样数）
# --------------------------------------------------------------------------

def _csv_samplerate(path):
    with open(path, 'rb') as f:
        head = f.read(4096)
    m = re.search(rb'Samplerate:\s*([0-9.]+)\s*([kKmM]?)Hz', head)
    if not m:
        return DEFAULT_FS
    v = float(m.group(1))
    u = m.group(2).lower()
    return v * (1e3 if u == b'k' else 1e6 if u == b'm' else 1.0)


def read_runs(path, samplerate=None):
    """流式把 CSV 压成 (level, n_samples) 游程列表，返回 (fs, runs, total_samples)。"""
    fs = samplerate or _csv_samplerate(path)
    runs = []
    total = 0
    carry_level = None
    carry_len = 0
    with open(path, 'rb') as f:
        remainder = b''
        while True:
            chunk = f.read(1 << 22)
            if not chunk:
                break
            data = remainder + chunk
            cut = data.rfind(b'\n')
            if cut < 0:
                remainder = data
                continue
            remainder = data[cut + 1:]
            data = data[:cut]
            if b';' in data or b'logic' in data:
                data = b'\n'.join(
                    line for line in data.split(b'\n')
                    if line and not line.startswith(b';') and line != b'logic'
                )
            for m in re.finditer(rb'0+|1+', data):
                level = 0 if m.group()[0] == 48 else 1
                length = m.end() - m.start()
                total += length
                if carry_level == level:
                    carry_len += length
                else:
                    if carry_level is not None:
                        runs.append((carry_level, carry_len))
                    carry_level, carry_len = level, length
    if carry_level is not None:
        runs.append((carry_level, carry_len))
    return fs, runs, total


# --------------------------------------------------------------------------
# 2. 解码
# --------------------------------------------------------------------------

def crc8_j1850(data, init=0xFF):
    reg = init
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


def _bit_from_symbol(width_us, is_recessive, short_max=SHORT_MAX):
    """长段 → 1；dominant 段再取反（实测：recessive 短=0/长=1，dominant 短=1/长=0）。"""
    long = width_us > short_max
    return (1 if long else 0) ^ (0 if is_recessive else 1)


class Frame:
    __slots__ = ('t', 'data', 'crc_ok', 'nsym', 'tail_us', 'samples_bad')

    def __init__(self, t, data, crc_ok, nsym, tail_us, samples_bad=False):
        self.t = t
        self.data = data
        self.crc_ok = crc_ok
        self.nsym = nsym
        self.tail_us = tail_us
        self.samples_bad = samples_bad

    @property
    def header(self):
        if len(self.data) < 3:
            return None
        return self.data[0], self.data[1], self.data[2]

    @property
    def payload(self):
        return self.data[3:-1] if len(self.data) >= 4 else b''

    def __str__(self):
        return self.data.hex(' ').upper()


def decode(runs, fs, short_max=SHORT_MAX):
    """游程 → Frame 列表。"""
    us = [(lv, n * 1e6 / fs) for lv, n in runs]
    if not us:
        return []
    idle = max(us, key=lambda x: x[1])[0]          # 最长游程 = 空闲电平
    dominant = 1 - idle

    frames = []
    i = 0
    n = len(us)
    t = 0.0
    # 预计算时间轴
    times = []
    acc = 0.0
    for lv, d in us:
        times.append(acc)
        acc += d / 1e6

    while i < n:
        lv, d = us[i]
        if lv == dominant and SOF_MIN <= d <= SOF_MAX:
            start_t = times[i]
            j = i + 1
            bits = []
            tail = 0.0
            bad = False
            while j < n:
                lv2, d2 = us[j]
                if lv2 == idle:                       # recessive 段
                    if d2 >= EOD_MIN:
                        tail = d2
                        break
                    if d2 > LONG_MAX:                 # 既不是长符号也不是 EOD
                        bad = True
                    bits.append(_bit_from_symbol(d2, True, short_max))
                else:                                 # dominant 段
                    if d2 > LONG_MAX:
                        bad = True
                    bits.append(_bit_from_symbol(d2, False, short_max))
                j += 1
            nsym = len(bits)
            data = bytearray()
            for k in range(0, nsym - nsym % 8, 8):
                b = 0
                for bit in bits[k:k + 8]:
                    b = (b << 1) | bit
                data.append(b)
            if data:
                ok = len(data) >= 2 and crc8_j1850(data[:-1]) == data[-1]
                frames.append(Frame(start_t, bytes(data), ok, nsym, tail, bad or nsym % 8 != 0))
            i = j if j > i else i + 1
        else:
            i += 1
    return frames


# --------------------------------------------------------------------------
# 3. 输出
# --------------------------------------------------------------------------

def hexs(b):
    return b.hex(' ').upper()


def fmt_header(f):
    h = f.header
    if not h:
        return '?'
    prio, target, source = h
    return f'prio=0x{prio:02X} tgt=0x{target:02X} src=0x{source:02X}'


def print_frames(frames, limit=0):
    for k, f in enumerate(frames):
        if limit and k >= limit:
            print(f'  ... 共 {len(frames)} 帧')
            break
        mark = 'OK ' if f.crc_ok else ('BAD' if not f.samples_bad else 'FRA')
        print(f'{k:5d} {f.t:9.3f}s {mark} {hexs(f.data):<28s} {fmt_header(f)}')


def stats(frames, label=''):
    ok = [f for f in frames if f.crc_ok]
    print(f'== {label} 帧数={len(frames)} CRC_OK={len(ok)} '
          f'({len(ok) / max(len(frames), 1) * 100:.1f}%)')
    print('   帧长分布:', Counter(len(f.data) for f in ok).most_common())
    print('   源地址:', Counter(f.header[2] for f in ok if f.header).most_common())
    print('   目标地址:', Counter(f.header[1] for f in ok if f.header).most_common())
    # 周期：按 源/目标/长度 聚类
    groups = defaultdict(list)
    for f in ok:
        groups[(f.header[2], f.header[1], len(f.data))].append(f.t)
    print('   周期报文（同一 src→tgt 的间隔中位数）:')
    for key, ts in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        if len(ts) < 4:
            continue
        gaps = sorted(b - a for a, b in zip(ts, ts[1:]))
        med = gaps[len(gaps) // 2]
        print(f'      src=0x{key[0]:02X} tgt=0x{key[1]:02X} len={key[2]}  n={len(ts):4d}  '
              f'周期≈{med * 1000:.1f} ms')


def main(argv):
    args = [a for a in argv[1:] if not a.startswith('-')]
    if not args:
        print(__doc__)
        return 1
    if '--diff' in argv and len(args) >= 2:
        sets = []
        for path in args[:2]:
            fs, runs, _ = read_runs(path)
            frames = [f for f in decode(runs, fs) if f.crc_ok]
            sets.append(Counter(hexs(f.data) for f in frames))
        a_only = sets[0] - sets[1]
        b_only = sets[1] - sets[0]
        print(f'仅 {args[0]} 有 ({sum(a_only.values())} 帧):')
        for msg, n in a_only.most_common(40):
            print(f'  {msg:<30s} x{n}')
        print(f'\n仅 {args[1]} 有 ({sum(b_only.values())} 帧):')
        for msg, n in b_only.most_common(40):
            print(f'  {msg:<30s} x{n}')
        return 0

    for path in args:
        fs, runs, total = read_runs(path)
        frames = decode(runs, fs)
        if '--stats' in argv:
            stats(frames, os.path.basename(path))
        else:
            print(f'== {os.path.basename(path)}  {total / fs:.1f}s  runs={len(runs)}  frames={len(frames)}')
            print_frames(frames, 40 if len(frames) > 40 else 0)
        if '--csv' in argv:
            out = argv[argv.index('--csv') + 1]
            with open(out, 'w', newline='') as fh:
                w = csv.writer(fh)
                w.writerow(['t', 'crc', 'len', 'data', 'prio', 'target', 'source', 'payload'])
                for f in frames:
                    h = f.header
                    w.writerow([f'{f.t:.6f}', int(f.crc_ok), len(f.data), hexs(f.data),
                                f'{h[0]:02X}' if h else '', f'{h[1]:02X}' if h else '',
                                f'{h[2]:02X}' if h else '', hexs(f.payload)])
            print(f'→ {out}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
