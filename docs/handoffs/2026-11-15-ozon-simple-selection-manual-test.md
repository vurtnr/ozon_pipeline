# Handoff: Ozon 简单选品真实服务人工测试

> 日期：2026-11-15
> 项目：`/Users/jiaoyumin/rust_workspace/ozon-pipeline`
> 状态：实现、审查和提交已完成；真实本地服务已启动并交给用户人工测试，尚未收到测试结果。

## Current State

- 最新提交：`a69aeb0 Simplify selection into a guided Chinese workflow`。实现范围、验证和限制见 `docs/handoffs/2026-11-15-ozon-simple-selection-entry.md`，本文不重复。
- 产品决定与领域语言已分别固化在 `PRODUCT.md`、`GLOSSARY.md`；默认入口替代旧推荐计划的理由见 `docs/ozon-user-driven-selection-workflow-plan.md` §0。
- 真实本地服务运行于 `http://127.0.0.1:8080/select`，PID `14442`。日志为 `/tmp/ozon-review-server-8080.log`。
- 旧服务于 2026-11-11 启动、未加载新代码，已由本次会话替换；健康检查 200，页面含 9 个中文类目和确认过的默认值，无可见内部术语。
- ego-browser 任务空间 `27`（名称 `ozon real service manual selection test`）已 `handOff()` 给用户，页面保持打开。Agent 未点击“开始选品”。
- 建议用户首次把候选数量改为 1。点击后会真实调用 FreeExchangeRateApi、Seerfar 与 1688，并可能消耗额度；不会自动执行付费趋势、生图、上架或 on_sale。
- 最近一次完整验证：`165 passed`；compileall 与 diff 检查通过。项目仍为 `NO_GATE`，`mutmut` 缺失，未做突变测试。

## Next Steps

1. 等待用户反馈人工测试结果、截图或异常现象；不要假定真实端到端已通过。
2. 若真实流程失败，先保留 Run artifact、服务日志与页面状态，用确定性复现定位；凭证不得写入 handoff 或日志摘录。
3. 若结果只是“需要补充规格”，这是当前可靠规格来源缺失的已知边界，不要从标题猜测或放宽匹配。
4. 测试结束后关闭 PID `14442` 并结束浏览器任务；若用户仍需页面则保留。
5. 新修复沿用独立审查、完整 pytest 和只暂存相关文件；不要混入下述前序工作区改动。

## Working Tree Cautions

- 当前提交后无暂存文件；仍有 `.DS_Store`、白名单、`selection_policy.py`、数据库和相关测试等前序改动，以及 `.impeccable/` 截图、研究文档和旧 Run artifact。
- 不要批量 `git add`，不要把临时服务日志或真实凭据纳入提交。

## Suggested skills

- `diagnosing-bugs`：真实人工测试异常、卡死、扣费或结果映射问题。
- `verify`：修复后的完整 pytest、编译与 diff 检查。
- `/implement`（用户手动触发）：确认修复边界后进入实现。
- `code-review` + `ponytail-review`：新 diff 的独立审查。
- `moli-webfetch`：仅在用户另行授权后做真实页面只读结构核验。
- `/handoff`（用户手动触发）+ `obsidian-vault`：后续会话保存与归档。
