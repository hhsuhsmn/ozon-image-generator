"""Local 1688 inbox, Ozon generation jobs and gallery browser."""

import argparse
import hashlib
import json
import os
import re
import secrets
import threading
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import agent
import image_service
import references
import workflow
from collector import read_collector

ROOT = Path(__file__).resolve().parent
SETTINGS_FILE = ROOT / ".workspace.json"
MAX_JSON = 12 * 1024 * 1024
JOB_ID = re.compile(r"[0-9]+-[a-f0-9]{16}")
ARTIFACT = re.compile(r"(?:assets/[a-z]+-\d+\.png|gallery/\d+-[a-z]+\.jpg|0[1-5]-[a-z-]+\.json|run\.json)")


class Workbench:
    def __init__(self):
        self.lock = threading.RLock()
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.sources = {}
        self.cache = {}
        self.tasks = {}
        self.paths = {"inbox": str(Path.home() / "Downloads"), "references": str(ROOT / "reference-gallery"),
                      "output": str(ROOT / "runs")}
        if SETTINGS_FILE.is_file():
            self.paths.update(agent.read(SETTINGS_FILE))

    def update_paths(self, data):
        with self.lock:
            if any(task["active"] for task in self.tasks.values()):
                raise ValueError("有任务正在运行，请在运行结束后修改目录。")
            new = dict(self.paths)
            for key in new:
                if key not in data:
                    continue
                value = data[key]
                if not isinstance(value, str) or not value.strip():
                    raise ValueError("请填写文件夹路径。")
                path = Path(value.strip()).expanduser()
                if not path.is_absolute():
                    path = ROOT / path
                path = path.resolve()
                if path.exists() and not path.is_dir():
                    raise ValueError(f"目录路径已被文件占用：{path}")
                new[key] = str(path)
            agent.save(ROOT, SETTINGS_FILE.name, new)
            self.paths = new

    def scan(self):
        with self.lock:
            root = Path(self.paths["inbox"])
            files = list(root.glob("*.json")) if root.is_dir() else []
            items = []
            fresh = {}
            sources = {}
            ignored = 0
            for path in files:
                try:
                    if path.is_symlink() or not path.is_file():
                        ignored += 1
                        continue
                    stat = path.stat()
                    if stat.st_size > MAX_JSON:
                        ignored += 1
                        continue
                    stamp = stat.st_mtime_ns, stat.st_size
                    prior = self.cache.get(path)
                    summary = prior[1] if prior and prior[0] == stamp else self.summarize(path, stat.st_mtime)
                    fresh[path] = (stamp, summary)
                    if summary:
                        sources[summary["id"]] = path
                        items.append(summary)
                    else:
                        ignored += 1
                except OSError:
                    ignored += 1
            self.cache = fresh
            self.sources = sources
            return sorted(items, key=lambda row: -row["updated"]), ignored

    @staticmethod
    def summarize(path, updated):
        try:
            raw = read_collector(path)
        except (OSError, ValueError, TypeError, AttributeError):
            return None
        return {"id": hashlib.sha256(str(path).encode()).hexdigest()[:20], "file": path.name, "updated": updated,
                "offer": raw["offerId"], "title": unescape(raw["productName"]), "url": raw["sourceUrl"],
                "photos": len(raw["images"]) + len(raw["detailImages"]),
                "skus": [{"name": unescape(str(sku.get("name") or sku.get("specDesc") or "未命名规格")),
                          "id": str(sku.get("_skuId") or sku.get("specId") or ""),
                          "photo": bool(sku.get("_skuImage"))} for sku in raw["skuList"]]}

    def directory(self, job_id):
        if not isinstance(job_id, str) or not JOB_ID.fullmatch(job_id):
            raise ValueError("任务编号无效。")
        return Path(self.paths["output"]).resolve() / job_id

    def job_rows(self):
        with self.lock:
            root = Path(self.paths["output"])
            found = {path.name for path in root.iterdir() if path.is_dir() and JOB_ID.fullmatch(path.name)} if root.is_dir() else set()
            found.update(task_id for task_id, task in self.tasks.items() if task["folder"].parent == root)
            rows = [self.job(task_id) for task_id in found]
            return sorted(rows, key=lambda row: row["updated"], reverse=True)

    def job(self, job_id):
        with self.lock:
            folder = self.directory(job_id)
            run = agent.read(folder / "run.json") if (folder / "run.json").is_file() else {}
            title = agent.read(folder / "00-collector.json").get("productName") if (folder / "00-collector.json").is_file() else None
            mem = self.tasks.get(job_id, {})
            if not folder.is_dir() and not mem:
                raise ValueError("找不到该任务。")
            images = agent.read(folder / "04-generation.json").get("cards", []) if (folder / "04-generation.json").is_file() else []
            evidence = agent.read(folder / "01-evidence.json") if (folder / "01-evidence.json").is_file() else {}
            spec = evidence.get("sku") or {}
            assets = [{"id": item["id"], "file": item["file"]} for item in evidence.get("evidence", []) if item["kind"] == "image"]
            report_path = folder / "05-review.json"
            review = agent.read(report_path) if report_path.is_file() else {}
            checks = review.get("model_checks", {})
            statuses = run.get("stages", {})
            active = mem.get("active", False)
            state = ("running" if active else "done" if statuses.get("review") == "done" else
                     "paused" if mem.get("error") or any(value in ("running", "failed", "blocked") for value in statuses.values())
                     else "prepared")
            return {"id": job_id, "title": unescape(title or mem.get("title") or job_id), "state": state,
                    "stages": statuses, "error": mem.get("error") or run.get("last_issue"),
                    "events": list(mem.get("events", [])), "images": images, "assets": assets,
                    "confirmed": run.get("confirmed_assets", []), "multiple_skus": evidence.get("multiple_skus", False),
                    "sku_name": unescape(spec.get("name") or spec.get("specDesc") or ""),
                    "folder": str(folder), "updated": folder.stat().st_mtime if folder.exists() else 0,
                    "artifacts": [p.name for p in folder.glob("*.json") if ARTIFACT.fullmatch(p.name)],
                    "qc_flags": sum(result.get("verdict") == "review" for result in checks.values()),
                    "failed_assets": len(evidence.get("asset_failures", []))}

    def start(self, data, resume=False):
        with self.lock:
            target = data.get("until", "review")
            if target not in ("prepare", "review"):
                raise ValueError("运行目标无效。")
            options = {"until": target}
            if resume:
                job_id = data.get("id")
                folder = self.directory(job_id)
                if self.tasks.get(job_id, {}).get("active"):
                    raise ValueError("这个任务已经在运行中。")
                if not (folder / "run.json").is_file():
                    raise ValueError("该任务没有可恢复的记录。")
                run = agent.read(folder / "run.json")
                local_map, evidence = folder / "asset-map.json", folder / "01-evidence.json"
                if (run["stages"].get("understand") != "done" and local_map.is_file()
                        and (not evidence.is_file() or local_map.stat().st_mtime_ns > evidence.stat().st_mtime_ns)):
                    options["local_map"] = local_map
                if "confirmed" in data:
                    confirmed = data["confirmed"]
                    if not isinstance(confirmed, list) or not all(isinstance(item, str) and re.fullmatch(r"[a-z]+-\d+", item) for item in confirmed):
                        raise ValueError("确认素材列表无效。")
                    options["confirmed"] = confirmed
                title = self.job(job_id)["title"]
            else:
                items, _ = self.scan()
                source_id = data.get("source")
                source = self.sources.get(source_id) if isinstance(source_id, str) else None
                if not source:
                    raise ValueError("找不到该采集记录，请刷新列表。")
                sku = data.get("sku")
                current = next(item for item in items if item["id"] == source_id)
                if current["skus"] and (type(sku) is not int or not 0 <= sku < len(current["skus"])):
                    raise ValueError("请确认要处理的 SKU。")
                sku = sku or 0
                if any(task["active"] and task.get("source_sku") == (source_id, sku) for task in self.tasks.values()):
                    raise ValueError("这个商品规格已有任务在运行。")
                job_id = f"{current['offer']}-{secrets.token_hex(8)}"
                folder = self.directory(job_id)
                title = current["title"]
                options.update(input_path=source, sku_index=sku, use_image_api=data.get("image_api") is True,
                               reference_dir=self.paths["references"])
            options["folder"] = folder
            task = {"active": True, "folder": folder, "title": title, "events": [], "error": None}
            if not resume:
                task["source_sku"] = source_id, sku
            self.tasks[job_id] = task
            self.pool.submit(self.work, task, options)
            return job_id

    def work(self, task, options):
        def progress(text):
            with self.lock:
                task["events"].append(text)
        try:
            workflow.run(**options, progress=progress)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            with self.lock:
                task["error"] = str(error)
        finally:
            with self.lock:
                task["active"] = False

    def status(self):
        with self.lock:
            items, ignored = self.scan()
            values = agent.env_values()
            shared = agent.reasoning_key(values)
            return {"sources": items, "ignored": ignored, "paths": dict(self.paths), "jobs": self.job_rows(),
                    "reference_count": sum(len(paths) for _, paths in references.galleries(self.paths["references"])),
                    "reasoning_ready": bool(shared and values.get("REASONING_ENDPOINT") and values.get("REASONING_MODEL")),
                    "image_ready": bool(image_service.image_key(values) and values.get("IMAGE_ENDPOINT") and values.get("IMAGE_MODEL")),
                    "stage_labels": workflow.LABELS}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        if self.command != "GET" or not self.path.startswith("/api/status"):
            super().log_message(format, *args)

    def authorized(self):
        if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
            self.send_error(403, "Local host only")
            return False
        return True

    def respond(self, value, status=200):
        data = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def send_file(self, path, content_type):
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self.authorized():
            return
        path = urlsplit(self.path).path
        app = self.server.app
        try:
            if path == "/api/status":
                self.respond({**app.status(), "token": self.server.token})
            elif path in ("/", "/style.css", "/app.js"):
                name, typ = {"/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
                             "/app.js": ("app.js", "text/javascript")}[path]
                self.send_file(ROOT / "ui" / name, typ + "; charset=utf-8")
            elif path.startswith("/files/"):
                _, _, job_id, name = path.split("/", 3)
                if not ARTIFACT.fullmatch(name):
                    raise ValueError("产物路径无效。")
                folder = app.directory(job_id)
                file = (folder / name).resolve()
                if not file.is_relative_to(folder) or not file.is_file():
                    raise ValueError("找不到产物。")
                typ = {".jpg": "image/jpeg", ".png": "image/png", ".json": "application/json; charset=utf-8"}[file.suffix]
                self.send_file(file, typ)
            else:
                self.send_error(404)
        except (OSError, ValueError, KeyError) as error:
            self.respond({"error": str(error)}, 404)

    def do_POST(self):
        if not self.authorized():
            return
        if self.headers.get("X-Workbench-Token") != self.server.token:
            self.send_error(403, "Invalid local token")
            return
        app = self.server.app
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 65536:
                raise ValueError("请求正文无效。")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("请求应为 JSON 对象。")
            if self.path == "/api/settings":
                app.update_paths(data)
                self.respond({"ok": True})
            elif self.path in ("/api/generate", "/api/resume"):
                self.respond({"id": app.start(data, resume=self.path.endswith("resume"))}, 202)
            elif self.path == "/api/open":
                folder = app.directory(data.get("id"))
                if not folder.is_dir():
                    raise ValueError("产物目录还未创建。")
                if hasattr(os, "startfile"):
                    os.startfile(folder)
                else:
                    webbrowser.open(folder.as_uri())
                self.respond({"ok": True})
            else:
                self.send_error(404)
        except (OSError, ValueError, KeyError, TypeError) as error:
            self.respond({"error": str(error)}, 400)


