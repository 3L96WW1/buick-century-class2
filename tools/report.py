#!/usr/bin/env python3
"""从 analysis/*.frames.csv 生成 docs/messages.md（报文目录）。

用法：python3 tools/report.py [analysis_dir] [out_md]
"""
import csv
import os
import sys
from collections import defaultdict, Counter

CATEGORIES = [
    ('bench_cluster', '台架：只有仪表（cluster 自说自话）'),
    ('bench_boot2', '台架：上电自检'),
    ('plug_test', '车上：插回仪表'),
    ('idle_2m', '车上：怠速'),
    ('gear_oneway', '车上：P→R→N→D→3→2→1'),
    ('lights_test', '车上：灯光/调光'),
    ('door_test', '车上：车门'),
    ('trac_test', '车上：TRAC OFF'),
    ('brake_test', '车上：刹车'),
    ('hazard_test', '车上：双闪'),
    ('abs_fuse_test', '车上：拔 ABS 保险'),
    ('sleep_test', '车上：钥匙关→休眠'),
    ('startup_test', '车上：冷启动'),
]


def load(path):
    rows = []
    with open(path, newline='') as fh:
        for r in csv.DictReader(fh):
            if r['crc_ok'] != '1':
                continue
            rows.append((float(r['t_s']), r['hex']))
    return rows


def summarise(rows):
    sig = defaultdict(list)
    for t, full in rows:
        sig[full].append(t)
    return {k: (len(v), min(v), max(v)) for k, v in sig.items()}


def main():
    adir = sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser('~/cluster-lab/analysis')
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'docs', 'messages.md')

    lines = ['# 报文目录（自动生成）', '',
             '> 由 `tools/report.py` 从 `analysis/*.frames.csv` 生成，请勿手改。',
             '> 全部帧已通过 J1850 CRC 校验。时间单位：秒。', '']

    base = {}
    for name, _ in CATEGORIES:
        path = os.path.join(adir, name + '.frames.csv')
        if os.path.exists(path):
            base[name] = summarise(load(path))

    # 1. 周期广播（所有场景都出现）
    common = None
    for name in ('idle_2m', 'plug_test', 'gear_oneway'):
        if name in base:
            common = set(base[name])
            break
    if common:
        lines += ['## 1. 周期广播（节点心跳 / SOH）', '',
                  '每个模块每 2 s 广播一次 `E8 FF <源地址> 03`，0x28 另每 500 ms 发 `xx 25 28 07 00`。', '',
                  '| 完整帧 | 源 | 到 | 周期 | 含义（推断） |',
                  '|---|---|---|---|---|']
        for name in ('idle_2m', 'gear_oneway', 'lights_test'):
            if name not in base:
                continue
            for full, (n, t0, t1) in sorted(base[name].items()):
                if n < 5:
                    continue
                per = (t1 - t0) / (n - 1) * 1000 if n > 1 else 0
                if per > 300:
                    parts = full.split()
                    lines.append(f'| `{full}` | 0x{parts[2]} | 0x{parts[1]} | {per:.0f} ms | |')
            break
        lines.append('')

    # 2. 各场景的独有报文
    for name, label in CATEGORIES:
        if name not in base:
            continue
        rows = base[name]
        others = set()
        for other, data in base.items():
            if other != name:
                others |= set(data)
        uniq = {k: v for k, v in rows.items() if k not in others}
        if not uniq:
            continue
        lines += [f'## 场景：{label}', '', '| 帧 | 源 | 到 | 次数 | 首次 | 末次 |', '|---|---|---|---|---|---|']
        for full, (n, t0, t1) in sorted(uniq.items(), key=lambda kv: kv[1][1]):
            parts = full.split()
            lines.append(f'| `{full}` | 0x{parts[2]} | 0x{parts[1]} | {n} | {t0:.2f} | {t1:.2f} |')
        lines.append('')

    with open(out, 'w') as fh:
        fh.write('\n'.join(lines) + '\n')
    print('wrote', out, len(lines), 'lines')


if __name__ == '__main__':
    main()
