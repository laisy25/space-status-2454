"""本地演示服务：把房态接口跑起来。

    python -m uvicorn scripts.demo_server:app --port 8021

数据源：
    * 设置了 SPACE_STATUS_DATABASE_URL → 从真实 PostgreSQL 取数（需先跑 scripts/seed_pg.py）
    * 否则 → 用 500 单元 / 3000 工位的合成数据集，无需数据库
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from space_status.api import create_app  # noqa: E402
from space_status.repository import InMemoryRepository, SessionFactoryRepository  # noqa: E402
from space_status.synth import build_dataset  # noqa: E402

_URL = os.environ.get("SPACE_STATUS_DATABASE_URL")

if _URL:
    from sqlalchemy import create_engine

    _engine = create_engine(_URL, future=True, pool_pre_ping=True)
    repository = SessionFactoryRepository(_engine)
    SOURCE = f"postgresql:{_URL.rsplit('/', 1)[-1]}"
else:
    _snapshot = build_dataset()
    repository = InMemoryRepository(_snapshot)
    SITE_ID = _snapshot.units[0].site_id
    SOURCE = "in-memory:500units/3000stations"

app = create_app(repository)

if __name__ == "__main__":  # pragma: no cover - 手工启动用
    import uvicorn

    print(f"数据源：{SOURCE}")
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8021")))
