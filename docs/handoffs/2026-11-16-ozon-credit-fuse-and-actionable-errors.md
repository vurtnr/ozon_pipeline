# 2026-11-16 Ozon 积分日熔断报障与可行动文案修复

> 会话伞文档：`docs/handoffs/2026-11-16-ozon-manual-selection-imaging-handoff.md`（流程/模块/门禁全貌）。
> 三轮决定与坑清单：`docs/handoffs/2026-11-16-ozon-manual-hot-selection-flow.md`。本文只记伞文档之后的增量。

## Current State（2026-11-16 13:30，易过期）

- 用户带毛利率 5/退货率 15 点选品报"选品暂时未完成"。**根因非 bug**：Seerfar 日熔断 `DAILY_CREDIT_CAP=330` 已耗尽（当日 33 次榜单×10）；新参数组合不命中 24h 缓存 → 必须真实调用 → 熔断。机制按 user-decided Q3 设计生效。
- **已修**：熔断错误原先被吞进通用文案。`selection_runner._failure_message()` 区分 `SF.CreditFuseError` → 「今日选品积分已用完（每日上限），请明日 08:00 后重试」；内部数字不露出。回归测试 `test_credit_fuse_shows_actionable_message`。pytest **245 全绿**，服务已重启（8080）。
- 失败任务 `data/runs/run-20261116-132332-512559`（awaiting 前失败，无 candidates），重置后从选品记录"重新尝试"即可续跑。
- 全部改动仍**未 commit**。

## 稳定事实（一个月后仍值得读）

- **熔断重置 = 北京时间 08:00**，非午夜：`spent_today()` 用 SQLite `date('now')`（UTC）比较本地时间戳（`pipeline.now()`=local）。窗口自洽但偏移 8h。已记录，**未改**（改它=改预算语义，须用户拍板）。
- 缓存命中条件：endpoint+body SHA256 全等且 24h 内（`seerfar_client.CACHE_TTL="-1 day"`）。验证流程想零积分：复用跑过的参数组合。
- 报错 UX 模式：可行动错误（熔断/AppKey 过期/汇率）必须给具体中文文案，通用兜底只留给未知异常。参照 `selection_log` 的 AppKey 映射与本次 `_failure_message`。

## Next Steps / 待用户决定

1. **是否提高 DAILY_CREDIT_CAP**（现 330）——预算闸，用户未答复，禁止擅自调。
2. 是否停 8091 旧实例（PID 见 ps；8080 才是新代码）。
3. 真实生图端到端（成本批准）与 mutmut 安装决定 → 见伞文档 Next Steps。
4. 明日 08:00 后用户可能重试失败任务或带新参数选品；若再报障先查 `selection-status.json` 的 `error_detail`（API 响应会剥掉它）。

## Suggested Skills

- `diagnosing-bugs`：报障先读 run 目录 error_detail 建立事实，再定假设（本次一步定位，无需浏览器回路）。
- `grilling`：预算/阈值类变更必须先拷问确认（cap、sim 阈值均有 user-decided 前科）。
- `tdd` / `verify` / `harden`：文案类小修也留回归测试；交付跑 pytest 全量。
- `ego-browser`：UI 验证；`obsidian-vault`：归档。

## 敏感信息

无密钥写入；凭证在 config.py/环境。积分消耗数字属运营数据，非敏感。
