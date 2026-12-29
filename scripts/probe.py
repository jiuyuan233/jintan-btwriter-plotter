import serial, time, sys

PORT = sys.argv[1] if len(sys.argv) > 1 else "COM4"
s = serial.Serial(PORT, 115200, timeout=0.5, write_timeout=1,
                  dsrdtr=False, rtscts=False, xonxoff=False)
time.sleep(0.3)
s.reset_input_buffer()

def cmd(c, wait=1.2):
    s.write((c + "\n").encode())
    t = time.time(); buf = b""
    while time.time() - t < wait:
        buf += s.read_all(); time.sleep(0.02)
    return buf.decode("utf-8", "replace").strip()

s.write(b"?"); time.sleep(0.4)
print("? ->", s.read_all().decode("utf-8", "replace").strip())
print("$# ->", cmd("$#"))
print("$G ->", cmd("$G"))
print("$I ->", cmd("$I"))
print("$$ ->", [l for l in cmd("$$").splitlines() if l.startswith(("$1=", "$22=", "$100=", "$101=", "$102=", "$130=", "$131="))])
s.close()
