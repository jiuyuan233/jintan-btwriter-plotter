"""记录「手动对笔点」的机器坐标。

用法:
    py record_line.py "第1行 起点"
    py record_line.py "第1行 起点" --note "红字稿下方第一条线左端"
"""
from __future__ import annotations

import console_utf8
console_utf8.setup()

import argparse
import json
import os
import re
import sys
import time

import serial

PORT = "COM4"
BAUD = 115200
STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lines.json")


def read_status(port: serial.Serial):
    port.reset_input_buffer()
    port.write(b"?")
    buf = ""
    deadline = time.time() + 1.0
    while time.time() < deadline:
        buf += port.read_all().decode("utf-8", "replace")
        if ">" in buf:
            break
        time.sleep(0.02)
    m = re.search(r"<([^|>]+)\|?([^>]*)>", buf)
    state = m.group(1) if m else "?"
    fields = {}
    if m:
        for part in m.group(2).split("|"):
            if ":" in part:
                k, v = part.split(":", 1)
                fields[k] = v
    mpos = [float(v) for v in fields.get("MPos", "0,0,0").split(",")]
    wco = [float(v) for v in fields.get("WCO", "0,0,0").split(",")]
    return state, mpos, wco, buf.strip()


def read_g92(port: serial.Serial):
    port.write(b"$#\n")
    buf = ""
    deadline = time.time() + 1.5
    while time.time() < deadline:
        buf += port.read_all().decode("utf-8", "replace")
        if re.search(r"\bok\b", buf):
            break
        time.sleep(0.02)
    m = re.search(r"\[G92:([-0-9.]+),([-0-9.]+),([-0-9.]+)\]", buf)
    if m:
        return [float(m.group(i)) for i in (1, 2, 3)]
    return None


def load() -> list:
    if os.path.exists(STATE):
        with open(STATE, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


def save(data):
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name", nargs="?", help="这一笔的名字，例如 '第1行 起点'")
    ap.add_argument("--note", default="")
    ap.add_argument("--list", action="store_true", help="只显示已记录内容")
    ap.add_argument("--delete", type=int, help="删除第 N 条（从 1 开始）")
    args = ap.parse_args()

    data = load()
    if args.delete:
        if 1 <= args.delete <= len(data):
            removed = data.pop(args.delete - 1)
            save(data)
            print("已删除:", removed["name"])
        else:
            print("序号超出范围")
        return
    if args.list:
        if not data:
            print("(还没有记录)")
            return
        for i, d in enumerate(data, 1):
            print(f"{i}. {d['name']}  MPos={d['mpos']}  WCO={d['wco']}  note={d.get('note','')}")
        return
    if not args.name:
        print("需要给这一笔起个名字，例如: py record_line.py '第1行 起点'")
        sys.exit(2)

    try:
        port = serial.Serial(PORT, BAUD, timeout=0.4, dsrdtr=False, rtscts=False, xonxoff=False)
    except Exception as e:
        print(f"打不开串口 {PORT}: {e}")
        sys.exit(1)
    time.sleep(0.2)

    state, mpos, wco, raw = read_status(port)
    g92 = read_g92(port)
    port.close()

    if state != "Idle":
        print(f"警告：机器当前状态是 {state}，不是 Idle。请先确认机器已停稳。")

    entry = {
        "name": args.name,
        "mpos": mpos,
        "wco": wco,
        "g92": g92,
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "note": args.note,
    }
    data.append(entry)
    save(data)

    print(f"已记录 [{len(data)}] {args.name}")
    print(f"  MPos = X {mpos[0]:.3f}  Y {mpos[1]:.3f}  Z {mpos[2]:.3f}")
    print(f"  WCO  = X {wco[0]:.3f}  Y {wco[1]:.3f}  Z {wco[2]:.3f}")
    if g92:
        print(f"  G92  = X {g92[0]:.3f}  Y {g92[1]:.3f}  Z {g92[2]:.3f}")
    print(f"  原始: {raw}")


if __name__ == "__main__":
    main()
