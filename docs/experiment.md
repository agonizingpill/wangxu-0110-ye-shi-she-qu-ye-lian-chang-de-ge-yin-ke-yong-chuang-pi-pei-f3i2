# 隔音优先排序试验（A/B）

试验比较两种排法：

- **对照组 `control`（A 组）**：沿用原排序——隔音测次、时段贴合、地段同区加分、读数新旧与换算折扣的现有权重。
- **试验组 `treatment`（B 组）**：多看隔音、少看地段——隔音分量权重 ×2（`min(loss/12, 4) * 2`），同区地段加分由 `1.75` 降到 `0.25`，其余因子不变。

两组使用**完全相同的入选条件**：`Need` 的时间/人数/时长/地段校验、`suitable` 窗口条件、占位冲突、隔音契约评估（合格 / 复核 / 过滤）都不变；两个组只改评分权重，因此候选集一致，只有顺序和分数不同。

## 分组与参试

- 搜索请求可带团标识，字段名接受 `band`（也兼容 `band_id`、`band_key`、`band_code`、`band_name`、`ensemble`、`ensemble_id`、`ensemble_name`、`group`、`group_id`、`group_name`）。不带团标识的搜索与旧行为完全一致，不进试验。
- 试验处于 `running` 时，按 `(试验代码, 团标识)` 做确定性抽签（SHA-256 哈希 50/50），结果持久化在 `experiment_assignments`，**同团分组固定**，后续搜索、换查询都不会改组。
- 只有搜索返回至少一条 `bookable` 推荐（响应 `choices` 非空）时，才在 `experiment_enrollments` 登记一次参试；只有复核项（`degraded`）或没有可订窗口的搜索不算参试。

## 回执与重试

每次搜索仍写入 `availability_results` 回执及其 `availability_choices`。试验搜索的回执额外快照 `experiment / band / arm`。

- 同一团、同一检索条件的重复试验搜索视为重试：返回**原来的回执**（相同 `result` 与 `choices`/分数），不新增回执、不重复记参试。去重键是规范化后的检索向量（日期、起止分钟、人数、最短时长、地段、limit + 团标识）。
- 也可在请求体带 `search_key`（兼容 `search_token`、`retry_key`、`idempotency_key`、`request_key`、`client_token`、`search_id`、`nonce`）做客户端重试键；同一键配合不同请求体返回 409。
- 通用 HTTP `Idempotency-Key` 头对 `search` 仍按原设计不做传输层重放（搜索每次按当前占位重算）；试验内的重试语义由上述领域去重保证。

## 停试与旧回执订场

- `stop-experiment` 后试验状态为 `stopped`：之后的新搜索即使带团标识也走**原排序**（control 权重），且不再登记参试/写试验快照。
- 停试前发出的旧回执继续有效：`hold` / `confirm` 仍执行原有的契约 epoch、窗口/房间修订号、适用性与隔音证据校验（`reservations.current_choice` 未加任何试验旁路）。
- 预留与确认通过 `commitments.result` 关联到**本团预留时使用的回执**；晚到的确认照常把该团记进原试验、原分组，与确认发生时试验是否已停止无关。
- 报告的“订成”口径是**曾确认**：`commitment_history` 中存在 `confirmed` 事件即算；确认后被 `release`（取消）仍计订成过。每个团在每组只算一次（`COUNT(DISTINCT band)`），同一团多张预留/多次确认不重复计数。

## 接口

所有命令都通过既有 `POST /commands/{operation}`（或 `python3 -m app call <command>`）分发，角色不限（本地演示三角色均可调用；与既有只读命令一样走同一套会话/审计/事务）。

| 命令 | 作用 | 主要请求体 |
|---|---|---|
| `start-experiment`（别名 `experiment-start`） | 启动唯一在跑的试验，返回两组定义 | `{"code":"EXP-1"}`（可省略，默认 `RANK-SOUND`；另接受 `experiment`/`name`） |
| `stop-experiment`（别名 `experiment-stop`） | 停止试验；不传 code 时停当前在跑的试验 | `{"code":"EXP-1"}` |
| `experiment-report`（别名 `experiment-results` / `experiment-metrics` / `experiment-stats` / `experiment-summary` / `report-experiment`） | 按组报参试团数与订成团数 | `{"code":"EXP-1"}`（可省略，取最近试验） |
| `experiment-status` | 试验状态与每团抽签结果 | `{"code":"EXP-1"}` |
| `experiment` | 单命令路由：`{"action":"start|stop|report|status", ...}` | 同上 |

`experiment-report` 的每组数据同时给出规范字段和常见别名：

```json
{
  "groups": [
    {"group": "A", "arm": "control", "participating_bands": 2, "booked_bands": 1,
     "participants": 2, "participating": 2, "booked": 1, "confirmed_commitments": 1},
    {"group": "B", "arm": "treatment", "participating_bands": 3, "booked_bands": 2,
     "participants": 3, "participating": 3, "booked": 2, "confirmed_commitments": 3}
  ],
  "totals": {"participating_bands": 5, "booked_bands": 3},
  "bands": [{"band": "BAND-1", "arm": "treatment", "group": "B", "booked": true}]
}
```

`by_group` 与顶层 `A`/`B`/`control`/`treatment` 键也指向同一组统计，方便不同调用方式取值。

## 示例（CLI）

```bash
python3 -m app seed
python3 -m app call start-experiment --role admin --body '{"code":"EXP-SOUND"}'
python3 -m app call search --role viewer --body \
  '{"day":"2026-12-18","starts":1140,"ends":1280,"group_size":6,"minimum_duration":45,"district":"South","band":"BAND-1"}'
python3 -m app call hold --role operator --body \
  '{"reference":"HOLD-1","result":1,"opening":"WIN-SOUTH","group_name":"Band One"}'
python3 -m app call confirm --role admin --body \
  '{"reference":"HOLD-1","acknowledgement":"SIGN-1"}'
python3 -m app call stop-experiment --role admin --body '{"code":"EXP-SOUND"}'
python3 -m app call experiment-report --role viewer --body '{"code":"EXP-SOUND"}'
```

## 存储

迁移 `domain/migrations/040_experiment.sql` 新增 `experiments`、`experiment_assignments`、
`experiment_enrollments`、`experiment_search_replays` 四张表，并给
`availability_results` 增加 `experiment / band / arm` 快照列。测试见
`tests/test_experiment.py`（`python3 -m unittest` 或 `pytest -q`）。
