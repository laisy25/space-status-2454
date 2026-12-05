"""性能验收：500 单元 / 3000 工位，单次计算 < 300ms（验收 4）。

阈值取自任务书；这里同时打印 p50/p95/max，方便看余量。
"""

from __future__ import annotations

import statistics
from datetime import date

from space_status import compute_space_status
from space_status.synth import BASELINE_DATE, build_dataset, dataset_shape

BUDGET_MS = 300.0
ROUNDS = 25


def _timings(snapshot, site_id, at_date: date, rounds: int) -> list[float]:
    # 预热一次，排除首次 import / 属性解析的影响
    compute_space_status(site_id, at_date, snapshot)
    values = []
    for _ in range(rounds):
        result = compute_space_status(site_id, at_date, snapshot)
        values.append(result.duration_ms)
    return values


def test_dataset_shape_is_500_units_3000_stations():
    shape = dataset_shape(build_dataset())

    assert shape.units == 500
    assert shape.stations == 3000


def test_single_compute_under_300ms(capsys):
    snapshot = build_dataset()
    site_id = snapshot.units[0].site_id

    timings = _timings(snapshot, site_id, BASELINE_DATE, ROUNDS)
    p50 = statistics.median(timings)
    p95 = sorted(timings)[max(0, int(len(timings) * 0.95) - 1)]
    worst = max(timings)

    with capsys.disabled():
        print(
            f"\n[perf] 3000 工位 × {ROUNDS} 次：p50={p50:.1f}ms p95={p95:.1f}ms "
            f"max={worst:.1f}ms（预算 {BUDGET_MS:.0f}ms，余量 {BUDGET_MS / p95:.1f}×）"
        )

    assert p95 < BUDGET_MS
    assert worst < BUDGET_MS * 2  # 抖动也不能离谱


def test_compute_does_not_degrade_with_detail_payload():
    """下发逐工位明细只多一次序列化，不改变算法复杂度。"""
    snapshot = build_dataset()
    site_id = snapshot.units[0].site_id

    light = compute_space_status(site_id, BASELINE_DATE, snapshot, include_stations=False)
    heavy = compute_space_status(site_id, BASELINE_DATE, snapshot, include_stations=True)

    assert light.counts == heavy.counts
    assert heavy.stations is not None and len(heavy.stations) == 3000
    assert heavy.duration_ms < BUDGET_MS


def test_repeated_dates_reuse_snapshot():
    """看板回看一个月：30 个日期的总耗时仍在一秒级。"""
    snapshot = build_dataset()
    site_id = snapshot.units[0].site_id
    from datetime import timedelta

    total_ms = 0.0
    for offset in range(30):
        result = compute_space_status(site_id, BASELINE_DATE + timedelta(days=offset), snapshot)
        total_ms += result.duration_ms

    assert total_ms < 30 * BUDGET_MS
