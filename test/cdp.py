#!/usr/bin/env python3
"""headless browser probe (stdlib only): load a URL, report console messages and exceptions,
evaluate JS expressions, optionally save a screenshot.

  test/cdp.py URL [--wait S] [--eval JS]... [--shot FILE] [--size 1600x900]
"""
import base64, json, os, random, shutil, socket, struct, subprocess, sys, tempfile, time, urllib.request

BROWSER = shutil.which("brave") or "/opt/brave-bin/brave"


class WS:
    def __init__(self, url):
        host, path = url[len("ws://"):].split("/", 1)
        h, p = host.split(":")
        self.s = socket.create_connection((h, int(p)))
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f"GET /{path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                        f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += self.s.recv(4096)
        self.buf = buf.split(b"\r\n\r\n", 1)[1]
        self.n = 0

    def send(self, method, **params):
        self.n += 1
        data = json.dumps({"id": self.n, "method": method, "params": params}).encode()
        mask = os.urandom(4)
        hdr = bytes([0x81])
        L = len(data)
        hdr += bytes([0x80 | L]) if L < 126 else (bytes([0x80 | 126]) + struct.pack(">H", L) if L < 65536
                                                  else bytes([0x80 | 127]) + struct.pack(">Q", L))
        self.s.sendall(hdr + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))
        return self.n

    def _read(self, n):
        while len(self.buf) < n:
            chunk = self.s.recv(1 << 20)
            if not chunk:
                raise EOFError
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def recv(self):
        msg = b""
        while True:
            b0, b1 = self._read(2)
            L = b1 & 0x7F
            if L == 126:
                L = struct.unpack(">H", self._read(2))[0]
            elif L == 127:
                L = struct.unpack(">Q", self._read(8))[0]
            msg += self._read(L)
            if b0 & 0x80:
                return json.loads(msg)

    def call(self, method, timeout=30, **params):
        i = self.send(method, **params)
        end = time.time() + timeout
        while time.time() < end:
            m = self.recv()
            if m.get("id") == i:
                return m.get("result", m)
            report(m)
        raise TimeoutError(method)


def report(m):
    meth = m.get("method")
    if meth == "Runtime.consoleAPICalled":
        p = m["params"]
        print(f"console.{p['type']}:", " ".join(str(a.get("value", a.get("description", ""))) for a in p["args"]))
    elif meth == "Runtime.exceptionThrown":
        d = m["params"]["exceptionDetails"]
        print("EXCEPTION:", d.get("exception", {}).get("description") or d.get("text"),
              f"({d.get('url', '')}:{d.get('lineNumber')})")
    elif meth == "Log.entryAdded":
        e = m["params"]["entry"]
        print(f"log.{e['level']}:", e["text"], e.get("url", ""))


def main():
    a = sys.argv[1:]
    url, wait, evals, shot, size = a[0], 4.0, [], None, "1600x900"
    i = 1
    while i < len(a):
        if a[i] == "--wait": wait = float(a[i + 1]); i += 2
        elif a[i] == "--eval": evals.append(a[i + 1]); i += 2
        elif a[i] == "--shot": shot = a[i + 1]; i += 2
        elif a[i] == "--size": size = a[i + 1]; i += 2
        else: sys.exit(f"unknown arg {a[i]}")
    w, h = size.split("x")
    port = random.randint(20000, 40000)
    prof = tempfile.mkdtemp(prefix="cdp-")
    br = subprocess.Popen([BROWSER, "--headless=new", f"--remote-debugging-port={port}", f"--user-data-dir={prof}",
                           f"--window-size={w},{h}", "--use-gl=angle", "--use-angle=swiftshader",
                           "--enable-unsafe-swiftshader", "--no-first-run", "about:blank"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list"))
                page = [t for t in tabs if t["type"] == "page"][0]
                break
            except Exception:
                time.sleep(0.1)
        ws = WS(page["webSocketDebuggerUrl"])
        for m in ("Runtime.enable", "Log.enable", "Page.enable"):
            ws.call(m)
        ws.call("Page.navigate", url=url)
        end = time.time() + wait
        ws.s.settimeout(0.2)
        while time.time() < end:
            try:
                report(ws.recv())
            except (socket.timeout, TimeoutError):
                pass
        ws.s.settimeout(30)
        for e in evals:
            r = ws.call("Runtime.evaluate", expression=e, returnByValue=True, awaitPromise=True)
            v = r.get("result", {})
            print(f"eval {e[:60]!r}: {v.get('value', v.get('description'))}")
        if shot:
            r = ws.call("Page.captureScreenshot", format="png")
            open(shot, "wb").write(base64.b64decode(r["data"]))
            print("screenshot:", shot)
    finally:
        br.terminate()
        try:
            br.wait(5)
        except subprocess.TimeoutExpired:
            br.kill()
        shutil.rmtree(prof, ignore_errors=True)


if __name__ == "__main__":
    main()
