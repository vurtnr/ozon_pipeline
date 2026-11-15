# Handoff: Ozon Slice C7 确定性自动选源

> 日期：2026-11-15
> 项目：`/Users/jiaoyumin/rust_workspace/ozon-pipeline`
> 状态：C7 本地 Mock 实现、独立审查与完整回归已完成；Run 接线和真实端到端验收未实施。

## Current State

### 实现与公共 seam

- 新增 `source_selection.py`：`select_source(ozon_specs, offers) -> SourceSelectionResult`。
- 仅对同一性 `passed` 的 offer 比较正数单件价；`quantityBegin` 必须是正整数，单价不乘 MOQ。
- 任一通过同一性的 offer URL、价格或 MOQ 不可比较，整候选返回 `need_confirm`，不忽略潜在更低价。
- 先按 `(price, offer_id)` 选唯一 offer，只调用一次 C6 `load_offer_detail`；同价不依赖搜索顺序，top1 无特权。
- `ozon_specs` 与 SKU `sku_specs` 采用相同键集合、逐项相等的严格匹配，仅 trim/casefold；不翻译、不猜单位或同义词、不从标题提取。
- 匹配 SKU 按 `(purchase_price, sku_id)` 选择；重复 SKU ID、归一化规格冲突或匹配 SKU 价格非法均返回 `need_confirm`。
- 成功结果包含 `offer_id + sku_id`、完整详情快照、offer 单价、MOQ、匹配规格和 SKU 采购价证据。
- 无 offer/全部 rejected → `no_source`；只有 review/缺失同一性 → `need_confirm`。胜出 offer 详情非 ok、无匹配或冲突时不改选次低 offer。
- 未接入 Run、数据库、run_view、趋势、经济检查或生图。

### 本轮确认边界

- `[user-decided]` `ozon_specs` 由调用方显式提供；现有 Ozon 标题和 Seerfar 指标不得用于猜测规格。
- `[user-decided]` offer `price` 视为满足 MOQ 后的单件价，不乘 MOQ；区间/缺失/非法值不可比较。
- `[user-decided]` offer 同价按 `offer_id`、SKU 同价按 `sku_id`；规格采用严格键集合与值匹配。
- `[user-decided]` 胜出 offer 无匹配或冲突时不降级次低 offer。
- `[agent-suggested]` C7 保留与 C6 相同的少量 offer URL 校验代码；不新增公开 `parse_offer_id`，以免违反 C6“只暴露 load_offer_detail”的接口约束。若未来 URL 规则变化，两处必须同步回归。

### 独立审查与修复

- Standards：补 `offers` 非列表/非字典元素校验，返回 `need_confirm / invalid_offers`，不再抛 AttributeError/TypeError。
- Spec：SKU 侧归一化键冲突现在明确返回 `sku_conflict`，不会被其他正常 SKU 掩盖。
- Spec：不可比较 offer 测试同时覆盖其价格低于和高于有效 offer 的情况。
- 可选的数据簇与数值格式化抽象未实施，保持最小改动。

## Verification

- `python3 -m pytest tests/test_source_selection.py -q`：`28 passed`。
- `python3 -m pytest -q`：`141 passed`。
- `python3 -m compileall -q .`：exit 0。
- `git diff --check`：exit 0。
- 项目仍无声明式统一 gate：`NO_GATE`；以上是仓库回归实践。
- `mutmut` 仍未安装：`ENV_MISSING`，未执行 C6/C7 增量突变，未自动安装。
- 所有详情抓取均 Mock；未执行真实 1688、付费趋势、外部写或生图。

## Working Tree Cautions

- C6/C7 本轮文件均未提交、未 push；正式设计状态已更新为 C1–C7（仅本地 fixture/Mock 验收）。
- 工作区存在白名单、数据库、类目 fixture、研究文档等前序改动，不要批量暂存或提交。
- 当前 Run 的候选契约没有可靠 `ozon_specs` 来源；不能把 C7 Module 测试通过宣称为真实 Run 自动选源已打通。

## Next Steps

1. Run 接线前明确 Ozon 规格来源与键值映射；无法可靠取得时按候选记录 `need_confirm`，不得从标题猜测或放宽为部分匹配。
2. 将 C7 结果按 `run_id + ozon_id` 持久化，关联完整详情快照与 `offer_id + sku_id`；失败/`need_confirm` 跳过该候选并继续 Run。
3. 接续 Slice D：真实趋势复查、使用已选 SKU 采购价与校验包装数据的经济检查、商品必要参数预填及用户生图前确认；未确认不得消耗生图资源。
4. 真实 1688 结构验证需单独授权一次未登录只读抓取；登录墙/验证码不绕过。真实 Markdown 脱敏固化后再更新 C6 parser fixture/version。
5. 如需突变门禁，经用户确认安装 `mutmut` 后仅对 C6/C7 新 Module 增量执行，默认杀伤率目标 ≥85%。
