# 项目交接文档 · 别克世纪 Class 2 仪表台架

> 给“下一个会话”看的：读完这份就能接上，不用翻聊天记录。

## 1. 项目目标

- 1999–2000 别克世纪（W-body，LW9 3.0），仪表已拆下做台架。
- 目标：用 RP2040（Pico）在台架上“冒充整车”，驱动仪表显示。
- 仓库：https://github.com/3L96WW1/buick-century-class2

## 2. 目录

```
~/cluster-lab/                 （软链接到下面）
~/Documents/deepseek-harness/server/buick-century/lab/
├── captures/   抓包（.sr/.csv，3.3G）
├── docs/       手册、图表、说明
├── tools/      解码脚本 + sigrok
├── repo/       GitHub 仓库
└── backup/     Pico 原键盘固件
```

## 3. 已确认的硬件事实

- 仪表连接器 12110088，24 针；
- B2 = Class 2（唯一数据线，灰线）；
- A2 常电、A8/B12 点火、A1/A12 地；
- A5 驻车灯（12V 使能背光）、A7 调光 PWM（12V 100% 最亮）；
- B5 = SES（离散，疑似低有效）；
- 总线空闲约 **7V**，内部偏置约 **1.8k**；
- 用 2.2k/1k 分压会把总线拉到 4.5V（负载太重），**改用 10k/10k**。

## 4. 软件现状

- Pico 已刷 **Arduino-Pico** 固件（不是 CircuitPython）；
- 固件位置：`repo/firmware/rp2040/vpw_heartbeat/vpw_heartbeat.ino`；
- 串口命令：
  - `HB ON` / `HB OFF`
  - `RAW 5B 9E FD`
  - `CRC 5B 9E`
  - `PIN 0` / `PIN 1`（直接控制三极管）
  - `POL 0` / `POL 1`（非反相 / 反相）
  - `MEAS`（读 A0/A1/A2）
  - `STATUS`
- GP2 波形已验证正确：SOF 210µs，位 1=60/125，位 0=120/60。

## 5. 当前卡点

1. **三极管/面包板接触不可靠**：ADC 读数不随 PIN 变化，总线常被拉低；
2. **没有能测电压的万用表**（现有表只能测电阻/通断）；
3. **帧格式/CRC 未解**：目前只有 3 字节 `5B 9E FD`，TRAC 等帧不被接受。

## 6. 关键结论（避免重复踩坑）

- “故障灯全灭”不是成功标志：SES 是离散，ABS/气囊/油量缺模块本来就会亮；
- 自检后灯灭是正常灯泡检查；
- 直连 GP2 到 B2 会打坏 Pico/仪表，必须三极管开漏；
- WAGO 夹电阻细腿不可靠，要焊线或拧线。

## 7. 下一步（建议顺序）

1. 买万用表（带 V⎓）和 LCR-T4 元件测试仪；
2. 把三极管 + 10k/10k 分压焊在洞洞板上，只留 GP2/GND/B2/D0 四个端子；
3. 先验分压：B2 7V → D0 3.5V；
4. 再验三极管：GP2 高 → B2 0V；
5. 发 `HB ON`，分析仪抓 B2，确认 `5B 9E FD` 上总线；
6. 最后再解完整帧/CRC。

## 8. 关键文件

- `docs/frames.md`：已观测报文总表
- `docs/findings.md`：结论与踩坑
- `docs/bench-power.md`：供电接线
- `docs/capture-plan.md`：待抓清单
- `captures/`：台架/车上抓包
