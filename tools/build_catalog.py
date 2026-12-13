#!/usr/bin/env python3
"""把 captures/ 里所有 CSV 解成帧表，生成 docs/messages.md 的原始素材。

用法： python3 build_catalog.py [captures_dir] [out_dir]
输出：
  out_dir/<capture>.frames.csv     每份抓包的帧表
  out_dir/summary.md               按场景汇总的报文目录
"""
import os
import sys
import csv
import json
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from vpw_class2 import read_runs, decode, hexs, crc8_j1850  # noqa: E402


def decode_file(path):
    fs, runs, total = read_runs(path)
    frames = decode(runs, fs)
    return fs, total, frames


def main():
    caps = sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser('~/cluster-lab/captures')
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.expanduser('~/cluster-lab/analysis')
    os.makedirs(out, exist_ok=True)

    files = sorted(f for f in os.listdir(caps) if f.endswith('.csv'))
    summary = {}
    for name in files:
        path = os.path.join(caps, name)
        base = name[:-4]
        try:
            fs, total, frames = decode_file(path)
        except Exception as e:                       # noqa: BLE001
            print(f'!! {name}: {e}', flush=True)
            continue
        ok = [f for f in frames if f.crc_ok]
        msgs = Counter(hexs(f.data) for f in ok)
        summary[base] = {
            'duration_s': round(total / fs, 2),
            'frames': len(frames),
            'crc_ok': len(ok),
            'messages': dict(msgs.most_common()),
            'sources': Counter(f.header[2] for f in ok if f.header).most_common(),
        }
        with open(os.path.join(out, base + '.frames.csv'), 'w', newline='') as fh:
            w = csv.writer(fh)
            w.writerow(['frame_no', 't_s', 'crc_ok', 'nbytes', 'hex', 'prio', 'target',
                        'source', 'payload'])
            for i, f in enumerate(frames):
                h = f.header or (0, 0, 0)
                w.writerow([i, f'{f.t:.6f}', int(f.crc_ok), len(f.data), hexs(f.data),
                            f'{h[0]:02X}', f'{h[1]:02X}', f'{h[2]:02X}', hexs(f.payload)])
        print(f'{base:24s} {total / fs:7.1f}s frames={len(frames):4d} ok={len(ok):4d} '
              f'msgs={len(msgs)}', flush=True)

    with open(os.path.join(out, 'summary.json'), 'w') as fh:
        json.dump(summary, fh, indent=1, ensure_ascii=False)
    print('done')


if __name__ == '__main__':
    main()
