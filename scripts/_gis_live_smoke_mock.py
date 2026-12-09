# -*- coding: utf-8 -*-
"""把 app/hybrid/html/gis-map.html 当头端、并伪造 /api/gis/overview 的测试服务器。

用途：验证「App 地图改成实时刷新」这件事，且**不碰真实后端、不登录任何账号**。
- 静态文件从磁盘读（页面原文件不改）；
- gis-map.html 输出前在 </body> 前注入一段断言脚本，把结果 console.log 出来
  （CDP 截图工具会把浏览器 console 原样打印）；
- /api/gis/overview 每次请求返回**不同的**读数，这样"有没有重新取数"一眼可辨。
"""
import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from datetime import datetime
from urllib.parse import urlparse

ROOT = Path(r"E:\waibao4\app\hybrid\html")
HTML = ROOT / "gis-map.html"
PORT = 8899
COUNTER = {"n": 0}

# 从页面里抠出内置快照，当作 overview 的数据源（键名不同，下面做一次映射）
raw = HTML.read_text(encoding="utf-8")
m = re.search(r"const GIS = (\{.*?\});\n", raw, re.S)
if not m:
    sys.exit("找不到页面内置的 GIS 快照")
SNAP = json.loads(m.group(1))

# 固定的测试漏点：误差半径 25 m —— 专用来验证"圈画多大"
# （早先被乘了 16 倍，25 m 的误差圈会被画成 400 m 的大红圈）
LEAK_FIXTURE = [
    {"leakId": "LK-TEST-01", "zoneId": 2, "zoneName": "海曙DMA", "pipeSegment": "P-8",
     "confidence": 0.83, "errorRadiusM": 25,
     "lng": 121.545018, "lat": 29.875683},
]

# 注入页面的断言脚本放在同目录的 _gis_probe.js（把断言和服务器分开，便于各自迭代）
PROBE = Path(__file__).with_name("_gis_probe.js")
TEST_SCRIPT = "<script>" + (
    PROBE.read_text(encoding="utf-8") if PROBE.is_file() else "console.log('TEST probe 文件缺失');"
) + "</script>"



def overview(n: int) -> dict:
    """第 n 次请求：所有设备读数都跟 n 走，方便判断页面有没有重新取数。"""
    flow = round(111.1 * n, 1)
    press = round(0.3 + 0.1 * n, 3)
    now = datetime.now().replace(microsecond=0).isoformat()
    segs = []
    for s in SNAP.get("segments", []):
        d = dict(s)
        d["avgFlow"] = flow
        d["avgPress"] = press
        segs.append(d)
    devs = []
    for d0 in SNAP.get("devices", []):
        d = dict(d0)
        if d.get("avgFlow") is not None:
            d["avgFlow"] = flow
        if d.get("avgPress") is not None:
            d["avgPress"] = press
        d["collectTime"] = now
        devs.append(d)
    return {
        "pipeSegments": segs,
        "deviceReadings": devs,
        "leakPoints": LEAK_FIXTURE,
        "balanceRecords": SNAP.get("balance", []),
        "generatedAt": now,
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        sys.stderr.write("MOCK " + (fmt % args) + "\n")

    def _send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path.startswith("/api/gis/overview"):
            COUNTER["n"] += 1
            n = COUNTER["n"]
            sys.stderr.write("MOCK ### overview 第 %d 次请求 -> flow=%.1f press=%.3f\n" % (n, 111.1 * n, 0.3 + 0.1 * n))
            payload = {"code": 0, "message": "ok", "data": overview(n)}
            self._send(200, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json")
            return
        if path.startswith("/api/"):
            self._send(404, b'{"code":404,"message":"not found","data":null}', "application/json")
            return
        rel = path.lstrip("/") or "gis-map.html"
        f = ROOT / rel
        if not f.is_file():
            self._send(404, b"not found", "text/plain")
            return
        if rel.endswith(".html"):
            body = raw.replace("</body>", TEST_SCRIPT + "</body>").encode("utf-8")
            self._send(200, body, "text/html; charset=utf-8")
            return
        ctype = "application/javascript" if rel.endswith(".js") else \
                "text/css" if rel.endswith(".css") else "application/octet-stream"
        self._send(200, f.read_bytes(), ctype)


if __name__ == "__main__":
    print("mock server on http://127.0.0.1:%d/  (页面: /gis-map.html?base=http://127.0.0.1:%d&token=fake)" % (PORT, PORT))
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
