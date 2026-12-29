"""金干 BtWriter 写字机 —— 文字 → 单线笔画 → G-code。

字库: chinese-hershey-font (LingDong-/chinese-hershey-font, MIT)
      fonts/Heiti.hf.txt  (20975 汉字)

用法:
    py text2gcode.py fonts/Heiti.hf.txt "你好世界" out.gcode --size 10 --line 14
    py text2gcode.py fonts/Heiti.hf.txt "欢迎使用" out.gcode --z-down 15 --preview out.png
"""

from __future__ import annotations

import console_utf8
console_utf8.setup()

import argparse
import sys
from dataclasses import dataclass, field

ORD_R = ord("R")


# --------------------------------------------------------------------------
# Hershey 解析
# --------------------------------------------------------------------------
class HersheyFont:
    def __init__(self, path: str):
        self.glyphs: dict[int, list[list[tuple[float, float]]]] = {}
        self.widths: dict[int, float] = {}
        with open(path, "r", encoding="utf-8") as f:
            for raw in f:
                line = raw.rstrip("\n")
                if len(line) < 8:
                    continue
                try:
                    cp = int(line[:5])
                except ValueError:
                    continue
                entry = line[5:]
                # 格式: 前3位校验和 + 2位 bounding box + 坐标串
                content = entry[5:]
                strokes: list[list[tuple[float, float]]] = []
                cur: list[tuple[float, float]] = []
                i = 0
                while i + 1 < len(content):
                    pair = content[i:i + 2]
                    i += 2
                    if pair == " R":
                        if cur:
                            strokes.append(cur)
                            cur = []
                        continue
                    x = ord(pair[0]) - ORD_R
                    y = ord(pair[1]) - ORD_R
                    cur.append((float(x), float(y)))
                if cur:
                    strokes.append(cur)
                self.glyphs[cp] = strokes

    def get(self, ch: str):
        return self.glyphs.get(ord(ch))


# 字形坐标范围：Heiti 以 0 为中心，x ∈ [-25, 25]，y ∈ [-25, 25]（y 向上为正）
FONT_BOX = 50.0
FONT_ORIGIN = 25.0


def norm_point(p: tuple[float, float]) -> tuple[float, float]:
    """把 Hershey 坐标转为屏幕坐标：x ∈ [0,50] 向右，y ∈ [0,50] 向下。"""
    return (p[0] + FONT_ORIGIN, FONT_ORIGIN - p[1])


@dataclass
class LayoutConfig:
    font_size_mm: float = 10.0      # 每字占的大小（毫米）
    line_height_mm: float = 14.0    # 行距（基线到基线）
    char_spacing_mm: float = 0.0    # 额外字间距
    margin_x_mm: float = 15.0       # 左边距
    margin_y_mm: float = 15.0       # 上边距
    page_width_mm: float = 180.0    # 可写宽度，超出自动换行
    line_spacing_factor: float = 1.0


@dataclass
class GcodeConfig:
    z_up: float = 0.0
    z_down: float = 15.0
    z_feed: int = 1000
    draw_feed: int = 2500
    travel_feed: int = 5000
    dwell_pen_down_ms: int = 0
    end_return: bool = True


def layout_text(text: str, font: HersheyFont,
                lay: LayoutConfig) -> list[tuple[str, float, float]]:
    """返回 (字符, x_mm, y_mm) 的放置列表，自动换行。"""
    scale = lay.font_size_mm / FONT_BOX
    placed: list[tuple[str, float, float]] = []
    x = lay.margin_x_mm
    y = lay.margin_y_mm
    line_no = 0
    for ch in text:
        if ch == "\n":
            line_no += 1
            x = lay.margin_x_mm
            y = lay.margin_y_mm + line_no * lay.line_height_mm
            continue
        if ch == " ":
            x += lay.font_size_mm * 0.5
            continue
        strokes = font.get(ch)
        if strokes is None:
            # 字库里没有：用占位框表示
            strokes = [[(-25, -25), (25, -25), (25, 25), (-25, 25), (-25, -25)]]
        if x + lay.font_size_mm > lay.margin_x_mm + lay.page_width_mm:
            line_no += 1
            x = lay.margin_x_mm
            y = lay.margin_y_mm + line_no * lay.line_height_mm
        placed.append((ch, x, y))
        x += lay.font_size_mm + lay.char_spacing_mm
    return placed


