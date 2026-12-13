# Buick Century (W-body) — J1850 VPW / Class 2 Reverse Engineering

> 1999–2000 别克新世纪（Buick Century, W-body, 3.0 LW9）仪表总线的报文逆向记录。
> Reverse engineering notes for the Class 2 (J1850 VPW) bus behind the instrument cluster.

**状态 / Status:** 进行中（WIP）· **2026-12-14：帧格式与 CRC 已破解** —— 每一段电平承载 1 bit，J1850 CRC-8，6 份抓包 1400+ 帧全部通过校验。已解出节点地址、心跳（SOH）、档位、调光、ABS/刹车等报文；转速 / 车速 / 水温 / 油量的字段仍待定位。

---

## 这是什么

这辆车已经脱审报废，但仪表被拆下来做台架实验。目标是把仪表重新驱动起来：先听懂它在车上听到的报文，再用 MCU（RP2040 / ESP32）仿真整车，让仪表在桌面上"复活"。

本仓库只做**协议逆向与抓包工具**；仪表驱动的固件会放在另一个仓库。

## 车辆与总线

| 项目 | 内容 |
|---|---|
| 车型 | 1999–2000 别克新世纪 / Century（W-body） |
| 发动机 | 3.0 L LW9 V6 |
| 总线 | GM Class 2，J1850 VPW，单线 |
| 仪表连接器 | 12110088，24 针 Micro-Pack 100 |
| 数据针脚 | B2（电路 1036），对应 OBD 诊断座 2 号针 |

![仪表 24 针定义](docs/images/pinout_diagram_bilingual.png)

## 抓包硬件

```
OBD 2 号 ──1k──┬──1k── DCH0
               │
              2.2k
               │
OBD 4/5 ───────┴────── GND
```

- 逻辑分析仪：fx2lafw（Saleae 8ch 克隆板即可）
- 采样率：1–2 MHz，通道 D0
- 软件：sigrok-cli / PulseView

> **2.2k 是关键**：把分压输出从 3.5V 抬到 4.8V，边沿变陡，才能稳定区分 60/125µs 的脉冲。

![抓包接线](docs/images/capture_wiring2.png)

## 工具与过程 / Tools & Process

<table>
<tr>
<td><img src="docs/images/setup_in_car.jpg" width="300"></td>
<td><img src="docs/images/wiring_in_car.jpg" width="300"></td>
<td><img src="docs/images/tools_analyzer.jpg" width="300"></td>
</tr>
<tr>
<td align="center">车里作业：笔记本 + 分析仪</td>
<td align="center">仪表台下的取电点与分压</td>
<td align="center">分析仪、OBD 尾线、WAGO</td>
</tr>
</table>

详细步骤、工具清单和踩坑记录见 [docs/process.md](docs/process.md)。

## 实测信号参数

| 项目 | 数值 | 说明 |
|---|---|---|
| 总线空闲 | 7 V（recessive） | 模块内部偏置约 1.8 kΩ |
| SOF | 200 µs dominant | |
| 短段 | 64 µs | 边沿慢时实测 58–72 µs |
| 长段 | 128 µs | 实测 120–137 µs |
| EOD | 200 µs recessive | |
| 速率 | **10.4 kbps** | 一个 dominant+recessive 对 = 2 bit |
| 心跳周期 | 2 s（每节点） | 台架实测 750 ms 轮询 |

![波形](docs/images/wave_zoom.png)

## 帧格式（2026-12-14 破解）

SOF 之后电平**每段交替，每段 1 bit**：

| 段 | 短（64 µs） | 长（128 µs） |
|---|---|---|
| recessive（7 V） | `0` | `1` |
| dominant（0 V） | `1` | `0` |

`bit = long ^ dominant`，字节 MSB-first。帧 = `优先级 | 目标 | 源 | 数据… | CRC`，
CRC 为 SAE J1850 CRC-8（poly 0x1D、init 0xFF、末位取反）。

完整协议、节点地址表、全部报文见 **[docs/frames.md](docs/frames.md)**。

## 已识别报文（节选）

### 节点心跳（SOH，每 2 s）

