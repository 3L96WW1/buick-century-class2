#!/usr/bin/env python3
"""
bus_watch.py — 盯着 Class 2 总线，等它「醒过来」

仪表只有点火（A8/B12）通电、模块唤醒后，总线才会被偏置到 7 V。
本脚本按秒抓 D0、统计高电平占比：
    高占比 ≈100%  → 总线已偏置（醒着）
    高占比 ~0%    → 被拉低或没上电
    忽高忽低      → 悬空噪声（没偏置）

用法：
    python3 bus_watch.py [总秒数]       默认 30
醒来后会自动抓 3 秒并尝试解帧。
"""
import os
import subprocess
import sys
import time
import csv

CLI = os.path.expanduser('~/cluster-lab/downloads/sigrok-cli-linux/run.sh')
SR = '/tmp/bus_watch.sr'
CSV = '/tmp/bus_watch.csv'


def grab(secs=1.0, sr=SR, csv_path=CSV):
    subprocess.run([CLI, '-d', 'fx2lafw', '--config', 'samplerate=1000000',
                    '--channels', 'D0', '--time', str(int(secs * 1000)), '-o', sr],
                   capture_output=True)
    subprocess.run([CLI, '-i', sr, '-O', 'csv', '-o', csv_path], capture_output=True)
    vals = []
    with open(csv_path, newline='') as fh:
        for row in csv.reader(fh):
            if row and row[0] in ('0', '1'):
                vals.append(row[0])
    return vals


def high_pct(vals):
    return vals.count('1') / len(vals) * 100 if vals else 0.0


def main():
    total = float(sys.argv[1]) if len(sys.argv) > 1 else 30.0
    print(f'观察总线 {total:.0f}s（每秒一格）…  Ctrl-C 结束')
    awake = 0
    t0 = time.time()
    while time.time() - t0 < total:
        vals = grab(1.0)
        pct = high_pct(vals)
        bar = '█' * int(pct / 5) + '·' * (20 - int(pct / 5))
        state = '醒着' if pct > 90 else ('拉低' if pct < 5 else '悬空/噪声')
        print(f'  {time.time() - t0:5.1f}s  {bar} {pct:5.1f}%  {state}', flush=True)
        awake = awake + 1 if pct > 90 else 0
        if awake >= 2:
            print('\n✓ 总线已偏置（7V）。抓 3 秒解帧：')
            vals = grab(3.0, '/tmp/bus_awake.sr', '/tmp/bus_awake.csv')
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            import importlib
            mod = importlib.import_module('vpw_class2')
            fs, runs, tot = mod.read_runs('/tmp/bus_awake.csv')
            frames = mod.decode(runs, fs)
            ok = [f for f in frames if f.crc_ok]
            print(f'  帧数={len(frames)} CRC_OK={len(ok)}')
            for f in ok[:20]:
                print(f'   {f.t:7.3f}s  {f}  {mod.fmt_header(f)}')
            return 0
        time.sleep(0.1)
    print('\n✗ 一直没醒：检查 12V 是否到 A2，以及点火开关（A8+B12）是否打开。')
    return 1


if __name__ == '__main__':
    sys.exit(main())
