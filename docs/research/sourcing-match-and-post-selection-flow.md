# 1688 货源匹配链路与选品后流程调查

- **日期**：2026-11-15（只读调查，未改任何代码/数据）
- **2026-11-15 更新**：top-1 契约已实现并通过审查（193 测试全绿），见文末「top-1 实现记录」。**下文 A 节为改动前调查快照**，与现状不符处（IDENTITY_PASS_TARGET、销量序对拍、展示含被拒候选）以实现记录为准。
- **2026-11-20 更新**：下方早期调查不是现行操作说明。选品任务的图搜现改为 Seerfar 原图与视觉识别文字联合查询，并在结果页提供单品“重新图搜”；现行行为见下节。
- **目的**：为两个决定提供事实依据——①每个 Ozon 商品只保留相似度最高 1 个 1688 候选、未入候选不展示；②选品结果出来之后的下一步操作是什么。
- **标注体系**：🟢 代码已实现｜🔵 仅文档规划｜🟡 部分实现

## 当前操作：错误货源重新图搜（2026-11-20）

- 在选品结果页，尚未生图的商品可点击“货源不对？重新图搜”，明确确认后才调用视觉模型与 1688；浏览、刷新和状态轮询不发起外部搜索。
- 首次找货与单品重搜共用 `sourcing_agent.search_trace`：以 Seerfar 原商品图识别中文商品说明，将说明与采购关键词经 CLI `image_search --query` 传入同一个网关请求的 `query`，图片仍使用该原图的本地化编码。识别失败或说明为空时失败，不悄悄退回纯图搜；仍保留全量候选和图文请求轨迹，不重新引入逐候选同一性闸或文字搜索降级。
- 重搜成功仅替换本商品的 `sourcing.json`、`source-selection.json` 条目，其他商品不变；清除旧选定货源，商品回到待选择货源，运营重新点选后才可继续生图。没有合格候选时仍可再次重搜，不自动沿用错误货源。
- 重搜失败保留原候选和选定货源，页面显示可重试诊断；执行中禁止同品重复图搜、选源和生图。刷新恢复进度，服务重启后显示中断，不自动调用模型或续搜；已进入生图、审核或上架的商品不能从此入口改源。
- 接口：明确确认的 `POST /api/products/{pid}/source-search`（`X-Review-Action: source-search`、`confirm=search`），只读本地进度的 `GET` 同路径。状态存于 `metrics_json.source_search`；成功重选复用现有 `source-choice` 入口。图文检索不保证同款，仍需运营核对候选主图与实际货源。
- 本次验收：图文请求、重搜生命周期与生图互斥 36 项，结果页与选源契约 34 项通过；最终复核另补 3 个并发回归，覆盖旧生图批次执行中/结束后仍发现新重选商品，以及上轮线程注销前禁止再次重搜（受影响的重搜/结果页共 41 项通过）。使用真实工作台、线程、SQLite 和任务文件副本，仅替换视觉模型/1688 网络出口，浏览器验证确认取消零调用、同品防重复、刷新恢复、成功后重新选源、再次失败保留选择及下一批生图入口。1440/390/722 宽截图无横向溢出；未向真实模型/1688 发起验收请求，未改真实商品选源。检索质量仍需在运营主动确认的真实重搜中核对。

---

## A. 1688 货源匹配链路

### A1. similarity_score 的来源与阈值

- 🟢 所有搜索都走 `vendor/1688-product-find/cli.py` skill（`sourcing_agent.py:31` `SKILL = ROOT / "vendor/1688-product-find/cli.py"`），skill 返回字段含 `similarity_score`（文档原文 `pipeline.html:149`）。
- 🟢 图搜 `search_one()`：`image_search -l 10 -s sold_desc`（`sourcing_agent.py:97`），返回相似度分。
- 🟢 文字搜警告（`sourcing_agent.py:217-218` 原文）：
  > `# 文字搜的 similarity_score 是文本匹配分，可能 <0.80，不能套图搜阈值`
  > `# 改用宽松阈值：销量>=30 即保留，sim 仅作展示`
  即文字搜路径完全不按 sim 筛（`sourcing_agent.py:219-229`），只按销量闸。
