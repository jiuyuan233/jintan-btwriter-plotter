"""金干 BtWriter 写字机 —— 最小可用的 GRBL 串口上位机核心。

用法:
    py writer.py ports
    py writer.py info
    py writer.py status
    py writer.py jog X 5
    py writer.py pen up|down
    py writer.py zero
    py writer.py square 20          # 先空走画 20mm 方框（落笔）
    py writer.py stream job.gcode
"""

from __future__ import annotations

import console_utf8
console_utf8.setup()

import argparse
import re
import sys
import time

import serial
from serial.tools import list_ports

DEFAULT_PORT = "COM4"
BAUD = 115200
RX_BUFFER = 128


def find_port(prefer: str | None = None) -> str:
    ports = list(list_ports.comports())
    if prefer:
        return prefer
    # 优先 CH340 / 已知写字机串口
    for p in ports:
        desc = (p.description or "").upper()
        if "CH340" in desc or "USB-SERIAL" in desc:
            return p.device
    if ports:
        return ports[0].device
    raise SystemExit("没有找到串口设备，请确认写字机已上电并插好数据线")


class Grbl:
    def __init__(self, port: str | None = None, baud: int = BAUD, timeout: float = 1.0):
        self.port = find_port(port)
        # dsrdtr=False / rtscts=False 防止 CH340 的 DTR/RTS 触发 ESP32 自动下载复位
        self.ser = serial.Serial(self.port, baud, timeout=timeout, write_timeout=2.0,
                                 dsrdtr=False, rtscts=False, xonxoff=False)
        self.rx = ""
        self._buf = ""
        time.sleep(0.25)          # 若刚刚复位，等它打印完启动信息
        self.ser.reset_input_buffer()

    # ---------- 低层收发 ----------
    def _read_until_ok(self, timeout: float = 3.0) -> str:
        deadline = time.monotonic() + timeout
        out = []
        while time.monotonic() < deadline:
            raw = self.ser.read_all()
            if raw:
                text = raw.decode("utf-8", "replace")
                self._buf += text
                if re.search(r"(ok|error:\d+|ALARM:\d+)\s*\n", self._buf):
                    break
            else:
                time.sleep(0.005)
        text = self._buf
        self._buf = ""
        return text

    def command(self, line: str, timeout: float = 3.0) -> str:
        self.ser.write((line.strip() + "\n").encode())
        self.ser.flush()
        return self._read_until_ok(timeout)

    def realtime(self, byte: bytes) -> str:
        self.ser.write(byte)
        self.ser.flush()
        # 状态报告以 \n 结尾；读到一行就返回
        deadline = time.monotonic() + 1.0
        buf = ""
        while time.monotonic() < deadline:
            buf += self.ser.read_all().decode("utf-8", "replace")
            if "\n" in buf or ">" in buf:
                break
            time.sleep(0.01)
        self._buf = ""
        return buf

    # ---------- 常用命令 ----------
    def info(self) -> str:
        return self.command("$I")

    def settings(self) -> str:
        return self.command("$$")

    def state(self) -> str:
        self.ser.write(b"?")
        self.ser.flush()
        deadline = time.monotonic() + 1.0
        buf = ""
        while time.monotonic() < deadline:
            buf += self.ser.read_all().decode("utf-8", "replace")
            if ">" in buf:
                break
            time.sleep(0.01)
        self._buf = ""
        return buf

    def parse_state(self) -> dict:
        s = self.state()
        m = re.search(r"<([^|>]+)\|?([^>]*)>", s)
        d = {"state": m.group(1) if m else "?", "raw": s.strip()}
        if m:
            for part in m.group(2).split("|"):
                if ":" in part:
                    k, v = part.split(":", 1)
                    d[k] = v
        return d

    def unlock(self) -> str:
        return self.command("$X")

    def zero(self) -> str:
        return self.command("G92 X0 Y0 Z0")

    def wait_idle(self, timeout: float = 30.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            st = self.parse_state()
            if st["state"] in ("Idle", "Alarm"):
                return st
            time.sleep(0.15)
        raise TimeoutError("等待 Idle 超时")

    def jog(self, axis: str, mm: float, feed: int = 1000) -> str:
        return self.command(f"$J=G21G91 {axis}{mm:g} F{feed}")
        # 注：$J 会立即返回 ok，运动在后台异步执行

    def pen(self, down: bool, z_up: float = 0.0, z_down: float = 15.0, feed: int = 1000) -> str:
        return self.command(f"G1 Z{z_down if down else z_up:g} F{feed}")

    def stream(self, lines: list[str], on_line=None) -> None:
        """逐行发送并等 ok（最稳；写字机一条指令只几毫秒）。"""
        for raw in lines:
            line = raw.split(";")[0].strip()
            if not line:
                continue
            resp = self.command(line)
            if "error" in resp or "ALARM" in resp:
                raise RuntimeError(f"GRBL 报错: {resp.strip()}  (行: {line})")
            if on_line:
                on_line(line)

    def close(self):
        try:
            self.ser.close()
        except Exception:
            pass


def cmd_ports(_args):
    for p in list_ports.comports():
        print(f"{p.device:8} {p.description}  [{p.hwid}]")


def cmd_info(args):
    g = Grbl(args.port)
    print(g.info())
    print(g.parse_state()["raw"])
    g.close()


def cmd_status(args):
    g = Grbl(args.port)
    print(g.parse_state()["raw"])
    g.close()


def cmd_jog(args):
    g = Grbl(args.port)
    print(g.jog(args.axis.upper(), args.mm, args.feed))
    time.sleep(0.2)
    print(g.parse_state()["raw"])
    g.close()


def cmd_pen(args):
    g = Grbl(args.port)
    print(g.command("G21 G90"))
    print(g.pen(args.action == "down", args.z_up, args.z_down, args.feed))
    g.close()


def cmd_zero(args):
    g = Grbl(args.port)
    print(g.zero())
    print(g.parse_state()["raw"])
    g.close()


def cmd_square(args):
    g = Grbl(args.port)
    size = args.size
    lines = [
        "G21", "G90", "G94", "F2000",
        "G1 Z0 F1000",                 # 抬笔
        "G92 X0 Y0 Z0",
        f"G1 X0 Y0 F2000",
        f"G1 Z{args.z_down} F1000",    # 落笔
        f"G1 X{size} Y0 F{args.feed}",
        f"G1 X{size} Y-{size} F{args.feed}",
        f"G1 X0 Y-{size} F{args.feed}",
        f"G1 X0 Y0 F{args.feed}",
        "G1 Z0 F1000",                 # 抬笔
    ]
    g.stream(lines)
    print(g.wait_idle()["raw"])
    g.close()


def cmd_stream(args):
    g = Grbl(args.port)
    with open(args.file, "r", encoding="utf-8") as f:
        lines = f.read().splitlines()
    g.stream(lines)
    print(g.wait_idle()["raw"])
    g.close()


def main():
    ap = argparse.ArgumentParser(description="金干 BtWriter GRBL 上位机")
    ap.add_argument("--port", default=None, help="串口，默认自动找 CH340")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("ports").set_defaults(func=cmd_ports)
    sub.add_parser("info").set_defaults(func=cmd_info)
    sub.add_parser("status").set_defaults(func=cmd_status)

    p = sub.add_parser("jog")
    p.add_argument("axis", choices=["X", "x", "Y", "y", "Z", "z"])
    p.add_argument("mm", type=float)
    p.add_argument("--feed", type=int, default=1000)
    p.set_defaults(func=cmd_jog)

    p = sub.add_parser("pen")
    p.add_argument("action", choices=["up", "down"])
    p.add_argument("--z-up", type=float, default=0.0)
    p.add_argument("--z-down", type=float, default=15.0)
    p.add_argument("--feed", type=int, default=1000)
    p.set_defaults(func=cmd_pen)

    sub.add_parser("zero").set_defaults(func=cmd_zero)

    p = sub.add_parser("square")
    p.add_argument("size", type=float, nargs="?", default=20.0)
    p.add_argument("--z-down", type=float, default=15.0)
    p.add_argument("--feed", type=int, default=2000)
    p.set_defaults(func=cmd_square)

    p = sub.add_parser("stream")
    p.add_argument("file")
    p.set_defaults(func=cmd_stream)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