| 完整帧 | 源 | 节点 |
|---|---|---|
| `E8 FF 10 03 B3` | 0x10 | PCM |
| `E8 FF 28 03 28` | 0x28 | EBCM（ABS/牵引力） |
| `E8 FF 40 03 ED` | 0x40 | BCM |
| `E8 FF 58 03 03` | 0x58 | HVAC |
| `E8 FF 60 03 98` | 0x60 | 仪表 |

另有 EBCM 每 500 ms 的 `88 25 28 07 00 18`。

### 档位（实测 P→1）

| 档位 | PCM 报文 |
|---|---|
| P | `68 EA 10 0A 00 B3` |
| R | `68 EA 10 0A 02 89` |
| N | `68 EA 10 0A 03 94` |
| D | `68 EA 10 0A 09 46` |
| 3 | `68 EA 10 0A 08 5B` |
| 2 | `68 EA 10 0A 07 E0` |
| 1 | `68 EA 10 0A 06 FD` |

### 调光

| 帧 | 说明 |
|---|---|
| `A8 DF 60 91 xx` | 仪表广播背光亮度，`xx` = 0x2E（暗）…0xE4（亮） |

### 上电/配置

仪表上电会广播自己的 SOH 并轮询其它节点；拆掉仪表时空调显示华氏度、插回变摄氏度，
说明仪表在总线上参与了「市场配置」的传递（具体报文待定位，旧记录的 `58 BF F2 27` 已作废）。

## 不走总线的信号

| 信号 | 针脚 | 方式 |
|---|---|---|
| 手刹 | — | 开关拉地 |
| 转向灯 | A10 / A11 | 12V |
| 远光 | B7 | 12V |
| 背光使能 | A5 | 12V |
| 背光亮度 | A7 | PWM |

## 复现

```bash
CLI=~/cluster-lab/downloads/sigrok-cli-linux/run.sh

# 抓 10 秒（2 MHz，D0）
$CLI -d fx2lafw --config samplerate=2000000 --channels D0 --time 10000 -o capture.sr
$CLI -i capture.sr -O csv -o capture.csv

# 解帧（自动判极性 + CRC 校验 + 统计）
python3 tools/vpw_class2.py capture.csv
python3 tools/vpw_class2.py capture.csv --stats
python3 tools/vpw_class2.py capture.csv --csv frames.csv

# 编码一帧看看（固件发送用的段表）
python3 tools/class2_encode.py E8 FF 10 03
python3 tools/class2_encode.py --selftest

# 批量解码整个 captures/ 目录 → analysis/
python3 tools/build_catalog.py ~/cluster-lab/captures ~/cluster-lab/analysis
python3 tools/report.py ~/cluster-lab/analysis docs/messages.md
```

## 目录结构

```
docs/       针脚、接线、协议与结论（frames.md = 协议 + 报文目录）
tools/      解码 / 编码 / 批量分析脚本
captures/   样例抓包
firmware/   RP2040 发送固件（firmware/rp2040/vpw_heartbeat）
```

## 未解决 / Roadmap

- [x] 完整帧格式与 CRC（2026-12-14 破解：每段 1 bit + J1850 CRC-8）
- [x] 节点地址表（0x10 PCM / 0x28 EBCM / 0x40 BCM / 0x58 HVAC / 0x60 仪表）
- [x] 档位、调光、心跳报文
- [ ] 转速、车速、水温、油量的字节
- [ ] 锁车/解锁、安全带、门未关等状态位
- [ ] 总线休眠/唤醒行为
- [ ] RP2040 发送固件上车验证（编码已按实测重写）
- [ ] 仪表驱动 / 整车仿真器

## 贡献

欢迎同平台车主（Century / Regal / Grand Prix / Cutlass）补充抓包。请附上：

- 车型、年款、发动机；
- 操作场景（做了什么动作）；
- `.sr` 或 `.csv` 文件；
- 仪表/空调的可见反应。

## 免责声明

- 本项目仅用于报废车辆的研究与学习；
- 不涉及任何在用车改装、里程修改或排放规避；
- 与通用汽车（GM）无关；
- 抓包数据可能包含 VIN 等信息，分享前请自行清理。

## License

- 代码：MIT
- 文档与图片：CC BY 4.0