- 🟢 混合搜 `search_vl()`（`sourcing_agent.py:318-365`，默认模式）：qwen-vl 识别 → 关键词注入图搜，三级阈值注释（`sourcing_agent.py:320-325`）：
  > `sim≥0.90 直接过（auto）/ 0.80–0.90 进人工确认（review）/ <0.80 降级文字搜（text）`
- 🟢 阈值**硬编码在 sourcing_agent.py 头部常量，不在 config.py**（`sourcing_agent.py:47-52`）：
  ```python
  MIN_SALES = 30; SIM_AUTO = 0.90; SIM_REVIEW = 0.80
  TOP_KEEP = 5; IDENTITY_PASS_TARGET = 3
  ```
  config.py 只导出 `BAILIAN_API_KEY/BAILIAN_BASE_URL`（`sourcing_agent.py:28`）。

### A2. 候选产生：排序、截断、同一性闸

- 🟢 `pick_suppliers()`（`sourcing_agent.py:98-116`）：过滤 `sold_count >= MIN_SALES(30)` 且 `similarity_score >= min_sim(默认 SIM_REVIEW=0.80)`，**按销量降序**排，`good[:TOP_KEEP]` 截 5 个（`sourcing_agent.py:106-115`）。
- 🟢 同一性闸 `identity_gate()`（`sourcing_agent.py:331-352`）：**按销量序最多对拍 max_checks=5 个，通过 IDENTITY_PASS_TARGET=3 个即停**（docstring 原文 `sourcing_agent.py:331`："按销量序对拍，最多查 max_checks 个，通过 IDENTITY_PASS_TARGET 个即停"）。
  - 输入：Ozon 主图 + 每个候选的 1688 `imageUrl` + 双方标题/描述；输出：`kept`（通过列表）+ `audit`（每个候选附 `identity_status: passed/rejected/missing_image`，`sourcing_agent.py:340-351`）。
  - VL 判定 `vl_same_product()`（`sourcing_agent.py:144-176`，qwen3-vl-plus），异常按不通过（:175-176）。
  - 文字搜路径先 `kept[:TOP_KEEP*2]`（多留候选给闸淘汰，`sourcing_agent.py:232`），闸后再 `[:TOP_KEEP]`（:236）。
  - 混合搜路径：`pick_suppliers` → `identity_gate` → 闸后取 `kept[0]["similarity"]` 判 auto/review/降级（`sourcing_agent.py:366-380`）。
- 🟡 闸后结果不是按 sim 排序，而是"销量序中被 VL 认可的前 3 个"——即最终 suppliers 列表顺序是销量序，非相似度序。

### A3. 匹配结果写入哪些文件

- 🟢 `sourcing.json`（run 目录，`sourcing_agent.py:432-434`）：数组，每个 Ozon 商品一项，含 `suppliers`（最多 5 个）+ `offer_checks`（闸审计明细）+ `status/mode/vl_keyword` 等。**结构上每个 Ozon 商品对应最多 5 个 1688 候选**（TOP_KEEP=5）。
- 🟢 `source-selection.json`（由 `sync_to_db.sync_run()` 生成，`sync_to_db.py:66-79`）：每个 ozonId 一项，调用 `source_selection.select_source()` 在**identity_status=="passed" 的候选**中选最低价 offer（`source_selection.py:51-60`），只存胜出 1 个 offer+sku（`source_selection.py:100-121`）。不可变快照，重跑复用（`sync_to_db.py:52-54`；handoff 文档 `docs/handoffs/2026-11-15-ozon-c7-run-wiring.md:12`）。
- 🟢 `selection-input.json`：选品表单参数（`selection_runner.py:162-164`），与货源无关。
- 注意：没有 `candidates-1688.json` 之类的文件；`candidates.json` 是 Ozon 选品候选（`select_from_pool.py:150`），不是 1688 货源。

### A4. run_view.py 展示什么

