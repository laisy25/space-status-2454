"""计算层的显式错误：脏数据不静默降级成「空置」。"""

from __future__ import annotations


class SpaceStatusError(Exception):
    """房态计算相关错误的基类。"""


class UnknownUnitError(SpaceStatusError):
    """工位引用了本站点不存在的单元。"""

    def __init__(self, station_id: object, unit_id: object) -> None:
        self.station_id = station_id
        self.unit_id = unit_id
        super().__init__(f"station {station_id} 引用了未知单元 {unit_id}")


class InvalidDateError(SpaceStatusError):
    """at_date 必须是 date，不能是 datetime，也不能为空。"""


class InvalidLeaseError(SpaceStatusError):
    """租约本身不合法（起止日期倒挂、目标为空等）。"""


class DuplicateTargetError(SpaceStatusError):
    """同一对象上出现互相矛盾的活动记录（同一天两份活动租约时间完全重合属正常，允许）。"""
