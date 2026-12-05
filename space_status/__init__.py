"""会员空间平台 · 房态计算服务（S3-SALES-044）。

对外只暴露一个纯函数 ``compute_space_status``，加上取数层与 HTTP 层。
"""

from __future__ import annotations

from .compute import EXPIRING_WINDOW_DAYS, compute_space_status, counts_for, rate_block
from .domain import (
    Lease,
    LeaseStatus,
    Reservation,
    ReservationStatus,
    SpaceSnapshot,
    Station,
    StationStatus,
    Unit,
    UnitKind,
)
from .errors import (
    DuplicateTargetError,
    InvalidDateError,
    InvalidLeaseError,
    SpaceStatusError,
    UnknownUnitError,
)
from .schemas import (
    RateBlock,
    SpaceStatusResult,
    StationGroup,
    StationState,
    StatusCounts,
    UnitCounts,
    UnitGroup,
    UnitState,
)

__all__ = [
    "EXPIRING_WINDOW_DAYS",
    "compute_space_status",
    "counts_for",
    "rate_block",
    "Lease",
    "LeaseStatus",
    "Reservation",
    "ReservationStatus",
    "SpaceSnapshot",
    "Station",
    "StationStatus",
    "Unit",
    "UnitKind",
    "SpaceStatusError",
    "UnknownUnitError",
    "InvalidDateError",
    "InvalidLeaseError",
    "DuplicateTargetError",
    "RateBlock",
    "SpaceStatusResult",
    "StationState",
    "StationGroup",
    "StatusCounts",
    "UnitCounts",
    "UnitGroup",
    "UnitState",
]

__version__ = "1.0.0"
