# Handoff: Ozon 当前状态与 C6 续作入口

> 日期：2026-11-15
> 项目：`/Users/jiaoyumin/rust_workspace/ozon-pipeline`
> 范围：当前完成度、真实卡点与下一会话的 C6 实施入口。

## Current State

### 唯一事实源

- 正式规划与 Slice 定义：`docs/ozon-user-driven-selection-workflow-plan.md`。当前状态为 C1–C5 已实现，C6–C7 及其他切片未实施。
- 实现、验证和工作区注意事项：`docs/handoffs/2026-11-14-ozon-slice-c4-c5-run-view.md`，本文不重复展开。
- 最近提交：`433aecc`（C1–C3）、`235f12a`（Run 找货与同一性闸）、`0640ef2`（C4–C5）。本地 `main` 领先 `origin/main` 3 个提交，均未 push。
- 当前完整回归：`93 passed`；隔离快照与浏览器验收记录见前篇 handoff。

### 本轮新增判断

- **C6 可以开始，当前没有已确认的外部硬卡点。** 1688 详情未登录只读抓取尚未实测；登录墙、验证码或页面不可得时按正式设计进入 `need_confirm`，不得绕过访问限制。
- `[user-decided]` 货源只锁定 1688，不扩展其他采购平台或货源适配器。
- **真实遗留风险**：`sync_to_db.py` 的旧词级 `sync()` 仍以「trend/econ worker 未实现」为备注推进 `checked`、`profitable`。这不是新 Run 的 `sync_run()` 行为；后者只推进 `scored→sourced`，要求同一 Run 且 `identity_status="passed"`。旧词级入口在生产使用前必须停用或修复，避免未核验候选进入下游。
- D 的已知实现缺口包括 Ozon `category_id` 映射、品级 spec 自动产线、真实趋势与经济闸；这些是必须实现的模块，不是已确认的外部阻塞。
- 尚未执行新的非服装白名单小样本 Run，不能宣称真实端到端验收通过。
- 增长与 `sellerType` 语义未核实，价格空间是代理估算；不得升级为已校准硬淘汰阈值。
- `mutmut` 未安装，突变加固未执行；项目未声明统一 verification gate。
- 工作区仍有白名单、数据库、类目 fixture 和研究文档等无关改动；不要批量暂存。完整清单以 `git status` 为准。

## Next Steps

1. 进入 C6 前重新确认公开 seam 与验收 fixture；实现 `load_offer_detail(offer_url) -> OfferDetailSnapshot`，不提前实现 C7。
2. C6 覆盖全部 SKU、规格/颜色、采购价、包装重量和尺寸；统一单位并保留原文、原始单位、来源段落、采集时间和 parser 版本。
3. 用本地 fixture 覆盖单位换算、缺失、混卖冲突、`1g/1cm` 占位值、登录墙与解析失败；实时抓取不作为测试前提。
4. C6 通过独立审查后，再实施 C7 的确定性最低价 offer/SKU 自动选源。
5. 旧词级 `sync()` 的停用或修复应单独划定切片并获用户确认，不顺手混入 C6。

## Suggested skills

- `/implement`（用户手动触发）：进入 C6 实现。
- `grilling`：确认详情快照、混卖冲突和登录墙边界。
- `tdd`：详情 Module 的公开契约与本地 fixture。
- `codebase-design` + `domain-modeling`：详情 Module 深度与快照语义。
- `moli-webfetch`：经授权后验证 1688 详情未登录只读抓取；不绕过登录墙或验证码。
- `diagnosing-bugs`：真实详情结构、字段语义或解析异常。
- `code-review`：C6 完成后的 Standards/Spec 独立审查。
- `verify`：完整 pytest、编译与 diff 检查。
- `harden`：测试全绿后做增量突变；当前缺 `mutmut`。
