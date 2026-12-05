# 会员空间平台 · 房态计算服务（S3-SALES-044）

按工位粒度计算某站点某天的房态（已租 / 已签待起租 / 预留 / 空置 / 不可租），
输出 30 天内到期提醒、出租率、合约率，以及按楼层 × 产品类型的汇总。
同一份代码同时服务房态接口与管理看板。

## 交付物

| 交付物 | 位置 |
| --- | --- |
| 房态计算服务代码 | `space_status/`（domain / compute / models / repository / api / schemas / synth） |
| 单元测试（含边界日期） | `tests/`，100 条 |
| 口径说明文档 | `docs/metrics.md` |
| 性能测试结果 | `evidence/perf.txt`、`tests/test_perf.py` |
| README | 本文件 |
| 运行证据 | `evidence/`：pytest 全文与 JUnit、HTTP 转录、PG 版本与行数、DDL、环境版本 |

### 文件索引

| 文件 | 内容 |
| --- | --- |
| `space_status/domain.py` | 不可变领域对象，计算层的唯一输入 |
| `space_status/compute.py` | 四态判定、到期窗口、续约豁免、比率与分组聚合 |
| `space_status/schemas.py` | pydantic 响应模型，即 HTTP 契约 |
| `space_status/models.py` | 四张业务表（审计列、软删除、复合索引、CHECK 约束） |
| `space_status/repository.py` | SQL / 每请求 Session / 内存三种取数实现 |
| `space_status/api.py` | `GET /api/v1/sites/{site_id}/space-status` |
| `space_status/synth.py` | 500 单元 / 3000 工位确定性数据集 |
| `docs/metrics.md` | 口径说明（验收对账依据） |
| `evidence/tests.txt` | `python -m pytest` 全文与末行汇总 |
| `evidence/junit.xml` | 逐用例结果 |
| `evidence/perf.txt` | 口径 A（纯计算）与口径 B（端到端）分列的性能报告 |
| `evidence/http-transcript.txt` | 真实 uvicorn 的 5 个请求/响应（200×3、422、404） |
| `evidence/pg-version.txt` | PostgreSQL 16.9 版本、表与索引、行数 |
| `evidence/schema.sql` | 由模型导出的 PostgreSQL DDL |
| `evidence/environment.txt` | Python 与依赖版本 |

一键复跑（含重生成全部证据）：`python scripts/collect_evidence.py --pg`。


## 目录结构

```
space_status/
  domain.py      不可变领域对象（Unit/Station/Lease/Reservation/SpaceSnapshot）
  compute.py     核心：compute_space_status(site_id, at_date, snapshot)
  schemas.py     pydantic v2 响应模型（也是 HTTP 契约）
  models.py      SQLAlchemy 2 模型（统一审计列 + 软删除 + 复合索引）
  repository.py  取数层：SQL / 每请求 Session / 内存快照三种实现
  api.py         FastAPI 路由 GET /api/v1/sites/{site_id}/space-status
  synth.py       确定性合成数据集（500 单元 / 3000 工位）
tests/           94 条用例（优先级、到期、口径、单元、分组、接口、真实库、性能）
scripts/         bench.py / seed_pg.py / collect_evidence.py / http_transcript.py
docs/metrics.md  口径说明
```

## 快速开始

```bash
python -m pip install -r requirements.txt

# 1) 跑测试（不依赖数据库；真实库用例自动跳过）
python -m pytest

# 2) 起演示服务（合成数据，无需库）
python -m uvicorn scripts.demo_server:app --port 8021

# 3) 真实 PostgreSQL（可选）：建库后灌数再跑全量用例
export SPACE_STATUS_DATABASE_URL='postgresql+psycopg://postgres@127.0.0.1:5432/space_status'
python scripts/seed_pg.py
python -m pytest

# 4) 一次性重生成全部证据
python scripts/collect_evidence.py --pg
```

## 接口

```
GET /api/v1/sites/{site_id}/space-status?at_date=2026-03-01&include_stations=false
```

| 参数 | 类型 | 说明 |
| --- | --- | --- |
| `site_id` | path，UUID | 站点 |
| `at_date` | query，`YYYY-MM-DD` | 判定基准日，缺省为服务器当天 |
| `include_stations` | query，bool | 是否下发逐工位明细；看板默认关闭 |

响应要点（完整字段见 `space_status/schemas.py`）：

```json
{
  "counts": {"total_stations": 3000, "leased": 2197, "leased_covering": 2027,
             "leased_upcoming": 170, "expiring_30d": 164, "reserved": 280,
             "vacant": 415, "unavailable": 108, "rentable_total": 2892},
  "occupancy":  {"numerator": 2027, "denominator": 2892, "rate_pct": 70.1},
  "contracted": {"numerator": 2197, "denominator": 2892, "rate_pct": 76.0},
  "unit_counts": {"total_units": 500, "whole_unit_total": 450, "workstation_area_units": 50},
  "station_groups": [{"floor": "F1", "product_type": "flex", "counts": {}, "occupancy": {}}],
  "unit_groups": [],
  "warnings": []
}
```

错误码：`404` 站点无工位数据；`422` 脏数据（租约起止倒挂、未知单元）或 `at_date` 格式非法；
`503` 仓储未初始化。

