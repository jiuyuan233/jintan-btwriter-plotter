"""金干 BtWriter 写字机 —— 图形化调试控制台（tkinter，易二次开发）

原点约定：工作台「右下角」为原点 (0,0)。
  X 负 = 向左，X 正 = 向右
  Y 负 = 向上（远离你），Y 正 = 向下（靠近你）
  Z 正 = 落笔（往下压），Z 负 = 抬笔

「归角原点」会驱动电机撞向 右下角 + 笔最高点 来找原点（可能撞墙，需确认）。
电子围栏默认比台面小 20mm，越界点动会被拒绝。
"""

from __future__ import annotations

import json
import os
import re
import threading
import time

try:
    import console_utf8 as _console
    _console.setup()
except Exception:
    pass

import tkinter as tk
from tkinter import messagebox, ttk

import serial
from serial.tools import list_ports

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(BASE_DIR)   # 仓库根目录（fonts/ templates/ 在这里）
POINTS_FILE = os.path.join(BASE_DIR, "points.json")

BAUD = 115200

# ---------------------------------------------------------------------------
# 机器参数（可改）
# ---------------------------------------------------------------------------
TABLE_W = 300.0        # 台面宽（mm）
TABLE_H = 300.0        # 台面高（mm）
HOME_INSET = 20.0      # 归角后回退多远再设原点（mm）——要大过围栏余量，才能让四个方向都走得动
FENCE_MARGIN = 5.0     # 电子围栏距硬限位保留的安全距离（mm）
Z_MAX = 12.0           # 落笔 Z 上限（mm，防压穿）
JOG_FEED = 3000        # 点动速度 mm/min

# 物理事实：归角后 MPos 0,0,0 = 距右/下硬限位还有 HOME_INSET(20)mm 的位置。
# 围栏要求任何时候离硬限位至少 FENCE_MARGIN(5)mm：
#   正 X/Y 最多走 HOME_INSET - FENCE_MARGIN = +15mm（还能往右/下挪一点）
#   负 X/Y 最多走 -(TABLE - HOME_INSET - FENCE_MARGIN) = -275mm
HARD_LIMIT_X = TABLE_W - HOME_INSET   # 280（原点往左的可走距离）
HARD_LIMIT_Y = TABLE_H - HOME_INSET
POS_WIGGLE = HOME_INSET - FENCE_MARGIN   # +15：原点之外还能往右/下走 15mm
FENCE_X = (-(HARD_LIMIT_X - FENCE_MARGIN), POS_WIGGLE)
FENCE_Y = (-(HARD_LIMIT_Y - FENCE_MARGIN), POS_WIGGLE)


class GrblLink:
    """串口链路：所有读写都加锁，避免和状态轮询打架。"""

    def __init__(self):
        self.ser: serial.Serial | None = None
        self.lock = threading.Lock()
        self.busy = False          # 归角等长操作时暂停轮询

    # -- 连接 --------------------------------------------------------------
    @staticmethod
    def list_ports():
        out = []
        for p in list_ports.comports():
            out.append(p.device)
        return out

    def connect(self, port: str):
        self.close()
        self.ser = serial.Serial(port, BAUD, timeout=0.2, write_timeout=1.0,
                                 dsrdtr=False, rtscts=False, xonxoff=False)
        time.sleep(0.25)
        self.ser.reset_input_buffer()

    def close(self):
        try:
            if self.ser and self.ser.is_open:
                self.ser.close()
        except Exception:
            pass
        self.ser = None

    @property
    def opened(self) -> bool:
        return self.ser is not None and self.ser.is_open

    # -- 底层 --------------------------------------------------------------
    def _write(self, data: bytes):
        with self.lock:
            self.ser.write(data)
            self.ser.flush()

    def cmd(self, line: str, timeout: float = 3.0) -> str:
        """发一条行命令，读到 ok / error / ALARM 为止，返回全文。"""
        with self.lock:
            if not self.ser:
                return ""
            self.ser.reset_input_buffer()
            self.ser.write((line.strip() + "\n").encode())
            buf = ""
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                buf += self.ser.read_all().decode("utf-8", "replace")
                if re.search(r"(ok|error:\d+|ALARM:\d+)\s*$", buf):
                    break
                time.sleep(0.01)
            return buf.strip()

    def realtime(self, byte: bytes):
        with self.lock:
            if self.ser:
                self.ser.write(byte)
                self.ser.flush()

    def status(self, timeout: float = 0.8) -> dict:
        """发 ? 读一次状态。返回 {state, mpos, wco, raw}。"""
        with self.lock:
            if not self.ser:
                return {}
            self.ser.reset_input_buffer()
            self.ser.write(b"?")
            buf = ""
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                buf += self.ser.read_all().decode("utf-8", "replace")
                if ">" in buf:
                    break
                time.sleep(0.01)
        m = re.search(r"<([^|>]+)\|?([^>]*)>", buf)
        if not m:
            return {"state": "?", "raw": buf.strip()}
        d = {"state": m.group(1), "raw": buf.strip()}
        for part in m.group(2).split("|"):
            if ":" in part:
                k, v = part.split(":", 1)
                d[k] = v
        return d


