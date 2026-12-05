# 房态口径说明（S3-SALES-044）

本文件是「已租 / 空置 / 预留 / 30 天内到期 / 出租率」的唯一口径来源。代码、接口文档、
看板与客户对账都以本文件为准；实现与本文不一致时，以本文为准并改代码。

- 判定基准日：`at_date`（`date`，不带时分秒）。同一份快照可在任意 `at_date` 上重复计算。
- 判定「当前时间」：`now`（带时区的时间点）。**只用于预留是否过期**，与 `at_date` 无关。
- 金额：本单无金额字段；若后续加入，统一以「分」存整数。

## 1. 状态判定（按优先级，命中即停）

对每个工位 `S`（`rentable` 为假时直接落到 ⑤）：

| 序 | 状态 | 条件 | 附加标记 |
| --- | --- | --- | --- |
| ① | `leased` 已租 | 存在活动租约 `L` 使 `L.start_date ≤ at_date ≤ L.end_date` | `expiring_30d`（见 §2） |
| ② | `leased` + `upcoming=true` 已签待起租 | 无 ①，但存在活动租约使 `start_date > at_date` | `upcoming=true`，不带 `expiring_30d` |
| ③ | `reserved` 预留 | 无 ①②，且存在 `status=active` 且 `expires_at > now` 的预留 | `reservation_id` |
| ④ | `vacant` 空置 | 无 ①②③，且工位与单元均可租 | — |
| ⑤ | `unavailable` 不可租 | 工位 `rentable=false`，或所属单元 `rentable=false` | `unavailable_reason` |

补充约定：

1. **区间闭合**：起租日与到期日当天都算在租。`start_date = at_date` 属 ①，`end_date = at_date`
   也属 ①（当天仍在使用）。
2. **不可租优先于租约**：先关房再谈租约，`rentable=false` 的工位即使挂着活动租约也计
   `unavailable`，不计入出租率。
3. **预留晚于租约**：已签待起租（②）优先于预留（③），避免把已签约的工位再放出去。
4. **预留是时间点概念**：`expires_at` 必须严格晚于 `now`；`expires_at == now` 视为已失效。
5. **状态只取一个**：`leased` 同时包含 ①②，用 `upcoming` 区分；两者是同一状态的不同阶段，
   不是两个并列状态。

## 2. `expiring_30d`（30 天内到期）

对 ① 命中的租约 `L`：

```
expiring_30d = (0 ≤ (L.end_date − at_date).days ≤ 30) 且 不存在续约
续约 = 同一对象上另有一份 status=active 的租约 R，满足 R.start_date > L.end_date
```

- 窗口为**闭区间** `[at_date, at_date + 30]`：`+30` 天带标记，`+31` 天不带（验收 1）。
- 「同一对象」包含工位级与单元级租约：整间办公室的续约挂在单元上，成员工位同样豁免。
- 续约必须**在 `end_date` 之后**起租：`R.start_date == L.end_date`（同日递接）不算续约，
  仍提示到期——这种写法意味着两份租约重叠，属于待核对的合同。
- 续约必须是 `active`：已终止或已过期的续约不豁免提醒（验收 2 的常见反例）。
- ② 的租约不参与该标记：还没起租的合同谈不上「到期」。

## 3. 出租率与合约率（工位口径）

| 指标 | 公式 | 含义 |
| --- | --- | --- |
| `occupancy` 出租率 | ① 工位数 ÷ 可租工位总数 | 当天真正被占用的工位 |
| `contracted` 合约率 | （① + ②）工位数 ÷ 可租工位总数 | 已签约（含待起租）的工位 |
| 可租工位总数 | `leased + reserved + vacant` | 即全部工位减去 `unavailable` |

- **预留不进分子**（验收 3）：`reserved` 只计入分母。预留是「可能签、还没签」，把它算进
  出租率会让招商业绩虚高。
