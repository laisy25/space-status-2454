"""响应模型（pydantic v2）。字段名即对外契约，看板与房态接口共用。"""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .domain import StationStatus, UnitKind


class StatusCounts(BaseModel):
    """工位计数。恒等式：leased + reserved + vacant + unavailable == total_stations。"""

    model_config = ConfigDict(frozen=True)

    total_stations: int = Field(description="本单元/分组内的工位数（含不可租）")
    leased: int = Field(description="① 已租（覆盖 at_date）+ ② 已签待起租，工位数")
    leased_covering: int = Field(description="① 覆盖 at_date 的活动租约工位数")
    leased_upcoming: int = Field(description="② 已签但 start_date 晚于 at_date 的工位数")
    expiring_30d: int = Field(description="① 中租约 30 天内到期且无续约的工位数（① 的子集）")
    reserved: int = Field(description="预留工位数，不计入出租")
    vacant: int = Field(description="空置可租工位数")
    unavailable: int = Field(description="不可租工位数，不参与任何比率")
    rentable_total: int = Field(description="可租工位总数 = leased + reserved + vacant")


class RateBlock(BaseModel):
    """比率一律带分子/分母，前端不需要反推。denominator == 0 时 rate_pct 为 null。"""

    model_config = ConfigDict(frozen=True)

    numerator: int
    denominator: int
    rate_pct: float | None = Field(default=None, description="保留 1 位小数的百分比，如 66.7")


class UnitCounts(BaseModel):
    model_config = ConfigDict(frozen=True)

    total_units: int
    whole_unit_total: int = Field(description="独立办公室 + 套间，整间出租的单元数")
    workstation_area_units: int
    leased: int
    expiring_30d: int
    upcoming: int
    reserved: int
    vacant: int
    unavailable: int


class StationState(BaseModel):
    model_config = ConfigDict(frozen=True)

    station_id: UUID
    station_code: str
    unit_id: UUID
    unit_code: str
    unit_kind: UnitKind
    floor: str
    product_type: str
    status: StationStatus
    expiring_30d: bool = False
    upcoming: bool = False
    lease_id: UUID | None = None
    lease_start_date: date | None = None
    lease_end_date: date | None = None
    reservation_id: UUID | None = None
    reservation_expires_at: datetime | None = None
    unavailable_reason: str | None = Field(
        default=None, description="not_rentable_station / not_rentable_unit"
    )


class UnitState(BaseModel):
    model_config = ConfigDict(frozen=True)

    unit_id: UUID
    unit_code: str
    kind: UnitKind
    floor: str
    product_type: str
    rentable: bool
    status: StationStatus | None = Field(
        default=None, description="整间出租单元取工位状态；工位区为 null，只看 counts"
    )
    expiring_30d: bool = False
    upcoming: bool = False
    mixed: bool = Field(default=False, description="整间出租单元内工位状态不一致（脏数据信号）")
    station_count: int
    counts: StatusCounts


class StationGroup(BaseModel):
    """按楼层 × 产品类型汇总（工位口径）。"""

    model_config = ConfigDict(frozen=True)

    floor: str
    product_type: str
    counts: StatusCounts
    occupancy: RateBlock
    contracted: RateBlock


class UnitGroup(BaseModel):
    """按楼层 × 产品类型汇总（单元口径）。"""

    model_config = ConfigDict(frozen=True)

    floor: str
    product_type: str
    unit_total: int = Field(description="整间出租单元数（独立办公室 + 套间）")
    workstation_area_units: int = Field(description="工位区单元数，单列不计入 unit_total")
    leased: int
    expiring_30d: int
    upcoming: int
    reserved: int
    vacant: int
    unavailable: int


class SpaceStatusResult(BaseModel):
    """compute_space_status 的输出，也是 GET /space-status 的响应体。"""

    model_config = ConfigDict(frozen=True)

    site_id: UUID
    at_date: date
    computed_at: datetime
    duration_ms: float = Field(description="本次计算（含聚合）耗时，不含取数")
    counts: StatusCounts
    occupancy: RateBlock = Field(description="① / 可租工位总数")
    contracted: RateBlock = Field(description="(① + ②) / 可租工位总数")
    unit_counts: UnitCounts
    station_groups: list[StationGroup]
    unit_groups: list[UnitGroup]
    stations: list[StationState] | None = Field(
        default=None, description="明细，默认不下发；看板只取聚合"
    )
    warnings: list[str] = Field(default_factory=list, description="数据质量提示，不影响计数")