# ---------------------------------------------------------------------------
# GUI
# ---------------------------------------------------------------------------
class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("BtWriter 写字机控制台（右下角原点）")
        self.root.geometry("1160x720")
        self.link = GrblLink()
        self.status = {}
        self.points = self._load_points()
        self._closing = False
        self._build()
        self._refresh_ports()
        self._poll()

    # -- 持久化 ------------------------------------------------------------
    def _load_points(self):
        if os.path.exists(POINTS_FILE):
            try:
                with open(POINTS_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return []

    def _save_points(self):
        with open(POINTS_FILE, "w", encoding="utf-8") as f:
            json.dump(self.points, f, ensure_ascii=False, indent=2)

    # -- 界面 --------------------------------------------------------------
    def _build(self):
        top = ttk.Frame(self.root, padding=6)
        top.pack(fill="x")

        ttk.Label(top, text="串口").pack(side="left")
        self.port_box = ttk.Combobox(top, width=12, values=[])
        self.port_box.pack(side="left", padx=4)
        ttk.Button(top, text="刷新", command=self._refresh_ports).pack(side="left")
        self.btn_conn = ttk.Button(top, text="连接", command=self._toggle_conn)
        self.btn_conn.pack(side="left", padx=4)
        self.lbl_conn = ttk.Label(top, text="未连接")
        self.lbl_conn.pack(side="left", padx=8)
        ttk.Button(top, text="✎ 写文章…", command=self._on_write_article).pack(side="left", padx=(20, 4))

        self.lbl_state = ttk.Label(top, text="状态: -", font=("Consolas", 11, "bold"))
        self.lbl_state.pack(side="right")

        # 位置
        pos = ttk.LabelFrame(self.root, text="当前位置 / 围栏", padding=6)
        pos.pack(fill="x", padx=6)
        self.lbl_pos = ttk.Label(pos, text="X: -   Y: -   Z: -",
                                 font=("Consolas", 18, "bold"))
        self.lbl_pos.pack(side="left")
        self.lbl_fence = ttk.Label(
            pos,
            text=f"围栏  X [{FENCE_X[0]:.0f}, {FENCE_X[1]:.0f}]   "
                 f"Y [{FENCE_Y[0]:.0f}, {FENCE_Y[1]:.0f}]   Z [0, {Z_MAX:.0f}]",
            foreground="#666")
        self.lbl_fence.pack(side="right")

        # 归零/原点
        hom = ttk.LabelFrame(self.root, text="原点", padding=6)
        hom.pack(fill="x", padx=6, pady=4)
        self.btn_home = ttk.Button(hom, text="归角原点（右下角，会撞墙）",
                                   command=self._on_home)
        self.btn_home.pack(side="left")
        ttk.Button(hom, text="回原点", command=self._on_goto_origin).pack(side="left", padx=4)
        ttk.Button(hom, text="把当前点设为原点(G92)",
                   command=self._on_set_origin).pack(side="left", padx=4)
        ttk.Button(hom, text="解锁 $X", command=lambda: self._cmd("$X")).pack(side="left", padx=4)

        body = ttk.Frame(self.root, padding=6)
        body.pack(fill="both", expand=True)

        # 左：按键板
        pad = ttk.LabelFrame(body, text="点动（方向键或按钮）", padding=10)
        pad.pack(side="left", fill="y")

        r0 = ttk.Frame(pad); r0.pack(fill="x")
        ttk.Label(r0, text="步长 mm").pack(side="left")
        self.entry_step = ttk.Entry(r0, width=8)
        self.entry_step.insert(0, "10")
        self.entry_step.pack(side="left", padx=4)

        ttk.Label(r0, text="速度 F").pack(side="left", padx=(10, 0))
        self.entry_feed = ttk.Entry(r0, width=8)
        self.entry_feed.insert(0, str(JOG_FEED))
        self.entry_feed.pack(side="left")

        # 方向键 3x3
        grid = ttk.Frame(pad)
        grid.pack(pady=10)
        self.btn_up = ttk.Button(grid, text="↑ 上", width=10, command=lambda: self._jog(0, -1))
        self.btn_up.grid(row=0, column=1, padx=2, pady=2)
        self.btn_left = ttk.Button(grid, text="← 左", width=10, command=lambda: self._jog(-1, 0))
        self.btn_left.grid(row=1, column=0, padx=2, pady=2)
        self.btn_right = ttk.Button(grid, text="右 →", width=10, command=lambda: self._jog(+1, 0))
        self.btn_right.grid(row=1, column=2, padx=2, pady=2)
        self.btn_down = ttk.Button(grid, text="↓ 下", width=10, command=lambda: self._jog(0, +1))
        self.btn_down.grid(row=2, column=1, padx=2, pady=2)

        # 键盘绑定
        self.root.bind("<Up>", lambda e: self._jog(0, -1))
        self.root.bind("<Down>", lambda e: self._jog(0, +1))
        self.root.bind("<Left>", lambda e: self._jog(-1, 0))
        self.root.bind("<Right>", lambda e: self._jog(+1, 0))

        zrow = ttk.Frame(pad)
        zrow.pack(pady=4)
        ttk.Button(zrow, text="抬笔 Z-", width=10, command=lambda: self._jog(0, 0, -1)).pack(side="left", padx=2)
        ttk.Button(zrow, text="落笔 Z+", width=10, command=lambda: self._jog(0, 0, +1)).pack(side="left", padx=2)

        ttk.Button(pad, text="急停 !", command=self._on_feedhold).pack(pady=4)

        # 右：记录点
        rec = ttk.LabelFrame(body, text="位置记录", padding=6)
        rec.pack(side="left", fill="both", expand=True, padx=6)

        rr = ttk.Frame(rec); rr.pack(fill="x")
        ttk.Label(rr, text="名字").pack(side="left")
        self.entry_name = ttk.Entry(rr, width=18)
        self.entry_name.pack(side="left", padx=4)
        ttk.Button(rr, text="记当前点", command=self._on_record).pack(side="left")

        cols = ("idx", "name", "x", "y", "z")
        self.tree = ttk.Treeview(rec, columns=cols, show="headings", height=12)
        for c, t, w in zip(cols, ("#", "名字", "X", "Y", "Z"), (30, 150, 70, 70, 60)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor="center")
        self.tree.pack(fill="both", expand=True, pady=4)

        rb = ttk.Frame(rec); rb.pack(fill="x")
        ttk.Button(rb, text="回这个点", command=self._on_goto_point).pack(side="left")
        ttk.Button(rb, text="删除", command=self._on_delete_point).pack(side="left", padx=4)
        ttk.Button(rb, text="重新加载", command=self._reload_points).pack(side="left")

        # 日志
        logf = ttk.LabelFrame(self.root, text="日志", padding=4)
        logf.pack(fill="both", expand=False, padx=6, pady=(0, 6))
        self.log = tk.Text(logf, height=8, font=("Consolas", 9))
        self.log.pack(fill="both", expand=True)

        self._reload_points()

    # -- 小工具 ------------------------------------------------------------
    def _say(self, s: str):
        self.log.insert("end", time.strftime("%H:%M:%S ") + s + "\n")
        self.log.see("end")

    def _step(self) -> float:
        try:
            v = float(self.entry_step.get())
            return v if v > 0 else 1.0
        except ValueError:
            return 10.0

    def _feed(self) -> int:
        try:
            v = int(float(self.entry_feed.get()))
            return max(100, min(v, 5000))
        except ValueError:
            return JOG_FEED

    def _cur(self):
        m = self.status.get("MPos")
        if not m:
            return None
        try:
            return [float(x) for x in m.split(",")]
        except Exception:
            return None

    # -- 串口 --------------------------------------------------------------
    def _refresh_ports(self):
        ports = GrblLink.list_ports()
        self.port_box["values"] = ports
        if ports and not self.port_box.get():
            pref = next((p for p in ports if p), ports[0])
            self.port_box.set(pref)

    def _toggle_conn(self):
        if self.link.opened:
            self.link.close()
            self.btn_conn.config(text="连接")
            self.lbl_conn.config(text="未连接")
            self._say("已断开")
            return
        port = self.port_box.get().strip()
        if not port:
            messagebox.showwarning("提示", "先选串口")
            return
        try:
            self.link.connect(port)
        except Exception as e:
            messagebox.showerror("连接失败", str(e))
            return
        self.btn_conn.config(text="断开")
        self.lbl_conn.config(text="已连接 " + port)
        self._say("已连接 " + port)

    def _cmd(self, line: str):
        if not self.link.opened:
            self._say("未连接")
            return
        resp = self.link.cmd(line)
        self._say(f"> {line}  ->  {resp.replace(chr(10), ' ')[:120]}")

    # -- 轮询 --------------------------------------------------------------
    def _poll(self):
        if self._closing:
            return
        if self.link.opened and not self.link.busy:
            try:
                st = self.link.status()
                if st:
                    self.status = st
                    self._update_ui()
            except Exception as e:
                self._say("状态读取出错: " + str(e))
        self.root.after(220, self._poll)

    def _update_ui(self):
        st = self.status
        self.lbl_state.config(text="状态: " + st.get("state", "?"))
        mp = self._cur()
        if mp is None:
            self.lbl_pos.config(text="X: -   Y: -   Z: -")
        else:
            self.lbl_pos.config(
                text=f"X: {mp[0]:8.2f}   Y: {mp[1]:8.2f}   Z: {mp[2]:6.2f}")

    # -- 运动 --------------------------------------------------------------
    def _fence_ok(self, x: float, y: float, z: float) -> bool:
        return (FENCE_X[0] - 0.01 <= x <= FENCE_X[1] + 0.01 and
                FENCE_Y[0] - 0.01 <= y <= FENCE_Y[1] + 0.01 and
                0.0 - 0.01 <= z <= Z_MAX + 0.01)

    def _jog(self, sx: int, sy: int, sz: int = 0):
        if not self.link.opened:
            self._say("未连接")
            return
        cur = self._cur()
        if cur is None:
            self._say("还没有读出位置，稍等")
            return
        st = self.status.get("state")
        if st not in ("Idle", None):
            self._say(f"机器状态 {st}，先等它停")
            return
        step = self._step()
        dx, dy, dz = sx * step, sy * step, sz * step
        nx, ny, nz = cur[0] + dx, cur[1] + dy, cur[2] + dz
        if not self._fence_ok(nx, ny, nz):
            self._say(f"拒绝: 目标 ({nx:.1f},{ny:.1f},{nz:.1f}) 超电子围栏 "
                      f"X[{FENCE_X[0]:.0f},{FENCE_X[1]:.0f}] "
                      f"Y[{FENCE_Y[0]:.0f},{FENCE_Y[1]:.0f}] Z[0,{Z_MAX:.0f}]")
            return
        feed = self._feed()
        parts = []
        if dx: parts.append(f"X{dx:g}")
        if dy: parts.append(f"Y{dy:g}")
        if dz: parts.append(f"Z{dz:g}")
        if not parts:
            return
        main = " ".join(p for p in parts if not p.startswith("Z"))
        # 单独做 Z 或 XY，避免 $J 一行太长
        cmds = []
        if main:
            cmds.append(f"$J=G21G91 {main} F{feed}")
        if dz:
            cmds.append(f"$J=G21G91 Z{dz:g} F{max(feed, 1500)}")
        for c in cmds:
            resp = self.link.cmd(c, timeout=1.0)
            if "error" in resp or "ALARM" in resp:
                self._say(f"{c} -> {resp}")
                return
        # 乐观更新显示，让手感即时
        mp = [nx, ny, nz]
        self.status["MPos"] = ",".join(f"{v:.3f}" for v in mp)
        self._update_ui()

    def _on_feedhold(self):
        self.link.realtime(b"!")
        self._say("已发 急停 !")

    # -- 原点 / 归角 --------------------------------------------------------
    def _on_goto_origin(self):
        if not self.link.opened:
            return
        self._say(self.link.cmd("G90"))
        self._say(self.link.cmd("G0 X0 Y0 F3000"))

    def _on_set_origin(self):
        if not self.link.opened:
            return
        self._say(self.link.cmd("G92 X0 Y0"))

    def _on_home(self):
        if not self.link.opened:
            self._say("未连接")
            return
        if not messagebox.askokcancel(
                "归角原点",
                "将驱动电机撞向 右下角 / 最下 / 笔最高点（约 20–30 秒，会有堵转声）。\n\n继续？"):
            return
        threading.Thread(target=self._do_home, daemon=True).start()

    def _do_home(self):
        self.link.busy = True
        try:
            self._say("=== 归角开始：关闭软限位 ===")
            self.link.cmd("$20=0")
            self.link.cmd("G91")
            self._say("X → 右端（硬限位）…")
            self.link.cmd("G0 X+320 F3000", timeout=12)
            # 用阻塞等它走完：发 ? 等 Idle
            self._wait_idle(15)
            self._say("Y → 下端（硬限位）…")
            self.link.cmd("G0 Y+320 F3000", timeout=12)
            self._wait_idle(15)
            self._say("Z → 最高点…")
            self.link.cmd("G0 Z-25 F1500", timeout=8)
            self._wait_idle(10)
            self._say("回退 20mm…")
            self.link.cmd("G0 X-20 Y-20 F2000", timeout=6)
            self._wait_idle(6)
            self.link.cmd("G90")
            self._say("复位 ESP32（DTR/RTS 脉冲）…")
            self._reset_board()
            time.sleep(2.5)
            self.link.cmd("$X", timeout=2)
            self.link.cmd("$20=0")
            self._say("原点已建立：MPos 0,0,0 = 台面右下角内缩 20mm，Z0 = 笔最高")
            self._say("=== 归角完成 ===")
        except Exception as e:
            self._say("归角出错: " + str(e))
        finally:
            self.link.busy = False

    def _wait_idle(self, timeout_s: float):
        """等机器回到 Idle。注意此时 link.busy=True，不能走普通 status 轮询。"""
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            try:
                st = self.link.status(timeout=0.4)
                if st.get("state") in ("Idle", "Alarm"):
                    self.status = st
                    return st.get("state")
            except Exception:
                pass
            time.sleep(0.25)
        return "TIMEOUT"

    def _reset_board(self):
        # 实测只有这个组合能复位 ESP32：DTR=False 时把 RTS 拉高再拉低
        try:
            self.link.ser.dtr = False
            self.link.ser.rts = True
            time.sleep(0.3)
            self.link.ser.rts = False
            self.link.ser.dtr = False
        except Exception as e:
            self._say("复位失败: " + str(e))

    # -- 记录点 ------------------------------------------------------------
    def _reload_points(self):
        for i in self.tree.get_children():
            self.tree.delete(i)
        for i, p in enumerate(self.points, 1):
            self.tree.insert("", "end", iid=str(i),
                             values=(i, p["name"], f"{p['x']:.2f}",
                                     f"{p['y']:.2f}", f"{p['z']:.2f}"))

    def _on_record(self):
        cur = self._cur()
        if cur is None:
            self._say("位置还没读出来")
            return
        name = self.entry_name.get().strip() or f"点 {len(self.points)+1}"
        self.points.append({"name": name, "x": cur[0], "y": cur[1], "z": cur[2],
                            "time": time.strftime("%Y-%m-%d %H:%M:%S")})
        self._save_points()
        self._reload_points()
        self._say(f"已记录「{name}」 = ({cur[0]:.2f}, {cur[1]:.2f}, {cur[2]:.2f})")

    def _on_goto_point(self):
        sel = self.tree.selection()
        if not sel:
            return
        p = self.points[int(sel[0]) - 1]
        self.link.cmd("G90")
        self.link.cmd(f"G0 X{p['x']:.3f} Y{p['y']:.3f} F{self._feed()}")
        self._say(f"移到「{p['name']}」")

    def _on_delete_point(self):
        sel = self.tree.selection()
        if not sel:
            return
        i = int(sel[0]) - 1
        gone = self.points.pop(i)
        self._save_points()
        self._reload_points()
        self._say("已删除 " + gone["name"])

    # -- 写文章（模板） ----------------------------------------------------
    def _load_template(self):
        import json
        path = os.path.join(ROOT_DIR, "templates", "gaozhi_15.json")
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    def _on_write_article(self):
        if not self.link.opened:
            self._say("未连接")
            return
        tpl = self._load_template()

        win = tk.Toplevel(self.root)
        win.title("写文章（稿纸 15 行模板）")
        win.geometry("760x560")
        win.transient(self.root)

        info = (f"模板：{tpl['name']}  |  每行 {tpl['chars_per_line']} 字  "
                f"字高 {tpl['char_h_mm']}mm  行距 {tpl['row_pitch_mm']}mm  "
                f"共 {tpl['rows']} 行")
        ttk.Label(win, text=info, foreground="#555").pack(anchor="w", padx=8, pady=4)

        body = ttk.Frame(win)
        body.pack(fill="both", expand=True, padx=8)

        txtf = ttk.Frame(body)
        txtf.pack(side="left", fill="both", expand=True)
        ttk.Label(txtf, text="粘贴或输入文章（可换段）:").pack(anchor="w")
        text = tk.Text(txtf, width=42, height=24, font=("Microsoft YaHei", 11))
        text.pack(fill="both", expand=True, pady=4)

        prevf = ttk.LabelFrame(body, text="预览", padding=4)
        prevf.pack(side="right", fill="both", expand=True, padx=(8, 0))
        prev = tk.Text(prevf, width=30, height=24, font=("Microsoft YaHei", 10))
        prev.pack(fill="both", expand=True)

        result = {"gcode": None}

        def do_preview():
            s = text.get("1.0", "end").strip()
            if not s:
                prev.delete("1.0", "end")
                prev.insert("end", "（空）")
                return
            from text2gcode import HersheyFont
            from article2gcode import article_to_gcode
            font = HersheyFont(os.path.join(ROOT_DIR, "fonts", "Heiti.hf.txt"))
            g = article_to_gcode(s, font, tpl)
            result["gcode"] = g
            # 统计
            n_move = sum(1 for l in g if l.startswith("G0"))
            ys = [float(l.split("Y")[1].split()[0]) for l in g
                  if "Y" in l and l.startswith(("G0", "G1"))]
            xs = [float(l.split("X")[1].split()[0]) for l in g
                  if "X" in l and l.startswith(("G0", "G1"))]
            nlines = 0
            for para in s.split("\n"):
                para = para.strip()
                if para:
                    nlines += (len(para) + tpl["chars_per_line"] - 1) // tpl["chars_per_line"]
            out = [
                f"将写 {nlines} 行（模板上限 {tpl['rows']} 行）",
                f"线条数 {len(g)}，抬笔次数 {n_move}",
                f"X 范围 {min(xs):.1f} .. {max(xs):.1f}",
                f"Y 范围 {min(ys):.1f} .. {max(ys):.1f}",
                "",
            ]
            # 显示每行文本
            for para in s.split("\n"):
                para = para.strip()
                if not para:
                    continue
                for i in range(0, len(para), tpl["chars_per_line"]):
                    out.append(para[i:i + tpl["chars_per_line"]])
            prev.delete("1.0", "end")
            prev.insert("end", "\n".join(out))

        def do_send():
            if result["gcode"] is None:
                do_preview()
            if not result["gcode"]:
                messagebox.showwarning("提示", "没有内容")
                return
            if not messagebox.askokcancel("确认书写",
                    "即将开始书写，请确认：\n\n• 笔已夹好，笔尖能触纸\n"
                    "• 纸铺好且四角压紧\n• 落笔高度 Z 已合适\n\n开始吗？"):
                return
            win.destroy()
            threading.Thread(target=self._do_write, args=(result["gcode"],),
                             daemon=True).start()

        bar = ttk.Frame(win)
        bar.pack(fill="x", padx=8, pady=6)
        ttk.Button(bar, text="预览 / 统计", command=do_preview).pack(side="left")
        ttk.Button(bar, text="开始书写 ▶", command=do_send).pack(side="left", padx=8)
        ttk.Button(bar, text="关闭", command=win.destroy).pack(side="right")

    def _do_write(self, gcode):
        self.link.busy = True
        try:
            self._say("=== 开始书写 ===")
            self.link.cmd("$20=0")
            ok = 0
            total = 0
            for line in gcode:
                if getattr(self, "_closing", False):
                    break
                if not line or line.startswith(";"):
                    continue
                total += 1
                resp = self.link.cmd(line, timeout=3.0)
                if "error" in resp or "ALARM" in resp:
                    self._say(f"出错停笔: {line} -> {resp}")
                    break
                ok += 1
                if ok % 40 == 0:
                    self._say(f"已发 {ok}/{len(gcode)} 行")
            self._say(f"=== 书写结束：{ok}/{len(gcode)} 行 ===")
        except Exception as e:
            self._say("书写出错: " + str(e))
        finally:
            self.link.busy = False


def main():
    root = tk.Tk()
    app = App(root)

    def on_close():
        app._closing = True
        app.link.close()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    root.mainloop()


if __name__ == "__main__":
    main()
