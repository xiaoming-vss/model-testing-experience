# 场景集合 schema 准备

新库通过唯一 Alembic 基线创建 `api_collections.scenario_plan_json`。首发前已经应用同一基线的开发库需在启动新版控制面前补齐列。先核对目标库与 Alembic 版本，并查询现有列。

```sql
SELECT version_num FROM alembic_version;
SHOW FULL COLUMNS FROM api_collections LIKE 'scenario_plan_json';
```

如果目标库已有该列，发布前在只读事务中核对旧开发版是否已导入过场景集合。

```sql
START TRANSACTION READ ONLY;
SELECT COUNT(*) AS frozen_scenario_collections
FROM api_collections WHERE scenario_plan_json IS NOT NULL;
ROLLBACK;
```

计数非零时，按集合计划记录的候选与采用令牌核对每个场景的原始运行时缺口及执行断言，再放行旧集合运行。缺少对应证明的场景须在修复版中补齐并重新导入。

仅当目标库已应用 `20261103_0001` 且列尚不存在时，由该开发库的维护者执行。

```sql
ALTER TABLE api_collections
  ADD COLUMN scenario_plan_json JSON NULL
  COMMENT '已导入的冻结 API 场景来源与有序执行计划；空值为普通集合';
```

重新查询并确认类型为 `json`、允许为空。该步骤没有数据回填。旧集合继续读取空值。
等待新版 API/UI Worker 启动并声明 `api_dependency_graph/1.0` 后，再从隔离 API 环境运行场景集合。
