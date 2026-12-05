"""性能基准：3000 工位数据集的单次房态计算耗时。

用法：
    python scripts/bench.py                 # 纯内存（不依赖数据库）
    python scripts/bench.py --pg            # 追加「真实库取数 + 计算」端到端

输出 p50/p95/max 与预算余量，供验收 4 引用。
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from space_status import compute_space_status  # noqa: E402
from space_status.synth import BASELINE_DATE, build_dataset, dataset_shape  # noqa: E402

BUDGET_MS = 300.0


def _summary(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)
    return {
        "rounds": len(ordered),
        "p50_ms": round(statistics.median(ordered), 2),
        "p95_ms": round(ordered[max(0, int(len(ordered) * 0.95) - 1)], 2),
        "max_ms": round(ordered[-1], 2),
        "min_ms": round(ordered[0], 2),
        "budget_ms": BUDGET_MS,
        "headroom_x": round(BUDGET_MS / statistics.median(ordered), 2),
    }


def bench_memory(rounds: int = 30) -> dict:
    snapshot = build_dataset()
    site_id = snapshot.units[0].site_id
    shape = dataset_shape(snapshot)

    compute_space_status(site_id, BASELINE_DATE, snapshot)  # 预热
    timings = [
        compute_space_status(site_id, BASELINE_DATE, snapshot).duration_ms for _ in range(rounds)
    ]
    result = compute_space_status(site_id, BASELINE_DATE, snapshot)
    return {
        "mode": "in_memory",
        "shape": {"units": shape.units, "stations": shape.stations},
        "counts": result.counts.model_dump(),
        "occupancy": result.occupancy.model_dump(),
        "contracted": result.contracted.model_dump(),
        **_summary(timings),
    }


def bench_pg(url: str, rounds: int = 10) -> dict:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from space_status.repository import SqlAlchemyRepository

    engine = create_engine(url, future=True)
    snapshot = build_dataset()
    site_id = snapshot.units[0].site_id
    try:
        timings = []
        for _ in range(rounds):
            with Session(engine) as session:
                loaded = SqlAlchemyRepository(session).load_snapshot(site_id)
                timings.append(compute_space_status(site_id, BASELINE_DATE, loaded).duration_ms)
        with engine.connect() as conn:
            version = conn.exec_driver_sql("show server_version").scalar_one()
    finally:
        engine.dispose()

    return {"mode": "postgresql", "server_version": version, **_summary(timings)}


def report(blocks: list[dict]) -> str:
    lines = [
        "房态计算性能报告",
        "=" * 62,
        "口径 A = 纯计算（验收 4 的判据：单次 compute_space_status，不含取数）",
        "口径 B = 端到端（4 条 SELECT + 计算，仅供参考，不是验收 4 的口径）",
        "",
    ]
    for block in blocks:
        lines.append("")
        if block["mode"] == "in_memory":
            lines.append(f"[口径 A] 纯内存计算，数据集 {block['shape']['units']} 单元 / {block['shape']['stations']} 工位")
            lines.append(
                f"         计数 {json.dumps(block['counts'], ensure_ascii=False)}"
            )
            lines.append(
                f"         出租率 {block['occupancy']['rate_pct']}% "
                f"({block['occupancy']['numerator']}/{block['occupancy']['denominator']})，"
                f"合约率 {block['contracted']['rate_pct']}% "
                f"({block['contracted']['numerator']}/{block['contracted']['denominator']})"
            )
        else:
            lines.append(
                f"[口径 B] PostgreSQL {block.get('server_version')} 取数 + 计算（同一快照，含 4 条 SELECT）"
            )
        lines.append(
            f"         {block['rounds']} 次：p50={block['p50_ms']}ms  p95={block['p95_ms']}ms  "
            f"max={block['max_ms']}ms  min={block['min_ms']}ms"
        )
        verdict = "通过" if block["p95_ms"] < block["budget_ms"] else "未通过"
        note = "（验收 4 判据）" if block["mode"] == "in_memory" else "（参考值）"
        lines.append(
            f"         预算 {block['budget_ms']:.0f}ms → {verdict}{note}"
            f"，余量 {block['headroom_x']}×"
        )

    lines.append("")
    lines.append("摘要")
    for block in blocks:
        tag = "A（验收 4 采用，纯计算）" if block["mode"] == "in_memory" else "B（参考，端到端）"
        lines.append(
            f"  口径 {tag}：p50={block['p50_ms']}ms  p95={block['p95_ms']}ms  "
            f"max={block['max_ms']}ms  预算 {block['budget_ms']:.0f}ms"
        )
    lines.append("  验收 4 的判定口径是 A（单次 compute_space_status，不含取数）；B 仅作对接真实库后的参考。")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pg", action="store_true", help="追加真实 PostgreSQL 端到端")
    parser.add_argument("--rounds", type=int, default=30)
    args = parser.parse_args()

    blocks = [bench_memory(args.rounds)]
    if args.pg:
        url = os.environ.get("SPACE_STATUS_DATABASE_URL")
        if not url:
            print("未设置 SPACE_STATUS_DATABASE_URL，跳过 PostgreSQL 端到端", file=sys.stderr)
        else:
            blocks.append(bench_pg(url))
    print(report(blocks))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
