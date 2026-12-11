# 抓包样例 / Capture Samples

本目录只放**小体积、已脱敏**的样例，方便别人复现和验证解码工具。
大文件（几十 MB 以上）请用 GitHub Release，不要直接提交。

## 文件

| 文件 | 场景 | 采样率 | 说明 |
|---|---|---|---|
| `sample_idle_2m.sr` | 怠速 | 2 MHz | 心跳 `5B 9E FD`、5C/5D 数据帧 |
| `sample_gear_oneway.sr` | P→R→N→D→3→2→1 单向 | 1 MHz | 档位签名，每档 10 秒 |

## 怎么打开

- **PulseView**：`File → Open` 选 `.sr`；
- **sigrok-cli**：

```bash
sigrok-cli -i sample_idle_2m.sr -O csv -o sample.csv
python3 ../tools/class2_extract.py sample.csv
```

## 隐私说明

- 文件内只含 **采样率、通道名** 等元数据，**不含 VIN、车牌、位置、时间戳**；
- 发布前已用字符串扫描检查，未发现 17 位 VIN 样式内容；
- 数据来自一台已注销的 1999–2000 别克世纪，不含个人信息；
- 如发现任何敏感内容，请开 Issue，我会立即删除。

## 许可

抓包数据以 **CC BY 4.0** 发布，仅供研究与学习。
