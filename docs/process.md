# 工具与过程

## 工具清单

| 工具 | 说明 |
|---|---|
| 逻辑分析仪 | 8 通道，fx2lafw 固件（Saleae 克隆板即可） |
| OBD 公头转接线 | 16 针转裸线，插诊断座取 2/4/5 |
| 电阻 | 1k ×2、**2.2k ×1** |
| WAGO 221-413 | 3 孔按压端子 ×4 |
| 笔记本 | sigrok-cli / PulseView |
| 万用表 | 认线、量电压 |
| 12V 电源 | 台架阶段用 |

## 现场

<table>
<tr>
<td><img src="images/setup_in_car.jpg" width="380"></td>
<td><img src="images/wiring_in_car.jpg" width="380"></td>
</tr>
<tr>
<td align="center">车里作业：笔记本 + 分析仪，PulseView 实时看波形</td>
<td align="center">仪表台下方的取电点与 WAGO 分压</td>
</tr>
</table>

![工具](images/tools_analyzer.jpg)

## 步骤

### 1. 找线

OBD 诊断座（面对插座）：

- 上排 1–8，下排 9–16；
- **2 号** = Class 2 数据；
- **4、5 号** = 地。

用万用表通断档从插头针脚找到对应裸线。

### 2. 搭分压

```
2 号 ──1k──┬──1k── DCH0
           │
          2.2k
           │
4/5 ───────┴────── GND
```

- 下臂用 **2.2k**，输出约 4.8V；
- 用 1k 时只有 3.5V，边沿慢，窄脉冲会被拉平。

### 3. 量电压（插分析仪之前）

| 测点 | 应该 |
|---|---|
| 2 号 对 车身 | 约 7V |
| 中间点 对 车身 | 约 4.8V |
| 输出 对 车身 | 约 4.8V |

### 4. 抓包

```bash
sigrok-cli -d fx2lafw --config samplerate=2000000 --channels D0 \
           --time 10000 -o capture.sr
```

- 采样率 2MHz（或 1MHz）；
- 只开 D0；
- 地要短、要实。

### 5. 解帧

```bash
sigrok-cli -i capture.sr -O csv -o capture.csv
python3 tools/class2_extract.py capture.csv
```

## 踩过的坑

| 现象 | 原因 | 解决 |
|---|---|---|
| 波形全是 0 | 没接信号 / 地没接 | 量电压 |
| 高电平只有一种宽度 | 分压输出太低（3.5V） | 下臂换 2.2k |
| 极性看着反了 | 探头接反 | 软件 `--invert`，或换线 |
| 帧长不是 8 的倍数 | 漏边沿 | 提高幅度、缩短线、加整形 |
| 模块乱报警 | 电瓶电压低（11V） | 先充电 |
