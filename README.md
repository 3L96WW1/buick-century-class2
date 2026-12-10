# Buick Century (W-body) — J1850 VPW / Class 2 Reverse Engineering

> 1999–2000 别克新世纪（Buick Century, W-body, 3.0 LW9）仪表总线的报文逆向记录。
> Reverse engineering notes for the Class 2 (J1850 VPW) bus behind the instrument cluster.

**状态 / Status:** 进行中（WIP）· 已识别心跳、档位、牵引力、车门状态；完整帧格式与 CRC 尚未破解。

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

| 项目 | 数值 |
|---|---|
| SOF | 约 210 µs |
| 位 1 | 低 60 µs + 高 125 µs |
| 位 0 | 低 120 µs + 高 60 µs |
| 位周期 | 约 190 µs |
| 帧间隔 | 约 50 ms |
| 心跳周期 | 0.5 s |

![波形](docs/images/wave_zoom.png)

## 已识别报文

### 心跳

| 帧 | 周期 | 说明 |
|---|---|---|
| `5B 9E FD` | 0.5 s | 恒定，可作保活帧 |

### 档位（单向 P→1 实测）

| 档位 | 报文签名 |
|---|---|
| P | 仅心跳（`40 BB 49` 在换档瞬间出现） |
| R | `9D FF BC` |
| N | `90 FC F2`、`50 BC FC`、`90 FC E5`、`50 BC EB`、`58 FE F5` |
| D | `90 FC E7`、`50 BC E9`、`58 FE 72` |
| 3 | `90 FC DE`、`50 BC D0`、`58 FE FD` |
| 2 | `90 FC DC`、`50 BC D2`、`58 FE D9` |
| 1 | `90 FC E3`、`50 BC ED`、`58 FE F3` |

### 牵引力（TRAC OFF）

| 状态 | 帧 | 差异 |
|---|---|---|
| 正常 | `40 9B 4F` / `00 BB 4F` | 第二字节 bit3 = 1 |
| TRAC OFF | `40 93 4F` / `00 B3 4F` | 第二字节 bit3 = 0 |

### 车门

| 事件 | 帧 |
|---|---|
| 开/关门 | `40 F3 3F` / `00 B3 3F`（事件型，只发一次） |

### 上电/配置

| 帧 | 说明 |
|---|---|
| `03 03 04` | 钥匙 ON 时出现 |
| `58 BF F2 27` | 插回仪表瞬间出现一次，疑似市场配置帧 |

> 拆掉仪表时空调显示华氏度，插回变摄氏度——仪表上电会广播市场配置。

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
# 抓 10 秒（2MHz，D0）
sigrok-cli -d fx2lafw --config samplerate=2000000 --channels D0 \
           --time 10000 -o capture.sr

# 转 CSV
sigrok-cli -i capture.sr -O csv -o capture.csv

# 解帧
python3 tools/class2_extract.py capture.csv
```

## 目录结构

```
docs/      针脚、接线、结论
tools/     解码与提取脚本
captures/  样例抓包
firmware/  预留（驱动固件在另一个仓库）
```

## 未解决 / Roadmap

- [ ] 完整帧格式与 CRC（目前只解出 3 字节片段，标准 J1850 CRC 不匹配）
- [ ] 转速、车速、水温、油量的字节
- [ ] 锁车/解锁、灯光、安全带等状态位
- [ ] 总线休眠/唤醒行为
- [ ] RP2040 / ESP32 的 VPW 收发固件
- [ ] 仪表驱动仓库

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