- **不可租不进分母**：`rentable=false` 的工位既不是分子也不是分母。
- 输出一律带分子与分母（`numerator` / `denominator`），前端不需要反推。
- 百分比保留 **1 位小数**，四舍五入（ROUND_HALF_UP，不是 banker's rounding）：`1/16 = 6.25% → 6.3`。
- **分母为 0 时返回 `null`**，不返回 `0.0`：整个站点都不可租时，0% 会被看板读成「全部空置」，
  是与事实相反的结论。
- 恒等式（测试里逐条断言）：

```
leased + reserved + vacant + unavailable = total_stations
leased_covering + leased_upcoming        = leased
rentable_total                           = total_stations − unavailable
occupancy.numerator ≤ contracted.numerator ≤ contracted.denominator
```

## 4. 单元口径

| 单元类型 | 出租方式 | 单元状态 |
| --- | --- | --- |
| `workstation_area` 工位区 | 按工位 | 无单一状态；只给各状态工位计数 |
| `office` 独立办公室 | 整间 | 取工位状态 |
| `suite` 套间 | 整间 | 取工位状态 |

整间出租单元的合并规则：

1. 单元 `rentable=false` → `unavailable`。
2. 单元内**任一工位不可租** → 整个单元 `unavailable`。整间出租不能只租一半，这条会拦住
   「单元里坏了一个工位却继续对外报价」的情况。
3. 否则按 `leased > reserved > vacant` 取最高优先级状态。
4. 单元内工位状态不一致 → 置 `mixed=true` 并写入 `warnings`，计数照实出。这是脏数据或
   手工改单的信号，需要运营核对，不能让接口替它猜。
5. 单元级 `expiring_30d` / `upcoming` 由成员工位汇总（任一到期即提示）。

## 5. 分组汇总

按 `floor` × `product_type` 两个维度汇总，工位与单元各一套：

- `station_groups`：各组计数 + 该组自己的 `occupancy` / `contracted`（分母是本组可租工位数）。
- `unit_groups`：只统计整间出租单元；工位区单元单列在 `workstation_area_units`，
  避免「单元数」把 40 个工位的工位区和 1 间办公室混在一起。

分组**可加**：各组分子分母之和等于站点口径（测试 `test_station_groups_sum_back_to_site_totals`）。
分组按 `(floor, product_type)` 升序输出，保证同样输入给同样顺序。

## 6. 并列与脏数据

| 情形 | 处理 | 理由 |
| --- | --- | --- |
| 同一工位多份租约同时覆盖 `at_date` | 取 `end_date` 最晚的一份；相同时取 `start_date` 较晚、再按 id | 结果必须可复现，不能让数据库返回顺序决定房态 |
| 同一工位多份可用预留 | 取 `expires_at` 最早的一份 | 先到期者优先，避免预留被无限叠加 |
| 租约 `start_date > end_date` | 抛 `InvalidLeaseError` | 倒挂是录入错误，静默当成空置会掩盖问题 |
| 工位指向不存在的单元 | 抛 `UnknownUnitError` | 同上 |
| 预留时间戳无时区 | 按 UTC 解释 | 历史数据兼容；新数据必须带时区 |
| 其他站点的行混入快照 | 按 `site_id` 过滤掉 | 多站点共库时的隔离 |

## 7. 算例

站点有 10 个工位：3 个在租（其中 1 个 30 天内到期）、2 个已签待起租、2 个预留、
2 个空置、1 个不可租。

```
leased_covering = 3    leased_upcoming = 2    reserved = 2    vacant = 2    unavailable = 1
可租工位总数     = 3 + 2 + 2 = 7
occupancy       = 3 / 7 = 42.9%
contracted      = (3 + 2) / 7 = 71.4%
expiring_30d    = 1
```

若把 2 个预留算进分子，`occupancy` 会变成 `5/7 = 71.4%`——这正是本口径要避免的虚高。

## 8. 性能约定

500 个单元 / 3000 个工位的快照，单次计算（含全部聚合与分组）预算 300ms。
实测 p50 ≈ 25ms、p95 ≈ 28ms；叠加真实 PostgreSQL 取数（4 条 SELECT）端到端 p50 ≈ 30ms。
见 `evidence/perf.txt`。超出预算时优先扩索引与减少分组重复计算，不允许改口径换速度。