## 数据与配置来源

| 数据 | 来源 | 获取方式 |
| --- | --- | --- |
| 单元 / 工位 / 租约 / 预留 | 本单 PostgreSQL（`space_unit` / `space_station` / `space_lease` / `space_reservation`） | `SqlAlchemyRepository` 4 条 SELECT，全部带 `site_id` 与 `deleted_at is null` |
| 判定基准日 `at_date` | 请求参数，缺省服务器当天 | 不做时区换算：房态是「按天」的口径 |
| 预留的当前时间 `now` | 服务进程 UTC 时间，测试可注入 | 仅用于判断 `expires_at > now` |
| 数据库连接 | 环境变量 `SPACE_STATUS_DATABASE_URL` | 代码里没有硬编码连接串与密钥 |
| 演示 / 性能数据 | `space_status/synth.py`，seed=2454 确定性生成 | 全部虚构，无真实企业或个人信息；UUID 由 `uuid5` 派生 |
| 站点归属与 org_id | 上游数据中台（本单为接口桩） | 本单只消费已鉴权的 `site_id`；鉴权与 org 过滤在网关，见「对接点」 |

## 对接点（依赖上游的接口，本单用桩）

1. **租约来源**：本单直接读 `space_lease`。合同系统上线后，把
   `SqlAlchemyRepository.load_snapshot` 换成对合同服务的 `GET /contracts?site_id=&on=`，
   返回同样的 `Lease` 结构即可，`compute.py` 不动。
2. **鉴权与站点归属**：网关注入 `site_id` 并对 `org_id` 做校验；本服务不做用户态判断，
   也不接受客户端传入 `org_id`。
3. **未接入**：会员 CRM、商机流转、小程序端。它们读本接口的聚合字段，不重复实现口径。

## 实现要点

- **纯函数内核**：`compute_space_status` 只吃不可变的 `SpaceSnapshot`，不碰 Session、不碰 HTTP。
  换存储、加缓存、写离线回放都不用改算法。
- **判定顺序写死在代码里**（`compute.py` 的 `_state_for_station`），优先级与
  `docs/metrics.md` §1 一一对应，并用优先级用例锁住「② 高于 ③」这类易回归的细节。
- **百分比用 `Decimal` + ROUND_HALF_UP**：`1/16 → 6.3%`，不用浮点也不用 banker's rounding。
  分母为 0 返回 `null`。
- **脏数据显式报错**：租约起止倒挂抛 `InvalidLeaseError`，工位指向未知单元抛
  `UnknownUnitError`，接口转 422；不静默降级成「空置」。
- **软删除与站点隔离在取数层**：`deleted_at is not null` 的行不进快照，跨站点行按 `site_id` 过滤，
  计算层不需要再判一次。
- **一次分组、一次聚合**：3000 工位的明细按 `unit_id` 分桶后再做单元聚合，避免
  O(单元 × 工位) 的重复扫描（这是把 p95 从 200ms 压到 28ms 的那处改动）。
- **确定性输出**：工位与分组都按 `(floor, product_type, unit_code, station_code, id)` 排序，
  同样输入给同样顺序，看板可以逐日对比。

## 性能

500 单元 / 3000 工位（`space_status/synth.py`，seed=2454）。**验收 4 的判据是口径 A（纯计算，不含取数）**；
口径 B 是对接真实库后的端到端参考值，列在这里是为了不让两个数字混淆：

| 口径 | 场景 | p50 | p95 | max | 预算 |
| --- | --- | --- | --- | --- | --- |
| A（验收判据） | 纯内存计算，30 次 | 25.3ms | 27.3ms | 29.6ms | 300ms |
| B（参考值） | PostgreSQL 16.9 取数 + 计算，10 次 | 33.2ms | 37.9ms | 44.5ms | 300ms |

详见 `evidence/perf.txt`（由 `python scripts/bench.py --pg` 生成，两段分别标注口径）。

## 测试

100 条用例，全部通过（`evidence/tests.txt`）。分组：

| 文件 | 覆盖 |
| --- | --- |
| `test_lease_priority.py` | 四态优先级阶梯（参数化逐级锁定）、闭区间、重叠租约、单元级租约、不可租 |
| `test_expiring_30d.py` | 30/31 天边界、续约豁免（含单元级、同日递接、已终止续约） |
| `test_rates.py` | 预留不进分子、待起租进合约率、不可租出分母、1 位小数、分母为 0 |
| `test_units_groups.py` | 整间出租取工位状态、mixed 告警、楼层 × 产品类型分组可加 |
| `test_errors.py` | 脏数据报错、站点隔离、naive 时间戳、可复现性 |
| `test_api.py` | 接口契约、明细开关、404/422/503 |
| `test_repository_pg.py` | 真实 PostgreSQL 16.9 建表/灌数/取数/软删/端到端耗时 |
| `test_perf.py` | 3000 工位 < 300ms、明细不改变复杂度 |

## 不含

真实合同系统/会员 CRM 的读写、Alembic 迁移（正式表归数据中台，本单只提供 DDL 供对齐）、
前端看板与小程序页面、历史房态归档与回放、房源定价与工位排布。
