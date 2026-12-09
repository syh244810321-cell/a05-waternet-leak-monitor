#!/usr/bin/env python3
"""本地预览 App 的管网一张图（`app/hybrid/html/gis-map.html`）。

## 为什么需要它

`gis-map.html` 是给 uni-app 的 `web-view` 用的，直接双击打开会有两个问题：
  1. `leaflet/` 是相对路径，`file://` 下部分浏览器会拦；
  2. 它要请求后端 `/api/*`，从 `file://` 或另一个端口发出去都是跨域。

所以这里起一个**同源**的小服务：静态文件取自 `app/hybrid/html/`，
`/api/*` 反向代理到本机后端。页面只要 `?base=http://127.0.0.1:<port>` 即可，
**不经过 CORS**，与 App 内 `web-view` 的行为一致。

用法：
  python scripts/serve_app_gis.py            # 默认 8899，代理到 8081
  python scripts/serve_app_gis.py --port 9000 --backend http://localhost:8081
然后浏览器打开 http://127.0.0.1:8899/gis-map.html?base=http://127.0.0.1:8899
"""

from __future__ import annotations

import argparse
import functools
import http.server
import socketserver
import sys
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
APP_HTML_DIR = REPO_ROOT.parent / "app" / "hybrid" / "html"

BACKEND = "http://localhost:8081"


class Handler(http.server.SimpleHTTPRequestHandler):
    """静态文件 + `/api/*` 反代。"""

    def _proxy(self) -> None:
        target = BACKEND + self.path
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None

        request = urllib.request.Request(target, data=body, method=self.command)
        for key, value in self.headers.items():
            # Host 必须换掉，否则后端按错误的 Host 处理
            if key.lower() not in {"host", "origin", "referer", "connection"}:
                request.add_header(key, value)

        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                payload = response.read()
                self.send_response(response.status)
                for key, value in response.headers.items():
                    if key.lower() in {"transfer-encoding", "connection"}:
                        continue
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
        except urllib.error.HTTPError as exc:
            payload = exc.read()
            self.send_response(exc.code)
            for key, value in exc.headers.items():
                if key.lower() in {"transfer-encoding", "connection"}:
                    continue
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except Exception as exc:  # noqa: BLE001
            message = f'{{"code":500,"message":"proxy error: {exc}"}}'.encode()
            self.send_response(502)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(message)))
            self.end_headers()
            self.wfile.write(message)

    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith("/api/"):
            self._proxy()
        else:
            super().do_GET()

    def do_POST(self) -> None:  # noqa: N802
        if self.path.startswith("/api/"):
            self._proxy()
        else:
            self.send_error(405)

    def log_message(self, fmt: str, *args) -> None:
        # 只看 /api 的请求，静态资源刷屏没意义
        if "/api/" in (fmt % args):
            sys.stderr.write("[proxy] %s\n" % (fmt % args))


def main() -> int:
    global BACKEND
    parser = argparse.ArgumentParser(description="本地预览 App 管网一张图")
    parser.add_argument("--port", type=int, default=8899)
    parser.add_argument("--backend", default=BACKEND)
    args = parser.parse_args()
    BACKEND = args.backend.rstrip("/")

    if not APP_HTML_DIR.exists():
        print(f"找不到 App GIS 目录：{APP_HTML_DIR}", file=sys.stderr)
        return 1

    handler = functools.partial(Handler, directory=str(APP_HTML_DIR))
    with socketserver.ThreadingTCPServer(("127.0.0.1", args.port), handler) as server:
        server.allow_reuse_address = True
        print(f"App GIS 预览： http://127.0.0.1:{args.port}/gis-map.html"
              f"?base=http://127.0.0.1:{args.port}")
        print(f"静态目录：{APP_HTML_DIR}")
        print(f"API 代理：/api/* → {BACKEND}")
        server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
