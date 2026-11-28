# Handoff: v1 规格闸废除 + 降级放行 + 审图编辑器规格参考（切片 1+2 完成）

> 日期：2026-11-16（状态截至当日上午：v1 切片 1+2 落地、两轴 review 处置完毕、197 测试全绿；**未 commit**）
> 项目：`/Users/jiaoyumin/rust_workspace/ozon-pipeline`
> 前序：`docs/handoffs/2026-11-16-ozon-top1-sourcing-and-specs-diagnosis.md`（handoff 06；其未失效决策继续有效）
> 工作区：handoff-06 前序未提交改动 + 本轮 v1 改动混合，**全部未 commit**。提交策略问题已抛给用户、**未答**（见 §4.1），下次会话必须先问再动手。

## 0. 一句话现状

规格自动校验闸全废、offer_detail 降为可选增强、过同一性闸即放行到审图、人工在复用 #editmodal 补规格（Seerfar characteristics 只读参考）已落地并验收；v1 端到端（切片 3 真实 Run → dry-run → 人工确认 → Ozon API 上架）未跑；commit 被策略问题阻塞。

## 1. 本轮确认决策（v1 契约，grilling 两轮 + 用户「按推荐」×2）

- `[user-decided]` **废除所有商品的规格自动校验**：select_source 不再以 ozon_specs/sku_specs 设闸或匹配；specs 仅透传 `selection_evidence.matched_specs` 作参考。A/B/C 匹配语义之争对 v1 失效。
- `[user-decided]` 放行闸 = **现有同一性闸不变**（VL 同品判定 + similarity + MIN_SALES=30，top-1）；不放松（Q6=A）。VL 误杀 5 品（sim≥0.99 被拒）另案抽查。
- `[user-decided]` offer_detail **降为可选增强**（Q7=A）：快照非 ok 不阻塞；sku/价格降级图搜列表级值（suppliers 现已携带 sku_id）；ok 时取最低有效采购价 SKU（sku_id 确定性 tie-break），无效价跳过，无有效 SKU 回退列表级。
- `[user-decided]` 人工补规格入口 = **审图环节复用 #editmodal**（不新建 modal）；Seerfar characteristics **只读参考展示**（name 中文 + sourceName 俄文 + value，null→红「缺值」），**不预填、不 LLM 翻译、不参与匹配**（Q8=A）。
- `[user-decided]` 「自定义规格」= 按 Ozon 类目属性自由填值（现有编辑器能力；API 只接受类目属性 id，任意键上不了架）；多变体留 v2（Q9）。
- `[user-decided]` v1 = UI 入口 + CLI 管道混合（content_agent/image_worker/advance 走 CLI）；上架强制 `listing_worker --dry-run` 预览 → 人工确认 → 真调用；首跑测试品；绝不自动上架（Q10 + 安全边界）。
- `[user-decided]` 旧 Run/旧快照不重建；run_view 对已废码的 ISSUE_MESSAGES 映射**保留**（旧 source-selection.json 仍含这些码）。
- 被本轮事实推翻的早期推荐（勿复活）：Q1「补规格后重跑 select_source 匹配」、Q2「scored 第三桶」、Q5「新建 modal」——规格闸废除后品走正常流到 review_pending，人工填的就是 listing_edits。
- `[agent-suggested]` **未答**：提交策略 A（先前序 handoff-06 改动单独 commit、再 v1 commit；交叠文件合并 commit + 双归属 message）/ B（只 v1 hunks，中间态不绿）/ C（切片 3 后一起）。推荐 A。
- `[agent-suggested]` 暂缓：Q4 查 doc.seerfar.cn 详情接口（新流程下 null 品不阻塞，不在 v1 关键路径）。

## 2. 代码落点（diff 为准，不重复实现）

- `source_selection.py`：六闸删除（missing_ozon_specs/ozon_spec_conflict/no_matching_sku/sku_conflict/sku_not_comparable/offer_detail_not_ready）；enrichment + 列表级 fallback；降级价溯源注释；normalize_specs 引用清理。
- `sourcing_agent.py`：两处 suppliers 映射（pick_suppliers / 文字搜 kept）加 `"sku_id": p.get("sku_id")`。
- `ozon_specs.py`：target 命中时 `entry["characteristics"]` 留原始值（含 null）；docstring 更新。
- `review_server.py`：`_specs_ref()` 读 run 目录 report；editor_data 返回 specs_ref（SELECT 加 ozon_id）；EDITOR_HTML `#ed_specs_ref` div；EDITOR_JS `renderSpecsRef()`（缺值 inline `var(--red)`）。
- `sync_to_db.py`：**零改动**（T3 测试证实空 matched_specs 与列表级锚点直接流过）。
- 文档：GLOSSARY「选源/需要补充规格」改写；PRODUCT.md:34 改新契约；workflow-plan 条目 9/10 与 :336 加「2026-11-16 取代」注记（历史决策不改写）。
- 测试：test_source_selection / test_sourcing_run / test_ozon_specs / test_selection_web 四文件；旧规格闸契约测试按新契约改写、删 2 个跨语言匹配测试（行为已废）、新增降级与 specs_ref 测试。**196→197 全绿**。

