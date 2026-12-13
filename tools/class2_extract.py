#!/usr/bin/env python3
# ⚠️ 已过时（2026-12-14）：本脚本假设「SOF 后每个 dominant 脉冲 = 1 bit」，
# 这个假设是错的，解出来的 3 字节片段全部无效。请改用 vpw_class2.py。
"""从 sigrok/PulseView 抓包里提取 Class 2 帧，输出位串和字节。
用法: python3 class2_extract.py capture.csv [--gap 600]
"""
import csv, sys, re
from collections import Counter

FS_DEFAULT = 2_000_000

def load(path):
    fs = FS_DEFAULT
    with open(path, encoding='utf-8-sig', errors='ignore') as f:
        for line in f:
            m = re.search(r'Samplerate:\s*([0-9.]+)\s*([kKmM]?)Hz', line)
            if m:
                v=float(m.group(1)); u=m.group(2).lower()
                fs=v*(1e3 if u=='k' else 1e6 if u=='m' else 1)
                break
    prev=None; idx=0; tr=[]
    with open(path, newline='', encoding='utf-8-sig', errors='ignore') as f:
        for row in csv.reader(f):
            if not row: continue
            s=row[0].strip()
            if s.startswith(';') or s in ('logic',''): continue
            try: v=int(s)
            except ValueError: continue
            if prev is not None and v!=prev: tr.append((idx,prev))
            prev=v; idx+=1
    return fs, tr

def segments(fs, tr):
    return [((tr[i+1][0]-tr[i][0])/fs*1e6, tr[i][1]) for i in range(len(tr)-1)]

def extract(segs, gap=600, sof=(170,240)):
    frames=[]; i=0
    while i < len(segs):
        d,lv = segs[i]
        if sof[0] <= d <= sof[1]:
            data_level = 1 - lv
            bits=[]; j=i+1
            while j < len(segs):
                d2,l2 = segs[j]
                if l2 == data_level:
                    if d2 > gap: break
                    bits.append(1 if d2 < 96 else 0)
                else:
                    if d2 > gap and bits: break
                j+=1
            frames.append(bits); i=j
        else: i+=1
    return frames

def to_bytes(bits):
    out=bytearray()
    for k in range(0,len(bits)-7,8):
        v=0
        for b in bits[k:k+8]: v=(v<<1)|b
        out.append(v)
    return bytes(out)

def main():
    path=sys.argv[1]
    gap=int(sys.argv[sys.argv.index('--gap')+1]) if '--gap' in sys.argv else 600
    fs,tr=load(path); segs=segments(fs,tr); fr=extract(segs,gap)
    print(f'file={path} samplerate={fs/1e6:.1f}MHz edges={len(tr)} frames={len(fr)}')
    print('bit lengths:',Counter(len(b) for b in fr).most_common())
    print('top frames:')
    for data,n in Counter(to_bytes(b) for b in fr if len(b)>=24).most_common(12):
        print('  ',data.hex(' '),'x',n)

if __name__=='__main__':
    main()