- 🟢 `/run/<run_id>` 路由（`review_server.py:914-917` → `run_detail` :837-844 → `run_view.render_run`）。
- 🟢 `render_run()`（`run_view.py:247-280`）读三个文件：`candidates.json`（Ozon 候选卡）、`sourcing.json`（按 ozonId 映射）、`source-selection.json`（按 ozonId 映射）。
- 🟢 货源展示 `_sourcing()`（`run_view.py:162-174`）：`offers = (sourcing.get("offer_checks") or sourcing.get("suppliers") or [])[:5]`，标题硬编码"1688 货源（最多展示 5 个）"。**优先展示 offer_checks（闸审计），即包含被拒/未通过一致性的候选**——每张卡上标 `identity_status`（`_offer()` :106-107，`IDENTITY_LABELS` :51）。**没有 offer_checks 时回退展示 suppliers（=通过闸的候选）**。
- 🟢 每个候选上标"已选中/未选中/需要人工确认/尚未匹配货源"（`_offer()` :112-118，比对 `selection.offer_url`）。
- 🟢 另有"未进入候选的商品"区（`render_run` :270-280，`_rejected_card` :240-245）——那是 Ozon 选品淘汰品，与 1688 无关。
- **top-1 改动会触碰**：`sourcing_agent.py` 的 `TOP_KEEP`(:52)、`IDENTITY_PASS_TARGET`(:53)、`pick_suppliers`(:98-116 截断)、`identity_gate`(:331-352)、`search_text`(:232,236)、`search_vl`(:366-386)；下游 `sync_to_db.sync_run()`(:52-97，select_source 只依赖 passed 候选，改成 1 个后 min 逻辑仍成立) 与 `run_view._sourcing()`(:162-174，`[:5]` 截断与标题) / `run_view._offer()`(:97-128)。

---

## B. 选品之后的流程

### B1. source-selection.json 产出后，代码里实际的下一步

- 🟢 `selection_runner._execute()`（`selection_runner.py:119-140`）串联：`SFP.run`（candidates.json）→ `SFP.approve`（sourcing-approved.json）→ `SA.run`（sourcing.json 找货）→ `OS.ensure_specs`（ozon-specs.json）→ `SYNC.sync_run(run_id)` → 状态 succeeded（:139 "选品完成"）。
- 🟢 `sync_run()`（`sync_to_db.py:47-97`）：生成 source-selection.json 后，只把 `status=="selected"` 的商品在 DB 中从 scored 推进到 **sourced**，并把 offer/sku 价格、matched_specs 写进 `metrics_json.sourcing`（:83-96）。**注释原文**（`sync_to_db.py:47`）："品级 Run 的自动选源与入库；只推进 selected，不越过后续闸门。"
- 🟢 **`need_confirm` 之后没有代码化的人工确认入口**：run_view 只展示"需要人工确认/需要补充规格"文案（`run_view.py:177-183` `_stage()`、`_offer` :117）；review_server 的 `/edit`"编辑即人工确认"（`review_server.py:188`）清的是**listing 内容闸的 need_confirm**（listing_edits，`api_edit` :819-835），不是选源 need_confirm。选源失败品只能停在 sourced 之前，无确认→重选路由。
- 🟢 sourced 之后的推进只发生在词级 `sync()`（`sync_to_db.py:253-258`），且是**假跳过**（原文注释）：
  > `to("checked", "sync 跳过：trend worker 未实现（任务3）")`
  > `to("profitable", "sync 跳过：econ worker 未实现（任务4）")`
  有 assets_dir 就直接 `imaging → review_pending`（:257-258）。注意 `docs/research/ozon-next-step-priority.md:22` 指出品级 run 的商品不经过这段 sync()。

### B2. 完整设计流程逐段标注

状态机定义 `pipeline.py:27-46`：discovered→scored→sourced→checked→profitable→imaging→review_pending→approved→listed→syncing→winning→videoing→done。

| 段 | 状态 | 标注 | 证据 |
|---|---|---|---|
| 选品+找货+自动选源 | discovered→sourced | 🟢 已实现 | `selection_runner._execute` :119-140；`sync_run` :47-97 |
| 趋势核验 | sourced→checked | 🔴 闸未实现，直接跳过 | `sync_to_db.py:256` |
| 单位经济/定价闸 | checked→profitable | 🔴 闸未实现，直接跳过（定价有计算器但非闸） | `sync_to_db.py:255`；`review_server.py:202` 定价计算器、`/api/price` :799 |
| 生图 | profitable→imaging | 🟡 部分实现：image_worker 出套图，但状态推进靠 sync 检测 assets_dir | `image_worker.generate_slots` :192；`sync_to_db.py:257` |
| 图审（人工） | imaging→review_pending→approved | 🟢 已实现 | `/review` 路由 :889-899；`/action` POST :965-990 过/打回/毙品；`review()` :566 |
| listing 生成+上架 | approved→listed | 🟢 已实现（CLI 手动触发） | `listing_worker.py:2` "approved → listed，最小上架链路"；`list_product` :88-129，需 approved 状态（:94-95） |
| 数据回传/爆款/视频 | listed→…→done | 🔵 仅文档规划 | `pipeline.py:38-43` 状态定义存在，无 worker |

