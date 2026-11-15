# Handoff: Ozon C7 Run 接线与选源快照

> 日期：2026-11-15
> 项目：`/Users/jiaoyumin/rust_workspace/ozon-pipeline`
> 状态：C7 Run 接线、Run 页展示、独立审查和完整回归已完成；真实 1688 与 Slice D 未验收。

## Current State

- `sync_to_db.py::sync_run()` 不再采用搜索 top1：逐候选把全部 suppliers 交给 `source_selection.select_source()`，仅 `selected` 且属于同一 Run 的 `scored` 商品推进 `sourced`。
- 可选输入为 `data/runs/<run_id>/ozon-specs.json`，结构是 `ozonId -> 规格字典`。文件、条目或规格缺失时记录 `need_confirm / missing_ozon_specs`，不会调用详情抓取。
- 原始 `sourcing.json` 保持不变；完整 C6/C7 结果写入 `source-selection.json`，包含详情快照、issues、`offer_id + sku_id` 与选源证据。数据库 `metrics_json.sourcing` 只保存摘要。
- `source-selection.json` 是不可变快照；重复 `sync_run()` 直接复用，不重新选源或抓取。快照与 sourcing 候选/offer 不匹配时明确 `SystemExit`，不静默修复。
- 搜索失败记录 `query_failed`；`need_confirm`、`no_source` 和失败均按候选跳过并继续。未预期程序异常不伪装成业务状态。
- `run_view.py` 展示选源状态、issues 和货源是否被选中；成功时展示 offer/SKU、匹配规格、价格、包装、parser 版本和采集时间，不渲染原始 Markdown。
- 旧词级 `sync()` 未修改；Slice D、真实趋势、经济检查、生图与外部写均未实施。

## 本轮确认边界

- `[user-decided]` 本切片只做 C7 Run 接线与最小 Run 页展示，不做真实 1688 抓取、Slice D 或旧 `sync()` 修复。
- `[user-decided]` 规格由 `ozon-specs.json` 显式提供，不从标题或 `categoryPath` 猜测。
- `[user-decided]` 选源快照不可变；需要新规格或重新选源时创建新 Run，本切片不提供重选命令。
- `[user-decided]` 原始找货与派生选源分文件持久化，只有 `selected` 推进 `sourced`。

## Review & Verification

- Standards/Spec 两个干净上下文 reviewer 均完成审查；已修复 docstring、同一性测试分支、快照不匹配裸异常及货源选中标记。可选状态常量抽象未采纳。
- `python3 -m pytest -q`：`145 passed`。
- `python3 -m compileall -q .`：exit 0；`git diff --check`：exit 0。
- 本地 Mock 页面截图验收：selected/need_confirm、SKU/包装与 issues 可见，无横向溢出，原始 Markdown 未泄露；未加载真实 Run。
- 项目无声明式统一 gate：`NO_GATE`；以上是仓库既有回归实践。
- `mutmut` 未安装：`ENV_MISSING`，未自动安装，未做突变加固。

## Working Tree Cautions

- C6/C7 Module、测试和 fixtures 是本次 Run 接线的必要依赖，与本切片一起纳入交付；不得混入白名单、数据库、类目或其他前序脏改动。
- 工作区仍有 `.DS_Store`、`build_whitelist.py`、`selection_policy.py`、`data/pipeline.db` 等无关改动；禁止批量 `git add`。
- 未执行真实 1688、付费趋势、外部写或生图；未记录凭证。

## Next Steps

1. 接续 Slice D1：真实趋势 Adapter 与逐候选告警状态，付费 API 全部 Mock，单独确认前 N、缓存与熔断契约。
2. D2 只能使用已选 SKU 采购价和校验后的包装数据；`need_confirm` 不得进入经济通过或生图。
3. 若需真实 1688 结构验证，仍须单独授权一次未登录只读抓取；登录墙/验证码不绕过。
4. 如需突变门禁，经用户确认安装 `mutmut` 后仅对变更 Module 增量执行，默认杀伤率目标 ≥85%。
