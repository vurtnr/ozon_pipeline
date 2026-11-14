# Handoff: Ozon Slice C4–C5 候选与 1688 货源可追溯展示

> 日期：2026-11-14
> 项目：`/Users/jiaoyumin/rust_workspace/ozon-pipeline`
> 前篇：`docs/handoffs/2026-11-14-ozon-slice-c-scoring-implementation.md`
> 状态：前序 Run 找货/同一性闸与 C4–C5 已分别审查、验证并提交；C6–C7 及其他切片未实施。

## Current State

### 提交与边界

- 前序依赖提交：`235f12a Enforce identity evidence for Run sourcing`。
  - 按用户选择 A，将既有 Run 找货/同一性闸与测试独立审查后先提交。
  - 修复审查发现：未通过同一性不得 `scored→sourced`；按 `metrics.run_id` 隔离推进；`--text` 缺 `queryCn` 按候选失败；缺任务/结果文件明确报错；外部标题/描述压平换行、限长且仅作不可信证据。
- 本轮提交：`Preserve candidate evidence for Run review`（当前 HEAD，哈希以 `git log` 为准）。
  - `select_from_pool.py`：新增 `rejected_candidates`，保留硬过滤阶段、全部原因、原始指标和采集时间；淘汰项不参与评分。
  - `sourcing_agent.py`：保留 `offer_checks` 与 `identity_status`（passed/rejected/missing_image），原 `suppliers` 仍只含通过者。
  - `run_view.py` + `GET /run/<run_id>`：只读展示分数、分项、证据、flags、来源时间、淘汰原因及候选—1688 top5 offer 映射。
  - 查询失败、无货源、相似度低置信分别展示；旧数据缺事实显示「未记录」，趋势/经济/自动选源显示「未执行」。
- `[user-decided]` 货源只锁定 1688，不扩展其他采购平台或货源适配器。Seerfar 仅提供 Ozon 候选指标。
- `[user-decided]` C4–C5 不做 Slice A/B、C6/C7 或 D；推荐方向、类目确认状态等上游缺失字段继续显示「未获取」，不补造。

### 审查与验证

- 前序切片 Standards/Spec 独立审查及最终复审完成；P1 同一性证据闸和其余实质问题已修复。
- C4–C5 Standards/Spec 独立审查及最终复审完成；旧数据计数、状态混淆和零结果语义问题已修复。
- 当前工作区完整门禁：`93 passed`；`compileall`、`git diff --check` 通过。
- 前序隔离快照：`83 passed`；C4–C5 隔离快照：`92 passed`。均仅用 dummy 配置满足 import，无真实外部调用。
- 浏览器用本地 preview fixture 验收桌面候选三态、5 个货源、淘汰原因和 390px 无横向溢出；fixture 已删除，未触发外部 API。
- `mutmut` 未安装，突变加固未执行；项目未声明 `.agents/verification.json` 等 gate，按 verify 协议为 `NO_GATE`，上述命令是本轮实际确定性检查。

## Working Tree Cautions

- 两个提交均未 push；提交后 index 为空。
- 工作区仍有前序白名单/类目 fixture、数据库和研究文档改动，未纳入本轮提交；不要批量 `git add`。
- 备份数据库 `data/pipeline-backup-20261114-114608.db` 继续只读保留；旧服装 Run 不得重新入库。
- 当前生产数据缺 `rejected_candidates` 时页面只会显示「未记录」，不能反推旧 Run 的淘汰数量。

## Next Steps

1. C6：实现 1688 详情 `load_offer_detail(offer_url) -> OfferDetailSnapshot`、原始快照、全部 SKU 与包装解析；本地 fixture 覆盖单位换算、缺失、混卖冲突、占位值和登录墙。
2. C7：严格按确定性最低价 offer/SKU 规则自动选源；搜索 top1 无特权，无匹配/冲突进入 `need_confirm`。
3. Slice D：真实趋势、经济检查、商品必要参数预填及生图前确认；未确认不得消耗生图资源。
4. 自动阶段失败/`need_confirm` 只按候选记录并跳过，Run 继续；补齐全阶段原始日志与新非服装白名单小样本验收。
5. 每片继续独立 code-review、完整 pytest、隔离快照和 diff 检查；不要为展示层引入其他货源平台。