🔵 文档目标（ROADMAP.md:27 原文）："最终目标：一条命令从候选词跑出'已上架商品卡'，全程只有图审一次人工。" 人工两处（ROADMAP.md:6）："图审（上架前）、视频审（上架后，仅爆款）"。PRODUCT.md:31："点击'开始选品'只自动执行到候选商品、评分、1688 找货与选源结果"。

### B3. review_server.py 与选品后续相关的人工入口

- `/select` + POST `/api/selection-runs`（`review_server.py:860-862, 932-953`）：启动选品任务；`…/retry` 重试失败任务（`retry_selection` `selection_runner.py:174+`，不重复付费）。
- `/runs`、`/runs/<id>/log`、`/run/<id>`（:863-871, 914-917）：Run 只读结果页/日志。
- `/api/selection-runs/<id>`（:902-913）：轮询任务状态（selection_view 用）。
- `/board`（:465-487 `board()`）：流水线看板，全状态列。
- `/review`（:889-899）+ POST `/action`（:965-990）：图审过/打回 regenerate/毙品——上架前唯一人工闸。
- `/product/<pid>` trace（:918-919）：单品全链路。
- `/edit` POST（:978-981 → `api_edit` :819-835）：保存 listing 编辑并清 need_confirm（内容闸，非选源闸）。
- `/api/price` POST（:959-965 → `api_price` :799）+ `/slot7`（:955-974）：定价计算、尺寸图兜底。

### B 结论（"选品结果出来之后当前设计的下一步"）

代码事实：点"开始选品"后自动跑到 source-selection.json + scored→sourced 入库为止；need_confirm/no_source 品**没有任何代码化确认或重选入口**（只读展示）；sourced→imaging 之间的趋势/算账闸是假跳过；后续真正的人工动作是 **/review 图审**，然后**手动跑 listing_worker.py 上架**。文档层面（ROADMAP V1 任务 3/4）趋势与 econ worker 仍是规划缺口。

---

## top-1 实现记录（2026-11-15，已落地）

用户批准契约：每个 Ozon 商品只保留“过同一性闸者中相似度最高的 1 个”；展示层隐藏被拒候选（新旧 Run 都生效）；逻辑只影响新 Run（旧 sourcing.json 不重建，天然满足）。

- `identity_gate`（sourcing_agent.py）：按 similarity 降序（稳定排序，平局保持输入的销量序）取前 max_checks=5 个对拍，**第一个通过即 break 只保留 1 个**；常量 `IDENTITY_PASS_TARGET` 已删除。审计 offer_checks 只记录被对拍过的候选。
- `pick_suppliers` 内部 num() 提升为模块级 `_num()`，供闸排序键复用（兼容 "95%"/None 等输入）。
- `run_view._sourcing()`：offer_checks 非空时只渲染 `identity_status=="passed"`；为空/缺失回退 suppliers（旧数据/无闸路径）；标题改为“1688 货源”，保留 [:5] 截断。
- 测试：tests/test_identity_gate.py（top-1、相似度优先于销量）、tests/test_run_view.py（只展示 passed）、tests/test_candidate_trace.py（审计首个通过即停）；全量 193 passed。独立 reviewer 结论 OK with notes（唯一 P2 即本文档过时，已修正）。
- 未动：product trace 审计页仍展示完整对拍记录。run 页底部“未进入候选的商品”区（Ozon 选品淘汰品）已按用户要求整块隐藏（2026-11-15 第二次改动：删除 render_run 区块与 _rejected_card，candidates.json 中 rejected_candidates 数据仍保留，仅不展示）。
- 已知风险：文字搜路径原靠多候选对拍淘汰，top-1 后最高相似候选被拒即降级/无货源，no_source 率变化待真实新 Run 实测；`sync_to_db.py:163` 注释“sourcing 重跑 top1 会飘”提示 top1 不稳定性已被知悉。
