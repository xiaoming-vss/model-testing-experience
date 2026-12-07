# 场景集合 schema 准备

新库通过唯一 Alembic 基线创建 `api_collections.scenario_plan_json`。首发前已经应用同一基线的开发库需在启动新版控制面前补齐列。先核对目标库与 Alembic 版本，并查询现有列。

```sql
SELECT version_num FROM alembic_version;
SHOW FULL COLUMNS FROM api_collections LIKE 'scenario_plan_json';
```

仅当目标库已应用 `20261103_0001` 且列尚不存在时，由该开发库的维护者执行。

```sql
ALTER TABLE api_collections
  ADD COLUMN scenario_plan_json JSON NULL
  COMMENT '已导入的冻结 API 场景来源与有序执行计划；空值为普通集合';
```

重新查询并确认类型为 `json`、允许为空。该步骤没有数据回填。旧集合继续读取空值。
等待新版 API/UI Worker 启动并声明 `api_dependency_graph/1.0` 后，再从隔离 API 环境运行场景集合。
