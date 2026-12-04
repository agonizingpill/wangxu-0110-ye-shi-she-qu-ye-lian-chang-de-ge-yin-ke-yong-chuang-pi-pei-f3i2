# 夜室

社区共享排练室按场地容量、夜间开放时段和真实隔音测次提供可预约窗口。管理员发布隔音特征契约，预约员绑定经独立验收的测次。系统将原生测次和经许可保守换算的测次分别标记，异常或过期数据送入复核队列。

## 本地运行

使用 Python 3.11.2，直接运行：

    python3 -m app demo
    python3 -m unittest
    python3 -m app seed
    python3 -m app call active-contract --role viewer --body '{}'
    python3 -m app call search --role viewer --body '{"day":"2026-12-18","starts":1140,"ends":1280,"group_size":6,"minimum_duration":45,"district":"South"}'

演示在临时数据库依次获取可预约结果、确认一项预留，并尝试为同一窗口重复占位。正式运行时在数据目录使用 SQLite WAL。查看 [服务命令](docs/http.md)、[隔音测次](docs/acoustics.md)、[预约流程](docs/rehearsal-window.md) 和 [隔音优先排序试验](docs/experiment.md)。

## 排序试验

`start-experiment` 开启按团抽签、分组固定的 A/B 试验：对照组用原排序，试验组提高隔音权重、降低地段权重；两组入选条件相同。搜索体带 `band` 即按团分组，只有搜到可订推荐才记参试；重试返回原回执且不重复计数；停试后新搜索恢复原排序，旧回执订场仍照常校验资格，晚到的确认按预留回执记回原试验。`experiment-report` 按组返回参试团数与订成团数（每团一次，确认后取消也算订成）。详见 [试验说明](docs/experiment.md) 与 `tests/test_experiment.py`。

## Docker

    docker compose up -d --build --wait
    docker compose exec -T api python3 -m app seed
    curl -fsS http://127.0.0.1:18709/health
    docker compose exec -T api python3 -m unittest

HTTP 会话通过 POST /session 取得。读取开放窗口使用 viewer，登记测次和预留使用 operator，复核测次与确认预约使用 admin。各服务的健康检查、存储快照和审计见 [部署说明](docs/operating.md)。示例凭据仅用于本地演示。
