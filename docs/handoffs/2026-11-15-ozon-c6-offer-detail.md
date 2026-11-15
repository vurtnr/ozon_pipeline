# Handoff: Ozon Slice C6 1688 详情快照与本地解析

> 日期：2026-11-15
> 项目：`/Users/jiaoyumin/rust_workspace/ozon-pipeline`
> 状态：C6 本地 fixture 实现、独立审查与回归已完成；真实 1688 页面尚未抓取验证，C7 未实施。

## Current State

### 实现范围

- 新增 `offer_detail.py`，公开 seam 为 `load_offer_detail(offer_url) -> OfferDetailSnapshot`。
- 快照包含 `offer_id`、`offer_url`、`fetched_at`、`parser_version`、原始 Markdown、`status`、结构化 `issues` 与全部已解析 SKU。
- SKU 包含 `sku_specs`、采购价、统一为 g/mm 的包装数据，以及 `raw_text`、`raw_unit`、`source_section` 证据；支持多个 SKU 表合并。
- Moli 使用未登录只读 `moli fetch --dump markdown --wait done --block-private-networks`，不传 cookie/profile；非法 URL 不触发外部调用。
- 未接入 Run 持久化，未实现 C7 的规格匹配、最低价 offer/SKU 选择或经济检查。

### 本轮确认边界

- `[user-decided]` 测试只走公开 seam，Moli 子进程 Mock 为本地 Markdown fixture；实时抓取不是测试前提。
- `[user-decided]` 登录墙、验证码、缺失、解析失败与混卖冲突返回 `need_confirm`；网络/页面不可得返回 `query_failed`；程序缺陷才可抛异常。
- `[user-decided]` 混卖保留全部已解析 SKU 和字段，但快照整体不得视为通过；C6 不提前筛选或选源。
- `[user-decided]` 仅拦截 `1g`、任一边 `1cm`、非正数与不可解析值，不增加过轻/过小猜测阈值。
- `[agent-suggested]` 当前 fixture 使用 Markdown 表格及显式 `销售规格` 列；这不是已核实的真实 1688 页面结构。代码已有 `shortcut` 注释，取得真实 fixture 后再扩展列名，禁止静默猜测。

### 独立审查与修复

- Standards reviewer：修复 Moli 缺失/不可执行时 `OSError` 逃逸，现返回 `query_failed / fetch_unavailable`。
- Spec reviewer：包装解析已锚定「包装信息 → 商品件重尺」父子标题，其他同名小节不再提供证据。
- Spec reviewer：多个 SKU 表不再只保留第一张；混卖其他列名未核实，保留为显式限制。
- 未采纳 reviewer 的可选抽象建议：单次调用的数据簇和两处证据字面量不构成必须重构的问题。

## Verification

- `python3 -m pytest -q`：`113 passed`。
- `python3 -m compileall -q .`：exit 0。
- `git diff --check`：exit 0。
- 项目无 `.agents/verification.json`、Makefile/Justfile verify target 或 pyproject gate：`NO_GATE`；上述命令是仓库既有回归实践，不冒充声明式门禁。
- `mutmut` 未安装：`ENV_MISSING`，突变加固未执行；未自动安装。
- 未执行真实 1688 请求、付费 API、外部写、生图或数据库迁移。

## Working Tree Cautions

- C6 文件本轮未提交、未 push：`offer_detail.py`、`tests/test_offer_detail.py`、`tests/fixtures/1688_offer_detail*.md`、正式设计状态及本 handoff。
- 工作区仍有白名单、数据库、类目 fixture、研究文档等前序改动；不要批量 `git add` 或提交。
- `main` 在本轮开始前领先 `origin/main` 3 个提交；本轮没有改写这些提交。

## Next Steps

1. 若需真实结构核验，另行授权一个 1688 offer 的 Moli 未登录只读抓取；登录墙/验证码即记录 `need_confirm`，不绕过。真实 Markdown 应固化为脱敏 fixture 并提升 `parser_version`。
2. 实施 C7：只在同一性通过的 top3–5 offer 中按满足起订量后的单件采购价选最低价 offer，再选规格匹配的最低价 SKU；搜索 top1 无特权，无匹配/冲突进入 `need_confirm`。
3. C7 固定 `offer_id + sku_id` 到详情快照，保存价格与规格匹配依据；非 `ok` 快照不得进入经济检查。
4. Run 接线时按候选记录失败/`need_confirm` 并继续，持久化原始详情快照、采集时间、解析版本、全部 SKU 与错误；不要混入旧词级 `sync()` 修复。
5. 如需满足突变门禁，先经用户确认安装 `mutmut`，再仅对 `offer_detail.py` 做增量突变；不得降低 ≥85% 的默认杀伤率目标。