def text_to_gcode(text: str, font: HersheyFont, lay: LayoutConfig,
                  gc: GcodeConfig) -> list[str]:
    scale = lay.font_size_mm / FONT_BOX
    out: list[str] = [
        "G21",
        "G90",
        "G94",
        f"F{gc.draw_feed}",
        f"G1 Z{gc.z_up:g} F{gc.z_feed}",   # 先确保笔抬起
    ]
    for _ch, gx, gy in layout_text(text, font, lay):
        strokes = font.get(_ch) or [[(-25, -25), (25, -25), (25, 25), (-25, 25), (-25, -25)]]
        for stroke in strokes:
            if not stroke:
                continue
            # 先空走到描边起点（抬笔状态）
            n0 = norm_point(stroke[0])
            sx0 = gx + n0[0] * scale
            sy0 = -(gy + n0[1] * scale)
            out.append(f"G0 X{sx0:.3f} Y{sy0:.3f} F{gc.travel_feed}")
            if gc.dwell_pen_down_ms > 0:
                out.append(f"G4 P{gc.dwell_pen_down_ms / 1000.0:g}")
            out.append(f"G1 Z{gc.z_down:g} F{gc.z_feed}")   # 落笔
            for (px, py) in stroke[1:]:
                n = norm_point((px, py))
                x = gx + n[0] * scale
                y = -(gy + n[1] * scale)
                out.append(f"G1 X{x:.3f} Y{y:.3f} F{gc.draw_feed}")
            out.append(f"G1 Z{gc.z_up:g} F{gc.z_feed}")     # 抬笔
    if gc.end_return:
        out.append("G0 X0 Y0 F{0}".format(gc.travel_feed))
    return out


# --------------------------------------------------------------------------
# 简易预览（无需 PIL，直接输出 SVG）
# --------------------------------------------------------------------------
def gcode_to_svg(gcode: list[str], path: str, width: float = 200, height: float = 260):
    import re
    xs, ys = [], []
    pts: list[tuple[str, float, float]] = []
    cur = (0.0, 0.0)
    pen_down = False
    for line in gcode:
        line = line.strip()
        if not line or line.startswith(";"):
            continue
        m = re.match(r"G(0|1)\b(.*)", line)
        if m:
            body = m.group(2)
            mx = re.search(r"X(-?\d+\.?\d*)", body)
            my = re.search(r"Y(-?\d+\.?\d*)", body)
            nx = float(mx.group(1)) if mx else cur[0]
            ny = float(my.group(1)) if my else cur[1]
            if m.group(1) == "0":
                pts.append(("M", nx, ny))
            elif pen_down:
                pts.append(("L", nx, ny))
            cur = (nx, ny)
            continue
        mz = re.search(r"Z(-?\d+\.?\d*)", line)
        if mz:
            pen_down = float(mz.group(1)) > 0.01

    # 计算包围盒
    for t, x, y in pts:
        xs.append(x); ys.append(y)
    if not xs:
        return
    minx, maxx = min(xs), max(xs)
    miny, maxy = min(ys), max(ys)
    pad = 5
    w = maxx - minx + 2 * pad
    h = maxy - miny + 2 * pad
    scale = min((width - 10) / w, (height - 10) / h)
    def tx(x): return (x - minx + pad) * scale + 5
    def ty(y): return (y - miny + pad) * scale + 5

    segs = []
    p = None
    for t, x, y in pts:
        if t == "M":
            p = (x, y)
        elif p:
            segs.append(f'<line x1="{tx(p[0]):.2f}" y1="{ty(p[1]):.2f}" x2="{tx(x):.2f}" y2="{ty(y):.2f}"/>')
            p = (x, y)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">'
        f'<rect width="100%" height="100%" fill="white"/>'
        f'<g stroke="black" stroke-width="1.2" fill="none">'
        + "\n".join(segs) +
        '</g></svg>'
    )
    with open(path, "w", encoding="utf-8") as f:
        f.write(svg)


