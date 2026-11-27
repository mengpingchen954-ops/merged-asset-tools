import argparse
import json
import re
import secrets
import shutil
import tempfile
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from depth import ROOT, ConversionError, process


PORT = 18757
PAGES_ORIGIN = "https://mengpingchen954-ops.github.io"
LIMIT = 1024 ** 3
JOBS = {}
LOCK = threading.Lock()
ACTIVE = threading.BoundedSemaphore(1)
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}


def run_job(key, source, output, crop, invert, audio, seconds):
    def progress(stage, n, total):
        with LOCK:
            JOBS[key].update(stage=stage, frames=n, total=total, updated=time.monotonic())

    try:
        process(source, output, crop, invert, audio, seconds, progress)
    except Exception as exc:
        print(f"Conversion failed: {exc!r}", flush=True)
        with LOCK:
            error = str(exc) if isinstance(exc, ConversionError) else "无法转换这个文件。请确认它是可播放的视频，或换一个 MP4 重试。"
            JOBS[key].update(stage="error", error=error, updated=time.monotonic())
    finally:
        source.unlink(missing_ok=True)
        ACTIVE.release()


class Handler(BaseHTTPRequestHandler):
    def same_site(self):
        host = self.headers.get("Host")
        port = self.server.server_port
        return host in {f"127.0.0.1:{port}", f"localhost:{port}"} and self.headers.get("Origin", f"http://{host}") == f"http://{host}" and self.headers.get("Sec-Fetch-Site") != "cross-site"

    def json(self, value, code=200):
        data = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def file(self, path, mime, download=None, framed=False):
        with path.open("rb") as stream:
            size = path.stat().st_size
            start, end = 0, size - 1
            header = self.headers.get("Range")
            if header:
                match = re.fullmatch(r"bytes=(\d*)-(\d*)", header)
                if not match or not any(match.groups()) or match.groups() == ("", "0"):
                    return self.bad_range(size)
                left, right = match.groups()
                if left:
                    start = int(left)
                    end = min(int(right), end) if right else end
                else:
                    start = max(0, size - int(right))
                if start > end:
                    return self.bad_range(size)
            self.send_response(206 if header else 200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if mime.startswith("text/html"):
                ancestors = f"'self' {PAGES_ORIGIN}" if framed else "'self'"
                self.send_header("Content-Security-Policy", "frame-ancestors " + ancestors)
            if header:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            if download:
                self.send_header("Content-Disposition", "attachment; filename=depth.mp4; filename*=UTF-8''" + quote(download))
            self.end_headers()
            if self.command == "HEAD":
                return
            try:
                stream.seek(start)
                remaining = end - start + 1
                while remaining and (data := stream.read(min(remaining, 512 * 1024))):
                    self.wfile.write(data)
                    remaining -= len(data)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

    def bad_range(self, size):
        self.send_response(416)
        self.send_header("Content-Range", f"bytes */{size}")
        self.end_headers()

    def do_GET(self):
        route = urlsplit(self.path)
        host = self.headers.get("Host")
        valid_host = host in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
        if route.path == "/" and valid_host and self.headers.get("Sec-Fetch-Mode") == "navigate" and self.headers.get("Sec-Fetch-Dest") == "document":
            return self.file(ROOT / "index.html", STATIC["/"][1])
        if route.path == "/toolbox":
            referer = urlsplit(self.headers.get("Referer", ""))
            trusted_parent = f"{referer.scheme}://{referer.netloc}" == PAGES_ORIGIN
            if host == f"127.0.0.1:{self.server.server_port}" and trusted_parent and self.headers.get("Sec-Fetch-Dest") == "iframe":
                return self.file(ROOT / "index.html", STATIC["/"][1], framed=True)
            return self.send_error(403)
        if not self.same_site():
            return self.send_error(403)
        if route.path in STATIC:
            name, mime = STATIC[route.path]
            return self.file(ROOT / name, mime)
        if route.path == "/example.mp4":
            example = ROOT.parent / "下载_深度视频_新版.mp4"
            if example.is_file():
                return self.file(example, "video/mp4", example.name if route.query == "download" else None)
        match = re.fullmatch(r"/api/jobs/([0-9a-f]{32})(/video)?", route.path)
        if match:
            key, media = match.groups()
            with LOCK:
                job = JOBS.get(key)
                status = job.copy() if job else None
            if status is None:
                return self.json({"error": "找不到这次转换，请重新选择视频。"}, 404)
            if media and status["stage"] == "done":
                output = self.server.workspace / key / "output.mp4"
                try:
                    return self.file(output, "video/mp4", status["filename"] if route.query == "download" else None)
                except FileNotFoundError:
                    return self.send_error(404)
            if not media:
                status.pop("updated")
                return self.json(status)
        return self.send_error(404)

    do_HEAD = do_GET

    def do_POST(self):
        if not self.same_site():
            return self.send_error(403)
        route = urlsplit(self.path)
        if route.path != "/api/jobs":
            return self.send_error(404)
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            size = 0
        query = parse_qs(route.query)
        name = query.get("name", ["视频"])[0]
        suffix = Path(name).suffix.lower()
        if not 0 < size <= LIMIT:
            return self.json({"error": "请选择一个不超过 1 GB 的视频。"}, 400)
        if suffix not in {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}:
            return self.json({"error": "请选择 MP4、MOV、M4V、WebM、MKV 或 AVI。"}, 400)
        if not ACTIVE.acquire(blocking=False):
            return self.json({"error": "已有视频正在处理，完成后再试。"}, 409)
        key = secrets.token_hex(16)
        folder = self.server.workspace / key
        source = folder / ("source" + suffix)
        started = False
        self.connection.settimeout(120)
        try:
            with LOCK:
                expire = [k for k, val in JOBS.items() if val["stage"] in {"done", "error"} and time.monotonic() - val["updated"] > 7200]
                for k in expire:
                    shutil.rmtree(self.server.workspace / k, ignore_errors=True)
                    del JOBS[k]
            folder.mkdir()
            with source.open("wb") as f:
                while size:
                    data = self.rfile.read(min(size, 1024 * 1024))
                    if not data:
                        raise ConnectionError("Incomplete upload")
                    f.write(data)
                    size -= len(data)
            output_name = re.sub(r"[\\/:*?<>|\"\x00-\x1f]", "_", Path(name).stem)[:100].strip() or "视频"
            with LOCK:
                JOBS[key] = {"stage": "loading", "frames": 0, "total": 0, "updated": time.monotonic(),
                             "filename": output_name + "_深度视频.mp4"}
            opts = (query.get("crop") != ["0"], query.get("invert") == ["1"],
                    query.get("audio") != ["0"], 5 if query.get("preview") == ["1"] else None)
            threading.Thread(target=run_job, args=(key, source, folder / "output.mp4", *opts), daemon=True).start()
            started = True
            self.json({"id": key}, 202)
        except (OSError, TimeoutError):
            if not started:
                try:
                    self.json({"error": "读取视频中断，请重试。"}, 400)
                except OSError:
                    pass
        finally:
            if not started:
                ACTIVE.release()
                shutil.rmtree(folder, ignore_errors=True)

    def log_message(self, fmt, *args):
        if args and not str(args[0]).startswith("GET /api/jobs/"):
            super().log_message(fmt, *args)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="depth-video-") as tmp:
        with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
            server.workspace = Path(tmp)
            url = f"http://127.0.0.1:{args.port}/"
            print(f"深度视频工作台：{url}", flush=True)
            if args.open:
                threading.Timer(0.2, webbrowser.open, args=(url,)).start()
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
