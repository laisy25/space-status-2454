"""HTTP 层：房态接口（看板与小程序共用同一份聚合）。

路由挂在 /api/v1 下，与平台其他工单的网关前缀一致；鉴权、org 过滤由
上游 API 网关与 site 归属校验负责，本单只消费已鉴权的 site_id。
"""

from __future__ import annotations

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse

from .compute import compute_space_status
from .errors import SpaceStatusError
from .repository import SpaceStatusRepository
from .schemas import SpaceStatusResult

router = APIRouter(prefix="/api/v1", tags=["space-status"])

_repository: SpaceStatusRepository | None = None


def set_repository(repository: SpaceStatusRepository | None) -> None:
    """应用启动时注入真实仓储；测试里注入内存快照。"""
    global _repository
    _repository = repository


def get_repository() -> SpaceStatusRepository:
    if _repository is None:
        raise HTTPException(status_code=503, detail="房态仓储未初始化")
    return _repository


@router.get("/healthz", include_in_schema=False)
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@router.get(
    "/sites/{site_id}/space-status",
    response_model=SpaceStatusResult,
    summary="站点房态：已租/空置/预留/30 天内到期与出租率口径",
)
def read_space_status(
    site_id: UUID,
    repo: Annotated[SpaceStatusRepository, Depends(get_repository)],
    at_date: Annotated[
        date | None,
        Query(description="判定基准日，缺省为服务器当天；只接受 YYYY-MM-DD"),
    ] = None,
    include_stations: Annotated[
        bool, Query(description="是否下发逐工位明细（看板不需要，默认关闭）")
    ] = False,
) -> SpaceStatusResult | JSONResponse:
    snapshot = repo.load_snapshot(site_id)
    if not snapshot.stations:
        raise HTTPException(status_code=404, detail=f"站点 {site_id} 无工位数据")
    try:
        return compute_space_status(
            site_id,
            at_date or date.today(),
            snapshot,
            include_stations=include_stations,
        )
    except (SpaceStatusError, ValueError) as exc:  # 脏数据：起止倒挂、未知单元等
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def create_app(repository: SpaceStatusRepository | None = None):
    """独立可跑的 ASGI 应用（uvicorn space_status.api:create_app --factory）。"""
    from fastapi import FastAPI

    app = FastAPI(title="会员空间平台 · 房态计算服务", version="1.0.0")
    app.include_router(router)
    # 始终重设：避免进程内残留上一个仓储（多站点挂载时尤其危险）
    set_repository(repository)
    return app
