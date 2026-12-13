# RP2040 / Pico · Class 2 发送固件

按 **2026-12-14 实测波形** 重写的 GM Class 2 / J1850 VPW 发送端。
旧的「一位一个脉冲」版本已废弃。

两个 sketch：

| 目录 | 用途 |
|---|---|
| `vpw_heartbeat/` | 最小发送器：单帧收发调试（HB / SEND / RAW / CRC / PIN / MEAS） |
| `car_sim/` | 台架整车仿真：按实车周期广播 PCM/EBCM/BCM/HVAC 心跳 + 档位帧 |

## 编码（和 [docs/frames.md](../../docs/frames.md) 一致）

```
空闲(recessive) → SOF(dominant 200 µs) → 数据段 → EOD(recessive 200 µs)
数据段：电平每段交替，每段 1 bit
    recessive：短 64 µs = 0，长 128 µs = 1
    dominant ：短 64 µs = 1，长 128 µs = 0
字节 MSB-first；CRC = J1850 CRC-8（poly 0x1D, init 0xFF, 末位取反）
```

`tools/class2_encode.py` 是同一套规则的参考实现（自带往返自检）。

## 硬件

```
Pico GP2 ──1k── 2N3904 基极
                发射极 ── GND
                集电极 ── Class 2 总线（B2）
总线 ──10k──+──10k── GND      ← 分压给分析仪 D0（3.5 V）／Pico ADC
             │
            D0
```

- 三极管做**开漏**：GPIO 高 → 三极管导通 → 总线拉低（dominant）；
- 总线空闲靠模块内部偏置（约 1.8 k，7 V）；
- **不要**把 12 V 直接接总线，也不要把 3.3 V 直接接总线。

## 编译 / 烧录

```bash
CLI=~/cluster-lab/tools/arduino/arduino-cli
FQBN=rp2040:rp2040:rpipico

$CLI compile --fqbn $FQBN vpw_heartbeat
$CLI upload  -p /dev/ttyACM0 --fqbn $FQBN vpw_heartbeat
```

> 上传前板子要在 BOOTSEL 模式（按住 BOOTSEL 插 USB，或 `upload` 自动 1200 bps 复位）。
> 如果串口无响应，先物理复位再试。

## 串口命令（115200）

| 命令 | 作用 |
|---|---|
| `HB ON` / `HB OFF` | 每 2 s 发 PCM 心跳 `E8 FF 10 03`（自动 CRC） |
| `SEND E8 FF 10 03` | 发送任意帧，自动补 CRC |
| `RAW E8 FF 10 03 B3` | 原样发送（不补 CRC） |
| `CRC E8 FF 10 03` | 只计算并打印 CRC |
| `PIN 1` / `PIN 0` | 直接拉低 / 释放总线（查线用） |
| `POL 1` / `POL 0` | 反相（NPN 开漏，默认）/ 非反相 |
| `MEAS` | 读 A0/A1/A2 电压（可当简易电压表） |
| `STATUS` | 打印当前状态 |

## 验证步骤（台架）

1. `MEAS`：分压点应约 3.5 V（总线 7 V）；
2. `PIN 1` → 总线 0 V，`MEAS` 应降到 0 V（验证三极管链路）；
3. `HB ON` → 分析仪抓 D0，`tools/vpw_class2.py` 应能解出 `E8 FF 10 03 B3` 且 CRC OK；
4. 仪表通电 → 看故障灯是否随我们发的节点心跳变化。

## 已知限制

- 目前只发不收（没有 RX 状态机）。要「应答轮询」需要接收：可以用 PIO 采样 D0，
  或加比较器接 GPIO 做边沿中断；
- 发送期间关中断约 4 ms，USB 串口偶尔会丢一个字符，属正常。

## car_sim（整车仿真器）

上电后 `SIM ON`，会按实车周期发：

| 帧 | 周期 |
|---|---|
| `E8 FF 10 03`（PCM） | 2 s |
| `E8 FF 28 03`（EBCM） | 2 s |
| `E8 FF 40 03`（BCM） | 2 s |
| `E8 FF 58 03`（HVAC） | 2 s |
| `88 25 28 07 00`（EBCM 状态） | 500 ms |

`GEAR D` 会发 `68 EA 10 0A 09` + `88 3B 10 03 08`，可试 P/R/N/D/3/2/1。

> 注意：仿真器只发「主动广播」，不去应答仪表的轮询；
> 仪表若对轮询超时报警，下一步要加接收（PIO 采样 B2）再按地址应答。