def check_api():
    try:
        config = workflow.reasoning_settings()
        result = agent.ask(config, 'Return only the JSON object {"ok":true}.', {"check": "connectivity"}, {})
        if result.get("ok") is not True:
            raise ValueError("接口有响应，但未返回预期的 JSON。")
    except workflow.Blocked as error:
        print(f"未发送 API 请求：{error}", flush=True)
        return 2
    except (OSError, ValueError) as error:
        print(f"API 检查失败：{error}", flush=True)
        return 1
    print(f"API 调用成功。模型：{config[1]}，协议：{config[3]}。", flush=True)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--check-api", action="store_true", help="发一次最小文本请求来检查推理 API")
    args = parser.parse_args()
    if args.check_api:
        return check_api()
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    except OSError as error:
        parser.exit(1, f"无法启动本地服务：{error}。可用 --port 更换端口。\n")
    server.app = Workbench()
    server.token = secrets.token_urlsafe(30)
    address = f"http://127.0.0.1:{server.server_port}/"
    print(f"Ozon Agent 工作台：{address}", flush=True)
    if not args.no_browser:
        threading.Timer(.25, lambda: webbrowser.open(address)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        server.app.pool.shutdown(wait=False, cancel_futures=True)


if __name__ == "__main__":
    raise SystemExit(main())
