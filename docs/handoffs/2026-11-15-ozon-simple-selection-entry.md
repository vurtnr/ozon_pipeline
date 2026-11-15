# Handoff: Ozon 简单中文选品入口与任务生命周期

> 日期：2026-11-15
> 项目：`/Users/jiaoyumin/rust_workspace/ozon-pipeline`
> 状态：简单中文默认入口、后台选品到选源、失败续跑与结果页中文化已实现；仅本地 Mock/浏览器验收，真实端到端未执行。

## Current State

- 默认 `/` 进入 `/select`：中文大类单选 + 人民币售价 + 重量上限 + 候选数量；不再推荐复杂选品计划。首版默认 25–400 元、500g、20 个候选（1–50）。
- `selection_input.py`：9 个有中文证据且未禁售的一级类目映射到可售叶子；FreeExchangeRateApi `base=CNY` 每任务获取一次，拒绝无效、未来或超过两小时的汇率。
- `selection_runner.py`：`start_selection()`、`get_selection_status()`、`retry_selection()` 隐藏后台编排；执行 `SFP.run → approve → SA.run → sync_run`，不进入趋势、生图或上架。
- 启动有重复防护；状态落 `selection-status.json`。失败从原任务 artifact 续跑，不重复已完成阶段；`SystemExit` 和服务重启导致的遗留 running 都会变为可重试失败，不再无限轮询。
- `select_from_pool.py` 支持每任务价格/重量过滤与候选数量限制，并修复跨类目批次重复候选；旧调用默认行为不变。
- `sourcing_agent.py` 新增 `run(run_id)` 公共入口，Web 不再修改全局 `sys.argv`。
- `run_view.py` 只展示中文业务信息；内部状态码、字段名、版本号、原始 JSON 不显示。选品主流程使用简化中文顶栏，数据提醒折叠，失败文案去重。
- `PRODUCT.md`、`GLOSSARY.md`、`docs/research/ozon-simple-selection-input.md` 和正式规划已记录本轮用户决定。

## 本轮确认边界

- `[user-decided]` 售价使用人民币，汇率来自用户指定的 FreeExchangeRateApi；界面不展示换算过程。
- `[user-decided]` 只开放有中文证据的类目，不伪造完整中文树；缺可靠规格时显示“需要补充规格”，不从标题猜测。
- `[user-decided]` 点击后只自动执行到选源；付费趋势、生图、上架和 on_sale 仍需明确确认。
- `[user-decided]` 后台执行、防重复启动、刷新恢复、失败中文提示并续跑；部分候选失败不阻塞其他候选。
- 未修改旧词级 `sync()`，未执行真实 Seerfar/1688 选品、生图或外部写。

## Review & Verification

- Standards/Spec 独立审查完成；P1 `SystemExit` 卡死及服务重启遗留 running 已修复并补回归测试。
- UI 独立审查完成；按钮字体、重复失败提示、零值和未知评分项问题已修复。专用 finish reviewer 不存在，已披露式替换为全新通用 reviewer。
- 桌面/移动/结果三份截图位于 `.impeccable/review/`；浏览器验证 3 候选、三态、移动单列、无横向溢出、无可见内部术语。
- 发现并修复跨类目批次重复候选，回归测试覆盖 51 个叶子两批返回同一商品。
- `python3 -m pytest -q`：`165 passed`；`python3 -m compileall -q .` 与 `git diff --check`：exit 0。
- 项目无声明式统一 gate：`NO_GATE`；`mutmut` 未安装：`ENV_MISSING`，未自动安装、未做突变加固。

## Working Tree Cautions

- 本切片文件与文档需单独提交；`.impeccable/` 截图不提交。
- 工作区仍有 `.DS_Store`、`build_whitelist.py`、`selection_policy.py`、白名单、数据库及其他前序改动；禁止批量 `git add`。
- 临时 HTTP 服务与浏览器任务已关闭，未使用真实凭证或真实选品额度。

## Next Steps

1. 若需真实人工验收，单独授权一个小类目/小候选上限的只读市场数据与 1688 流程；真实付费趋势、生图和上架不在其内。
2. 真实运行前确认当前机器已有 Ozon 规格可靠来源；否则结果按设计显示“需要补充规格”，不能宣称全部自动选源成功。
3. Slice D/E 仍未实施；不得把中文结果页“确认后继续”当作已完成趋势、经济检查或生图交接。
4. 后续用真实类目 Run 数据再优化按类目默认值，不把首版全局默认值称为已训练偏好。
