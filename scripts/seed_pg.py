"""把合成数据集（500 单元 / 3000 工位）灌进真实 PostgreSQL，供基准与演示使用。

    python scripts/seed_pg.py            # 用 SPACE_STATUS_DATABASE_URL
    python scripts/seed_pg.py --url postgresql+psycopg://postgres@127.0.0.1:5437/db

幂等：每次先 drop_all 再 create_all，可反复执行。
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from space_status.models import (  # noqa: E402
    Base,
    SpaceLease,
    SpaceReservation,
    SpaceStation,
    SpaceUnit,
)
from space_status.synth import build_dataset  # noqa: E402

BATCH = 1000


def seed(url: str) -> tuple[int, int]:
    """建表 + 灌数，返回 (单元数, 工位数)。"""
    snapshot = build_dataset()
    org_id = snapshot.units[0].site_id
    engine = create_engine(url, future=True)
    try:
        Base.metadata.drop_all(engine)
        Base.metadata.create_all(engine)
        with Session(engine) as session:
            session.add_all(
                SpaceUnit(
                    id=u.id,
                    org_id=org_id,
                    site_id=u.site_id,
                    code=u.code,
                    kind=u.kind.value,
                    floor=u.floor,
                    product_type=u.product_type,
                    rentable=u.rentable,
                )
                for u in snapshot.units
            )
            session.flush()
            for start in range(0, len(snapshot.stations), BATCH):
                session.add_all(
                    SpaceStation(
                        id=s.id,
                        org_id=org_id,
                        site_id=s.site_id,
                        unit_id=s.unit_id,
                        code=s.code,
                        floor=s.floor,
                        product_type=s.product_type,
                        rentable=s.rentable,
                    )
                    for s in snapshot.stations[start : start + BATCH]
                )
                session.flush()
            for start in range(0, len(snapshot.leases), BATCH):
                session.add_all(
                    SpaceLease(
                        id=l.id,
                        org_id=org_id,
                        site_id=l.site_id,
                        station_id=l.station_id,
                        unit_id=l.unit_id,
                        start_date=l.start_date,
                        end_date=l.end_date,
                        status=l.status.value,
                    )
                    for l in snapshot.leases[start : start + BATCH]
                )
                session.flush()
            session.add_all(
                SpaceReservation(
                    id=r.id,
                    org_id=org_id,
                    site_id=r.site_id,
                    station_id=r.station_id,
                    unit_id=r.unit_id,
                    status=r.status.value,
                    expires_at=r.expires_at,
                )
                for r in snapshot.reservations
            )
            session.commit()
    finally:
        engine.dispose()
    return len(snapshot.units), len(snapshot.stations)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default=os.environ.get("SPACE_STATUS_DATABASE_URL"))
    args = parser.parse_args()
    if not args.url:
        print("未设置 SPACE_STATUS_DATABASE_URL，无法灌库", file=sys.stderr)
        return 2
    units, stations = seed(args.url)
    print(f"已灌入 {units} 个单元 / {stations} 个工位 → {args.url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
