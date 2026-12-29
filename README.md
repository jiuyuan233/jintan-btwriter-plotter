# 金干 BtWriter 写字机上位机（JinGan BtWriter Plotter）

> 不用官方软件，直接用 Python 通过串口驱动金干（JinGan）**BtWriter** 系列写字机写汉字文章。
> 支持「稿纸模板」排版、图形化点动控制、电子围栏、实时记录坐标。

![界面预览](docs/images/gui.png)

---

## 这是什么

一台金干写字机本质上就是一台 **标准 GRBL 控制器**（固件 Grbl_ESP32 1.3a，机型名 `BtWriter`，CH340 串口，115200 波特率）。
它没有私有协议，所以**不需要官方软件**，任何会发 GRBL 指令的程序都能驱动它。

本仓库提供一套完整的开源上位机：

| 文件 | 作用 |
|---|---|
| `scripts/writer_gui.py` | **图形化控制台**（tkinter）：点动、归角原点、电子围栏、记录坐标、写文章 |
| `scripts/article2gcode.py` | 文章 → 按稿纸模板排版的 G-code（带 PNG 预览） |
| `scripts/text2gcode.py` | 单行文字 → 单线笔画 G-code（含 Hershey 字库解析） |
| `scripts/writer.py` | 命令行版上位机（状态 / 点动 / 落笔 / 流水线） |
| `scripts/record_line.py` | 记录当前坐标到 `points.json` |
| `templates/gaozhi_15.json` | **稿纸 15 行模板**（实测参数） |
| `fonts/` | 开源中文单线字库（chinese-hershey-font，MIT） |
| `docs/` | 设备协议、模板说明 |

---

## 快速开始（全新 Windows）

前提：Windows 10/11，装好 [Python 3.9+](https://www.python.org/downloads/)（安装时勾选 **Add Python to PATH**）。

> 已在英文版 Windows（cp1252 控制台）下验证不报错；脚本会自动把输出流设为 UTF-8。

1. 双击 **`安装依赖.bat`**（自动安装 `pyserial`、`pillow`）
2. 双击 **`启动.bat`**（打开图形界面，无黑框）
3. 界面里选串口（一般自动识别 `COMx`）→ 点 **连接**
4. 点动 / 记录坐标 / 写文章

> 也可以手动：`pip install -r requirements.txt`，然后 `python scripts/writer_gui.py`

---

## 图形界面用法

- **原点**：`归角原点`（驱动笔撞向右下角+最高点，会撞墙，约 20–30 秒）；`把当前点设为原点(G92)`；`回原点`
- **点动**：方向键 ↑↓←→ 或按钮，步长可填（默认 10mm），速度可调
- **电子围栏**：`X/Y ∈ [-275, +15]`、`Z ∈ [0, 12]`，越界点动直接拒绝，防撞墙
- **位置记录**：到某个位置点 `记当前点`，存进 `points.json`，可 `回这个点`
- **✎ 写文章…**：粘贴文章 → 预览 → 开始书写（按稿纸模板排版）

---

## 坐标约定（右下角原点）

| 轴 | 方向 |
|---|---|
| X | 向右为正（+），向左为负（−） |
| Y | 向下为正（+，靠近你），向上为负（−，远离你） |
| Z | 正为落笔（下压），负为抬笔 |

归角后 `MPos 0,0,0` = 台面右下角内缩 20mm 的位置，`Z=0` = 笔的最高点。

---

## 稿纸 15 行模板

从实机三点实测得到（见 `docs/稿纸模板.md`）：

- 第 1 行起点 `(-230, -251)`，行距 **14mm**，行长 **156mm**
- 每行 **26 字**（6mm/字），共 **15 行**
- 字写在行线上方

改 `templates/gaozhi_15.json` 即可调整字高、行距、每行字数、落笔深度、书写速度。

---

## 命令行示例

```bat
REM 文章 → G-code + 预览图
python scripts\article2gcode.py "@article.txt" out.gcode --png out.png

REM 单行文字（Hershey 字库）
python scripts\text2gcode.py fonts\Heiti.hf.txt "你好世界" out.gcode --size 10 --png out.png

REM 查状态 / 点动 / 落笔 / 发送
python scripts\writer.py info
python scripts\writer.py jog X 5
python scripts\writer.py stream out.gcode
```

---

## 安全提醒

- 这台机器**没有限位开关**，`$20` 软限位和 `$22` 回零都关闭；防撞靠本软件的电子围栏和归角流程。
- 归角会撞墙（物理找零），**只在需要时做一次**，其余都在电子围栏内。
- 落笔深度 `z_down` 默认 10mm，**首次使用请先空走/小样确认笔尖能触纸**。

---

## 依赖与许可

- 依赖：`pyserial`、`pillow`（见 `requirements.txt`）
- 字库： [chinese-hershey-font](https://github.com/LingDong-/chinese-hershey-font)（MIT）
- 本项目代码：MIT，见 `LICENSE`

---

## 相关

- GRBL 协议：https://github.com/gnea/grbl/wiki
- Grbl_ESP32：https://github.com/bdring/Grbl_Esp32
- 同类开源：https://github.com/NikEdtech/grbl-pen-plotter 、 https://github.com/Symb0x76/PenKaku
