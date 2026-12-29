"""把文章（中文）按「稿纸 15 行」模板排成 G-code。

用法:
    py article2gcode.py "静夜思" out.gcode --template templates/gaozhi_15.json
    py article2gcode.py article.txt out.gcode --png out.png

约定（来自用户实测）:
    第 1 行基线起点  = (line_x_start, line_y_start) = (-230, -251)
    行距            = 14 mm
    每行长度        = 156 mm
    字写在线上方（字宽 = 字高 = 6mm）
    每行 26 个字（156 / 6）
"""

from __future__ import annotations

import console_utf8
console_utf8.setup()

import argparse
import json
import os
import re

from text2gcode import HersheyFont, gcode_to_png


def load_template(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def layout_article(text: str, tpl: dict):
    """把文章拆成逐行的字列表。"""
    cols = tpl["chars_per_line"]
    lines = []
    for para in text.split("\n"):
        para = para.strip()
        if not para:
            continue
        # 简单按字符数折行
        for i in range(0, len(para), cols):
            lines.append(para[i:i + cols])
    return lines


def article_to_gcode(text: str, font: HersheyFont, tpl: dict) -> list[str]:
    lines = layout_article(text, tpl)
    rows = tpl["rows"]
    if len(lines) > rows:
        print(f"警告: 文章有 {len(lines)} 行，超过模板的 {rows} 行，超出部分被截断")
        lines = lines[:rows]

    x0 = tpl["line_x_start"]
    y0 = tpl["line_y_start"]
    pitch = tpl["row_pitch_mm"]
    ch_h = tpl["char_h_mm"]
    ch_w = tpl["char_w_mm"]
    z_up = tpl["z_up"]
    z_down = tpl["z_down"]
    z_feed = tpl["z_feed"]
    draw_feed = tpl["draw_feed"]
    travel_feed = tpl["travel_feed"]

    scale_x = ch_w / 50.0
    scale_y = ch_h / 50.0

    # 实测：第1行基线 Y=-251，第2行基线 Y=-237，所以行距 = +pitch（往下走 Y 增大）。
    # 字库 y 向下递增：y=-25 为字顶，y=+25 为字底；字底压在书写线上，字身向上(Y 更负)。
    out: list[str] = [
        "G21", "G90", "G94", f"F{draw_feed}",
        f"G1 Z{z_up:g} F{z_feed}",
    ]
    for li, row_text in enumerate(lines):
        base_y = y0 + li * pitch
        for ci, ch in enumerate(row_text):
            strokes = font.get(ch)
            if strokes is None:
                continue
            cell_x = x0 + ci * ch_w
            for stroke in strokes:
                if not stroke:
                    continue

                def to_xy(px, py):
                    mx = cell_x + (px + 25.0) * scale_x
                    my = base_y - (25.0 - py) * scale_y
                    return mx, my

                sx, sy = to_xy(*stroke[0])
                out.append(f"G0 X{sx:.3f} Y{sy:.3f} F{travel_feed}")
                out.append(f"G1 Z{z_down:g} F{z_feed}")
                for (px, py) in stroke[1:]:
                    mx, my = to_xy(px, py)
                    out.append(f"G1 X{mx:.3f} Y{my:.3f} F{draw_feed}")
                out.append(f"G1 Z{z_up:g} F{z_feed}")
    return out


def main():
    ap = argparse.ArgumentParser(description="文章 → 稿纸模板 G-code")
    ap.add_argument("text", help="文章文本（或 @文件名）")
    ap.add_argument("out", help="输出 .gcode")
    ap.add_argument("--template", default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                       "templates", "gaozhi_15.json"))
    ap.add_argument("--font", default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                   "fonts", "Heiti.hf.txt"))
    ap.add_argument("--png", help="输出预览 PNG")
    args = ap.parse_args()

    text = args.text
    if text.startswith("@"):
        with open(text[1:], "r", encoding="utf-8") as f:
            text = f.read()

    tpl = load_template(args.template)
    font = HersheyFont(args.font)
    gcode = article_to_gcode(text, font, tpl)

    with open(args.out, "w", encoding="utf-8") as f:
        f.write("\n".join(gcode) + "\n")
    print(f"已写 {args.out}，共 {len(gcode)} 行 G-code")
    if args.png:
        gcode_to_png(gcode, args.png)
        print("预览已写", args.png)


if __name__ == "__main__":
    main()
