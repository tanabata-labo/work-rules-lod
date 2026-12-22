"""子プロセス（worker.py）に問い合わせを渡し、時間が来たら止める。"""

import json
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path

from .guard import uses_service

TIMEOUT = float(os.environ.get("QUERY_TIMEOUT_SECONDS", "8"))
MAX_QUERY = 10_000


class QueryError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


class Engine:
    def __init__(self):
        self._lock = threading.Lock()
        self._proc = None

    def _start(self) -> None:
        env = dict(os.environ)
        root = str(Path(__file__).resolve().parents[1])
        env["PYTHONPATH"] = os.pathsep.join([root, *[p for p in sys.path if p]])
        # 子プロセスに AWS の認証情報を渡さない
        env = {k: v for k, v in env.items() if not k.startswith("AWS_") and k != "ORIGIN_SECRET"}
        self._proc = subprocess.Popen(
            [sys.executable, "-m", "work_rules_lod.worker"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env=env,
        )
        self._lines: queue.Queue = queue.Queue()
        threading.Thread(target=self._read, args=(self._proc, self._lines), daemon=True).start()
        if not self._next(20):
            self._stop()
            raise QueryError(500, "データを読み込めませんでした。")

    @staticmethod
    def _read(proc, lines) -> None:
        for line in proc.stdout:
            lines.put(line)
        lines.put(None)

    def _next(self, seconds: float):
        try:
            line = self._lines.get(timeout=seconds)
        except queue.Empty:
            return None
        return json.loads(line) if line else None

    def _stop(self) -> None:
        if self._proc:
            self._proc.kill()
            self._proc.wait()
            self._proc.stdin.close()
            self._proc = None

    def close(self) -> None:
        with self._lock:
            self._stop()

    def run(self, query: str, accept: list[str] | None = None) -> tuple[str, str]:
        """(メディアタイプ, 本文) を返す。だめなら QueryError。"""
        if len(query) > MAX_QUERY:
            raise QueryError(413, f"問い合わせは {MAX_QUERY} 文字までです。")
        if uses_service(query):
            raise QueryError(400, "SERVICE（ほかのエンドポイントへの問い合わせ）は使えません。")
        with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                self._start()
            req = json.dumps({"query": query, "accept": accept or []})
            try:
                self._proc.stdin.write(req.encode() + b"\n")
                self._proc.stdin.flush()
            except OSError:
                self._stop()
                raise QueryError(500, "もう一度お試しください。") from None
            res = self._next(TIMEOUT)
            if res is None:  # 時間切れか、子プロセスが落ちた。どちらも作り直す
                self._stop()
                raise QueryError(503, f"{TIMEOUT:g}秒以内に終わらなかったので止めました。条件を絞ってください。")
        if res["status"] != 200:
            raise QueryError(res["status"], res["error"])
        return res["media"], res["body"]

    def rows(self, query: str) -> list[dict[str, str]]:
        _, body = self.run(query)
        return [{k: v["value"] for k, v in b.items()} for b in json.loads(body)["results"]["bindings"]]


engine = Engine()