## 3. 稳定事实 / 坑（一个月后仍值得读）

- **UI 颜色断言用 computed style 裁决，别信截图观感**：本轮我误读截图以为「缺值」已红，reviewer 指出 `.req` 红规则仅 `.editbox .attr .req`（review_server.py:170），实测默认色；inline `var(--red)` 修复后实测 rgb(255,95,87)。
- `/review?pid=` 的详情区块（含 openEditor 按钮）**只为审图队列品渲染**；当前 DB **无任何 review_pending/imaging/approved/listed 品**（全 scored/dead）。空队列验收路径：/review 页 chrome 含 EDITOR_HTML/JS，`page.evaluate(openEditor(pid))` 可开任意品弹窗（editor_data 不校验 state）。
- review_server 不热重载；8080 已重启两次，日志持久化 `data/review-server-8080.log`（修复 handoff-06「nohup 日志重启即丢」坑）。**8091 端口有一个周六起的旧实例，未动**。
- 图搜列表级字段含 sku_id/price/title/image（vendor `_parse_product_item`）；offer_detail 剩余价值 = sku 级采购价 + 件重尺（件重尺编辑器本就人工填）。
- 1688 find.product 私有网关**是否扣费/配额未核实**（vendor 无计费字段）；跑量前控制台确认。VL 误杀 5 品未抽样；offer_detail_not_ready 根因未诊断（已不阻塞，但影响增强质量）。
- Seerfar characteristics 的 name 已中文、sourceName 俄文；null 品 value 全 null（上游缺值，翻译救不了）。
-  ego-browser task space「v1 specs-ref acceptance」可复用；截图在 /tmp（易失，验收证据以 computed style + 测试为准）。

## 4. 下一步（按优先级）

1. **先问提交策略**（§1 未答项）→ 按归属分批 commit（禁 bulk；交叠文件：source_selection 规格闸区域、测试改名处前后 hunk 交叠）。
2. **切片 3 端到端**：报成本清单另行批准（Seerfar 积分 + 1688 图搜/VL）→ 真实新 Run → 验证缺规格/坏详情品流到 review_pending → 弹窗真实 report 数据验收（ checklist 第 4 项）→ content_agent/image_worker/advance CLI → 审图补规格+approve → `listing_worker --pid <id> --dry-run` 核对 payload → 用户确认 → 真上架测试品拿 ozon_product_id。CLI 序列见 `docs/research/no-source-specs-and-next-step-wiring.md` C 节。
3. 另案：offer_detail 根因诊断（diagnosing-bugs，先离线重放）；VL 误杀 5 品人工抽查 1688 链接；1688 网关计费核实。
4. harden：对变更文件增量突变（本轮未做）。
5. v2 候选：多变体 payload、1688 自动建议层（弹窗按钮+人工确认）、全 UI 编排——均先 grilling。

## 5. 参考产物（不重复内容）

- `docs/research/specs-nonblocking-fallback-feasibility.md`：兜底链可行性与决策冲突分析
- `docs/research/v1-selection-to-listing-facts.md`：v1 全链路事实清单（状态机/弹窗/生图依赖/listing client/缺口）
- `docs/research/no-source-specs-and-next-step-wiring.md`、`sourcing-match-and-post-selection-flow.md`：根因与 CLI 序列
- 两轴 review 报告：会话 artifact（900e788d…/6f3a7a6b… reviewer_output.md）；处置结论已入 §2/§3，P1 均已修
- Obsidian：`Ozon Pipeline Handoffs Index`

## 6. Suggested skills

- `verify`：每次改动后全量 pytest（门禁 = 197 绿；项目无 typecheck/lint 配置）
- `diagnosing-bugs`：offer_detail 根因、切片 3 异常（先离线重放再猜）
- `tdd`：切片 3 接线修复、v2 切片（seam 先确认）
- `grilling`：v2 多变体/自动建议层边界
- `code-review`：切片 3 后两轴复审（干净上下文子 Agent）
- `harden`：测试全绿后对 source_selection/ozon_specs/review_server 增量突变
- `ego-browser`：UI 验收（颜色断言用 computed style）
- `obsidian-vault`：归档本 handoff
- `/handoff`（手动）：下次会话结束继续归档