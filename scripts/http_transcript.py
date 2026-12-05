"""录一份真实 HTTP 转录：起 uvicorn → 打 4 个请求 → 落库证据 → 关服务。

    python scripts/http_transcript.py

不依赖数据库（用合成数据集的内存仓储），端口默认 8021，可 --port 覆盖。
只在脚本退出时关闭自己拉起的进程，绝不遗留后台服务。
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from space_status.synth import BASELINE_DATE, build_dataset  # noqa: E402

EVIDENCE = ROOT / "evidence"


def _free(port: int) -> bool:
    with socket.socket() as sock:
        return sock.connect_ex(("127.0.0.1", port)) != 0


def _wait(port: int, timeout: float = 25.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not _free(port):
            return True
        time.sleep(0.25)
    return False


def _call(method: str, url: str) -> tuple[int, str]:
    request = Request(url, method=method)
    try:
        with urlopen(request, timeout=20) as response:
            return response.status, response.read().decode("utf-8")
    except HTTPError as exc:
        return exc.code, exc.read().decode("utf-8")
    except URLError as exc:  # pragma: no cover - 网络异常直接记录
        return 0, str(exc)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8021)
    args = parser.parse_args()

    if not _free(args.port):
        print(f"端口 {args.port} 已被占用，换一个再试", file=sys.stderr)
        return 2

    site_id = build_dataset().units[0].site_id
    log_path = EVIDENCE / "uvicorn.log"
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    log = log_path.open("w", encoding="utf-8", newline="\n")

    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "scripts.demo_server:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(args.port),
            "--log-level",
            "warning",
        ],
        cwd=ROOT,
        stdout=log,
        stderr=subprocess.STDOUT,
        # 转录固定在合成数据集上跑：不能继承外部 PG 连接串（pytest 跑完表已 drop）
        env={k: v for k, v in os.environ.items() if k != "SPACE_STATUS_DATABASE_URL"},
    )

    lines: list[str] = []
    try:
        if not _wait(args.port):
            print("uvicorn 未能在 25s 内就绪", file=sys.stderr)
            return 1
        base = f"http://127.0.0.1:{args.port}"
        cases = [
            ("GET", f"{base}/api/v1/healthz"),
            ("GET", f"{base}/api/v1/sites/{site_id}/space-status?at_date={BASELINE_DATE.isoformat()}"),
            ("GET", f"{base}/api/v1/sites/{site_id}/space-status?at_date={BASELINE_DATE.isoformat()}&include_stations=true"),
            ("GET", f"{base}/api/v1/sites/{site_id}/space-status?at_date=2026-13-45"),
            ("GET", f"{base}/api/v1/sites/00000000-0000-0000-0000-000000000000/space-status"),
        ]
        for method, url in cases:
            status, body = _call(method, url)
            shown = body
            try:
                payload = json.loads(body)
                if isinstance(payload, dict) and isinstance(payload.get("stations"), list):
                    payload["stations"] = payload["stations"][:2] + ["…（省略剩余明细）"]
                shown = json.dumps(payload, ensure_ascii=False, indent=2)
            except (json.JSONDecodeError, TypeError):
                pass
            lines.append(f"{method} {url.replace(base, '')}")
            lines.append(f"→ HTTP {status}")
            lines.append(shown if len(shown) < 4000 else shown[:4000] + "\n…（截断）")
            lines.append("")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:  # pragma: no cover
            proc.kill()
            proc.wait(timeout=10)
        log.close()

    header = [
        "# 真实 HTTP 转录：uvicorn + 合成数据集（500 单元 / 3000 工位）",
        f"# 生成时间 {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
        f"# 站点 {site_id}",
        "",
    ]
    (EVIDENCE / "http-transcript.txt").write_text(
        "\n".join(header + lines) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"已写入 {EVIDENCE / 'http-transcript.txt'}（uvicorn 已关闭）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