def gcode_to_png(gcode: list[str], path: str, width: int = 900, height: int = 1100):
    """把 G-code 里的 G0/G1 轨迹渲染成 PNG（笔落下的段画黑线）。"""
    import re
    from PIL import Image, ImageDraw

    segs: list[tuple[float, float, float, float, bool]] = []
    cur = [0.0, 0.0]
    pen_down = False
    for line in gcode:
        line = line.split(";")[0].strip()
        if not line:
            continue
        # Z 单独先处理：G1 Z15 不能当 XY 移动
        mz = re.search(r"\bZ(-?\d+\.?\d*)", line)
        mx = re.search(r"\bX(-?\d+\.?\d*)", line)
        my = re.search(r"\bY(-?\d+\.?\d*)", line)
        if mx or my:
            nx = float(mx.group(1)) if mx else cur[0]
            ny = float(my.group(1)) if my else cur[1]
            is_g0 = line.startswith("G0")
            segs.append((cur[0], cur[1], nx, ny, pen_down and not is_g0))
            cur = [nx, ny]
        if mz:
            pen_down = float(mz.group(1)) > 0.01

    if not segs:
        return
    xs = [s[0] for s in segs] + [s[2] for s in segs]
    ys = [s[1] for s in segs] + [s[3] for s in segs]
    minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)
    pad = 10.0
    w = max(maxx - minx, 1.0) + 2 * pad
    h = max(maxy - miny, 1.0) + 2 * pad
    scale = min((width - 40) / w, (height - 40) / h)

    img = Image.new("RGB", (width, height), "white")
    d = ImageDraw.Draw(img)

    def tx(x): return (x - minx + pad) * scale + 20
    def ty(y): return (y - miny + pad) * scale + 20

    for x0, y0, x1, y1, down in segs:
        color = (20, 20, 20) if down else (230, 190, 190)
        wdt = 2 if down else 1
        d.line([tx(x0), ty(y0), tx(x1), ty(y1)], fill=color, width=wdt)
    img.save(path)


def main():
    ap = argparse.ArgumentParser(description="文字 → 单线笔画 → 写字机 G-code")
    ap.add_argument("font", help="Hershey 中文字库 .hf.txt")
    ap.add_argument("text", help="要写的文字（可用 \\n 换行）")
    ap.add_argument("out", help="输出 .gcode 文件")
    ap.add_argument("--size", type=float, default=10.0, help="字大小 mm")
    ap.add_argument("--line", type=float, default=14.0, help="行距 mm")
    ap.add_argument("--margin-x", type=float, default=15.0)
    ap.add_argument("--margin-y", type=float, default=15.0)
    ap.add_argument("--page-width", type=float, default=180.0)
    ap.add_argument("--z-up", type=float, default=0.0)
    ap.add_argument("--z-down", type=float, default=15.0)
    ap.add_argument("--z-feed", type=int, default=1000)
    ap.add_argument("--draw-feed", type=int, default=2500)
    ap.add_argument("--travel-feed", type=int, default=5000)
    ap.add_argument("--preview", help="同时输出 SVG 预览")
    ap.add_argument("--png", help="同时输出 PNG 预览")
    args = ap.parse_args()

    text = args.text.replace("\\n", "\n")
    font = HersheyFont(args.font)
    lay = LayoutConfig(
        font_size_mm=args.size, line_height_mm=args.line,
        margin_x_mm=args.margin_x, margin_y_mm=args.margin_y,
        page_width_mm=args.page_width,
    )
    gc = GcodeConfig(z_up=args.z_up, z_down=args.z_down, z_feed=args.z_feed,
                     draw_feed=args.draw_feed, travel_feed=args.travel_feed)
    gcode = text_to_gcode(text, font, lay, gc)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write("\n".join(gcode) + "\n")
    print(f"已写 {args.out}，共 {len(gcode)} 行 G-code")
    missing = [c for c in set(text) if c not in "\n\r\t " and font.get(c) is None]
    if missing:
        print("字库缺字:", "".join(missing))
    if args.preview:
        gcode_to_svg(gcode, args.preview)
        print("SVG 预览已写", args.preview)
    if args.png:
        gcode_to_png(gcode, args.png)
        print("PNG 预览已写", args.png)


if __name__ == "__main__":
    main()
