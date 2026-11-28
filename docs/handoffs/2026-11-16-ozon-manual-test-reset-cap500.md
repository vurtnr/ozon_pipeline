# Handoff：人工手测前全量数据重置 + 日积分上限 500

## Current State（2026-11-16 15:35，易过期）

- [user-decided] 用户原话「删除全部的数据，开放积分限制上限到500，我要做一次人工手测」→ `DAILY_CREDIT_CAP` 330→500（seerfar_client.py），8080 已重启加载（PID 17490）。此前 handoff「cap 待用户答复」项就此关闭。
- [user-decided] 运行时数据全清：DB 7 表（products/events/reviews/keywords/credit_log/harvested_seeds/seerfar_cache）DELETE + sqlite_sequence 重置；`data/runs/*`、`data/gen/*` 删除；8080 日志重启时截断。**无备份**（用户明确要清空）。
- 保留静态参考数据：categories-leaf/category-tree-ru/ozon-commission/ozon-logistics/selection-whitelist JSON、data.xlsx（应用输入，非测试数据）。
- 服务端 quota 实测：creditLimit 10000 / creditUsed 559（quota 免费接口）。本地 500 闸独立生效。
- pytest 265 全绿。

## 稳定事实

- 缓存随清库失效：手测新参数组合会真实扣积分，无 24h 缓存命中可借。
- 未动项：`MAX_RUN_CALLS=10` 单 Run 调用硬上限仍在（次数闸，非积分闸）；8091 旧实例仍跑旧代码（330），停不停仍待用户决定；熔断重置仍北京时间 08:00。

## Next Steps

1. 用户人工手测；若单 Run 超 10 次 Seerfar 调用报 Run 熔断，先问用户是否放开 MAX_RUN_CALLS。
2. 8091 旧实例去留仍待用户拍板。