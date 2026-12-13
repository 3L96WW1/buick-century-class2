# 项目交接文档 · 别克世纪 Class 2 仪表台架

> 给「下一个会话」看的：读完这份就能接上，不用翻聊天记录。
> 最后更新：2026-12-14（协议破解当晚）

## 1. 项目目标

- 1999–2000 别克世纪（W-body，LW9 3.0），仪表已拆下做台架。
- 目标：用 RP2040（Pico）在台架上「冒充整车」，驱动仪表显示。

## 2. 协议（2026-12-14 破解）

**权威文档是 [frames.md](frames.md)**，这里只列要点：

- 物理层：空闲 recessive（7 V）；SOF = dominant 200 µs；短段 64 µs、长段 128 µs；
  EOD = recessive 200 µs；速率 10.4 kbps。
- **每一段电平 = 1 bit**：
  - recessive：短 = 0，长 = 1
  - dominant ：短 = 1，长 = 0
  - `bit = long ^ dominant`，字节 MSB-first
- 帧：`优先级 | 目标 | 源 | 数据… | CRC`，CRC = J1850 CRC-8（poly 0x1D、init 0xFF、末位取反）。
- 节点：`0x10` PCM、`0x28` EBCM、`0x40` BCM、`0x58` HVAC、`0x60` 仪表、`0x99` 未知；
  `0xEA`/`0xEB` 为功能地址（车身组 / 仪表组）。
- 每节点 2 s 一次 `E8 FF <源> 03` 心跳；EBCM 另有 500 ms 的 `88 25 28 07 00 18`。
- 档位 `68 EA 10 0A xx`（P=00 R=02 N=03 D=09 3=08 2=07 1=06）；调光 `A8 DF 60 91 xx`。
- 验证：6 份抓包 1400+ 帧，CRC 通过率 100%。

## 3. 工具

| 文件 | 用途 |
|---|---|
| `tools/vpw_class2.py` | CSV → 帧（自动判极性、CRC、统计、导出） |
| `tools/class2_encode.py` | 帧 → 电平段（固件参考实现，`--selftest`） |
| `tools/build_catalog.py` | 批量解码 `captures/*.csv` → `analysis/*.frames.csv` |
| `tools/report.py` | 生成 [messages.md](messages.md) |
| `firmware/rp2040/vpw_heartbeat/` | Pico 发送固件（已按新编码重写，编译通过） |

## 4. 台架现状（2026-12-14 01:25）

已跑通：BOOTSEL 烧录、串口命令（`STATUS`/`MEAS`/`PIN`/`HB`）、
`PIN 1` 曾能把总线拉低（三极管链路当时是通的）。

当前坏掉 / 待恢复：

1. **三极管烧了**（换 20k 时过热，有烧焦味，摸到烫手）——C-E 开路，`PIN 1` 拉不低总线。
   换 2N3904：平面对自己、脚朝下 = 左 E、中 B、右 C。
2. **Pico 从 USB 掉线**（`/dev/ttyACM0` 消失），重插即可。
3. **分压设计要改**：这块表单接时总线偏置只有约 **11 kΩ 到 7 V**，
   挂 10k/10k 后 B2 掉到 4.5 V；而分析仪输入阻抗只有几十 k，
   会把中点拖到判决门限（≈2.2 V）→ 波形变成 1–20 µs 抖动。
   车上能用是因为用 1k/2.2k 低阻分压。
   → 台架上三选一：**Pico ADC 直采**（`class2_trx`，中点接 GP26）、
   **74HC14 缓冲**后接 D0、或低阻分压 + 独立 7 V 偏置。
4. 仪表在总线上没人说话时约 20 s 后停止发送（只剩偏置）。

### ⚠️ 安全

接线一律先断总电和点火；三极管过热会烫伤；12 V 支路要有保险和限流。

## 5. 下一步

1. 复位 Pico → 烧新固件；
2. `MEAS` / `PIN 1` / `PIN 0` 验证三极管链路；
3. `HB ON` → 抓包 → `python3 tools/vpw_class2.py xxx.csv` 应解出 `E8 FF 10 03 B3`；
4. 仪表上电，逐个加入 EBCM / BCM 心跳，看故障灯；
5. 发 `68 EA 10 0A 09 46` 看档位；
6. 转速/车速/水温/油量仍需「车在跑」的数据或逐字节试探（注意车速会让里程累加）。

## 6. 数据位置

- 抓包：`~/cluster-lab/captures/`（3.3 G）
- 逐帧结果：`~/cluster-lab/analysis/*.frames.csv`
- 台架/车上原始记录：本文档 + [findings.md](findings.md)
