"""一次性生成全部证据文件（UTF-8 无 BOM，LF 换行）。

    python scripts/collect_evidence.py [--pg]

产出：
    evidence/tests.txt        pytest 全文与末行汇总
    evidence/junit.xml        每个用例的结果
    evidence/perf.txt         3000 工位性能报告（含 PostgreSQL 端到端）
    evidence/pg-version.txt   真实库版本与表/索引清单
    evidence/schema.sql       由模型导出的 PostgreSQL DDL
    evidence/environment.txt  Python / 依赖版本
"""

from __future__ import annotations

import argparse
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence"
sys.path.insert(0, str(ROOT))


def write(name: str, text: str) -> Path:
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    path = EVIDENCE / name
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text if text.endswith("\n") else text + "\n")
    return path


def run(cmd: list[str]) -> tuple[int, str]:
    completed = subprocess.run(
        cmd,
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return completed.returncode, (completed.stdout or "") + (completed.stderr or "")


def collect_tests() -> str:
    code, output = run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "no:randomly",
            "--junitxml=evidence/junit.xml",
        ]
    )
    summary = [line for line in output.splitlines() if " passed" in line or " failed" in line]
    header = [
        "# pytest 全文（python -m pytest，未加 -q）",
        f"# 生成时间 {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
        f"# 退出码 {code}",
        "",
    ]
    write("tests.txt", "\n".join(header + output.splitlines()) + "\n")
    return summary[-1] if summary else "（未捕获到汇总行）"


def collect_perf(with_pg: bool) -> str:
    cmd = [sys.executable, "scripts/bench.py", "--rounds", "30"]
    if with_pg:
        cmd.append("--pg")
    _, output = run(cmd)
    write("perf.txt", output)
    return output.strip().splitlines()[-1] if output.strip() else ""


def _ddl() -> str:
    from sqlalchemy.dialects import postgresql
    from sqlalchemy.schema import CreateIndex, CreateTable

    from space_status.models import Base

    dialect = postgresql.dialect()
    chunks: list[str] = []
    for table in Base.metadata.sorted_tables:
        chunks.append(str(CreateTable(table).compile(dialect=dialect)).strip() + ";")
        for index in sorted(table.indexes, key=lambda i: i.name or ""):
            chunks.append(str(CreateIndex(index).compile(dialect=dialect)).strip() + ";")
    return "\n\n".join(chunks) + "\n"


def collect_schema() -> str:
    write("schema.sql", _ddl())
    return "schema.sql 已生成"


def collect_pg(url: str | None) -> str:
    from sqlalchemy import create_engine, text

    if not url:
        write("pg-version.txt", "未设置 SPACE_STATUS_DATABASE_URL，未执行真实库验证。\n")
        return "跳过真实库"
    engine = create_engine(url, future=True)
    lines = []
    try:
        with engine.connect() as conn:
            version = conn.execute(text("select version()")).scalar_one()
            lines.append(version)
            lines.append("")
            lines.append("servers:")
            nominal = conn.execute(
                text("select setting from pg_settings where name = 'server_version'")
            ).scalar_one()
            lines.append(f"  server_version = {nominal}")
            lines.append("")
            lines.append("tables:")
            rows = conn.execute(
                text(
                    "select tablename from pg_tables "
                    "where schemaname = 'public' order by tablename"
                )
            ).scalars()
            for name in rows:
                lines.append(f"  - {name}")
            lines.append("")
            lines.append("indexes:")
            rows = conn.execute(
                text(
                    "select indexname, tablename from pg_indexes "
                    "where schemaname = 'public' order by tablename, indexname"
                )
            ).all()
            for indexname, tablename in rows:
                lines.append(f"  - {tablename}.{indexname}")
            lines.append("")
            lines.append("row counts (示意数据集不在此库，见 tests):")
            for name in ("space_unit", "space_station", "space_lease", "space_reservation"):
                count = conn.execute(text(f"select count(*) from {name}")).scalar_one()
                lines.append(f"  {name} = {count}")
    finally:
        engine.dispose()
    write("pg-version.txt", "\n".join(lines) + "\n")
    return "pg-version.txt 已生成"


def collect_environment() -> str:
    import fastapi
    import pydantic
    import sqlalchemy
    from sqlalchemy import create_engine  # noqa: F401

    lines = [
        f"生成时间 {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
        f"os        {platform.platform()}",
        f"python    {platform.python_version()}",
        f"fastapi   {fastapi.__version__}",
        f"pydantic  {pydantic.VERSION}",
        f"sqlalchemy {sqlalchemy.__version__}",
    ]
    try:
        import pytest

        lines.append(f"pytest    {pytest.__version__}")
    except ImportError:
        pass
    write("environment.txt", "\n".join(lines) + "\n")
    return "environment.txt 已生成"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pg", action="store_true", help="同时生成真实库证据")
    args = parser.parse_args()
    url = os.environ.get("SPACE_STATUS_DATABASE_URL")

    print("1/5 pytest        :", collect_tests())
    if args.pg and url:
        # 必须放在 pytest 之后：用例夹具会 drop_all/create_all，跑完库里是空的
        from scripts.seed_pg import seed

        units, stations = seed(url)
        print(f"   真实库灌数      : {units} 单元 / {stations} 工位")
    print("2/5 perf          :", collect_perf(args.pg))
    print("3/5 schema        :", collect_schema())
    print("4/5 postgresql    :", collect_pg(url if args.pg else None))
    print("5/5 environment   :", collect_environment())
    print(f"\n证据目录：{EVIDENCE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
