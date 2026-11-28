# Research: ozon-pipeline 下一步优先级只读事实核查

核查日期：2026-11-14（全部只读：文件读取 + SQLite 二进制页扫描，未执行 SQL、未调任何 API、未改业务代码）

## Summary
价值链路上最近的断点：**100 条品级候选卡在 state=scored，sourcing_agent.py 仍硬编码读全局 `data/image-search-tasks-*.json` 最新文件（:307），未接 run 目录**；且接通后还缺第二断点——品级产品无任何代码能把 sourcing 结果推进 scored→sourced（sync_to_db 只吃词级格式，且把 trend/econ 两道闸「假跳过」直接放行）。下游 imaging/review/listing 三个 worker 已就绪且按 pid/DB 驱动，与旧词级流程解耦；trend 复查可用 Seerfar monthlySalesTrend（CREDITS 已含 1积分/SKU），econ 闸可直接用 pricing.calc（纯本地函数）。

## Findings

**1. sourcing_agent.py 输入契约与硬编码**
- **Claim:** main() 批量模式读取 `data/image-search-tasks-*.json`，`sorted(glob)[-1]` 取全局最新（无文件直接 IndexError）；任务条目字段为 `{query, queryCn, imageUrl, ozonId}`；按 query 去重只测每词第一张图；输出写全局 `data/sourcing-YYYYMMDD.json`（数组，元素含 `{query, ozonId, ozonImage, ok, mode/status, suppliers[], raw_count}`）。
- **Sources:** sourcing_agent.py:307-312（glob+去重）、:321-331（字段消费）、:332-334（输出路径）。
- **Support:** direct evidence。**Confidence:** high。

**2. 改为消费 run 目录只需改 2 处 I/O，核心算法已解耦**
- **Claim:** `data/runs/<run_id>/sourcing-approved.json` 已存在且格式为 `[{query, imageUrl, ozonId}]`（select_from_pool.py approve() 写出，select_from_pool.py:160-165；实际文件 data/runs/run-20261114-101626/sourcing-approved.json 共 100 条任务）。搜索算法层（pick_suppliers / search_one / search_text / search_vl / identity_gate / vl_describe）全部以 `(image, tmp, query_cn)` 字符串为入参，与数据源无关；唯一耦合点是 main() 的文件 I/O。最小改动：① :307 改为指向 `DATA/"runs"/<run_id>/"sourcing-approved.json"`（加 `--run` 参数）；② :332 输出改写回 run 目录（如 `tasks_file.parent / "sourcing.json"`）。默认 `--vl` 模式不需要 queryCn（vl_describe 从图片生成采购关键词，sourcing_agent.py:250-253），可直接跑。
- **Caveat（researcher inference）:** sourcing-approved.json 没有 queryCn 字段，`--text`/`--auto` 的文字搜降级路径会缺输入；query 去重键变成商品 title，重名 title 会互相挤掉。
- **Sources:** select_from_pool.py:11-12（docstring「下游 sourcing_agent 吃 {query,imageUrl,ozonId}」）、:160-165；sourcing_agent.py:225-290、:297-336。
- **Support:** direct evidence + inference（改动行数）。**Confidence:** high。

**3. trend/econ 闸现状：sync_to_db 是「假跳过」（放行未核验）**
- **Claim:** sync_to_db.py 在有 sourcing 结果时依次 `to("checked", "sync 跳过：trend worker 未实现（任务3）")`、`to("profitable", "sync 跳过：econ worker 未实现（任务4）")`——不是停在闸前，而是**不做检查直接推进**到 checked/profitable，只在 events 记备注。另注意 sync_to_db 只吃词级 `data/candidates-*.json`（要求 `candidates[].query + topProducts[0].ozonId + searchVolume 等六维字段`），与 run 目录 candidates.json 格式不兼容——**品级 run 的 100 条产品根本不经过 sync_to_db**，它们也没有任何 scored→sourced 的推进通道。
- **Sources:** sync_to_db.py:176-183（两道闸假跳过）、:14 与 :44-51（candidates-*.json / sourcing-*.json 全局 glob、:48-51 topProducts/六维字段解构）；select_from_pool.py:104-119（run 目录 candidates.json 结构，无 topProducts/六维字段）。
- **Support:** direct evidence。**Confidence:** high。

**4. pricing.calc 可直接用作 econ 闸内核；缺口是 category_id 来源**
- **Claim:** `pricing.calc(purchase_cny, weight_g, category_id, rate_cnyrub=…)` 是纯本地函数（无 API/Key），依赖本地费率库 data/ozon-commission.json、data/ozon-logistics.json（均 fetched_at 2026-11-11，数据新鲜），含佣金三档迭代与尺寸档，输出售价/划线价/逐项费用/利润。品级产品在 sourced 阶段已有 purchase（metrics.sourcing.price_cny）和 weight（metrics.selection.weight）；**缺口是 commission cate_id**：现行唯一来源是 spec `_meta.categoryId`（content_agent 产出、经 OC.parse_category_ids 解析，review_server api_price 用之），而 spec 在 imaging 之后才有——pre-imaging 的 econ 闸要么先做「cnTitlePath→Ozon 类目」映射，要么按佣金档假设（三档费率差最多约 6 个点，pricing.py docstring）。
- **Sources:** pricing.py:23-31（logistics_class）、:36-43（commission_tiers）、:61-110（calc）；data/ozon-commission.json:1-5、data/ozon-logistics.json:1-5；review_server.py:752-768（/api/price 现行调用方式，cate_id 来自 spec）。
- **Support:** direct evidence + inference（缺口推演）。**Confidence:** high。

**5. 趋势复查替代：Seerfar monthlySalesTrend 已在 CREDITS，1积分/SKU**
- **Claim:** trend_check.py / nexscope_client.py 已删除（读取均 ENOENT 验证）。seerfar_client.CREDITS 含 `"/open-api/product/monthlySalesTrend/ozon": 1`（:29），日熔断 330 积分（:31）、Run 硬上限 10 次调用（:32），通用 `call()`、免费对账 `quota()`、24h 缓存、业务失败照扣 1 分禁止重试等机制齐备；但目前只有 product_report 封装（:130-132），**monthlySalesTrend 还没有 wrapper 和闸逻辑**。注意 Run 上限按「调用次数」计（10 次），一次调用能带多少 SKU 未验证（body 格式缺一手证据）。
- **Sources:** seerfar_client.py:24-32（CREDITS/上限）、:111-117（call）、:121-132（quota/product_report）、:1-11（计费规则 docstring）。
- **Support:** direct evidence（积分价与机制）；missing（单次调用可含 SKU 数）。**Confidence:** high（已证实部分）。

**6. pipeline.db 现状（无 SQL 执行工具，只读页扫描 + run 佐证）**
- **Claim:** 本子代理无 shell/执行工具，无法跑 `sqlite3`，改用只读二进制页扫描 + run 产物交叉验证：
  - **scored = 100**（run-20261114-101626 服装批次）：shortlist.md:3「候选 100 条」；sourcing-approved.json 100 条任务；DB 页内直接可见该批 products 行 `state='scored'`、metrics 含 `"run_id": "run-20261114-101626"`、created 2026-11-14T10:16:32；events 成对出现 `approve 入库 run=…`（→discovered）与 `品级选品确认`（discovered→scored），为一段连续 pid 批次。批内**没有任何一行越过 scored**（无 sourcing/spec/assets 字段）。
  - **词级遗留小批（≈20-30 行，id ≲35）**：queries 为 дозатор/органайзер/коврик/вешалка 系列；reviews 表可见 #21 approve（2026-11-11T21:47:51）、#22 regenerate/图片质量（2026-11-11T18:17:20）→ 至少存在 1 行 approved、1 行 imaging 系状态；#21 是否已被 listing_worker 推到 listed（成功会写 metrics.ozon_product_id）未在页扫描中确认。
  - **imaging / review_pending / approved / listed 合计个位数量级，全部属词级遗留**；品级 100 条 100% 停在 scored。
  - 精确复核（后续任何有 shell 的会话一条只读 SQL）：`SELECT state, COUNT(*) FROM products GROUP BY state;`
- **Sources:** data/runs/run-20261114-101626/shortlist.md:3；data/runs/run-20261114-101626/sourcing-approved.json（503 行 = 100×5+3）；data/pipeline.db 二进制页（products scored 行、events 批次、reviews 两行）；select_from_pool.py:133-165（approve 入库逻辑：逐条 discovered→scored）。
- **Support:** direct evidence（页内明文）+ interpretation（总数由产物行数推证）；精确分布待 SQL。**Confidence:** high（scored=100 结构）/ medium（词级遗留精确计数）。

**7. 下游三件套就绪度：listing_worker / review_server / image_worker 均与词级流程解耦**
- **listing_worker.py：就绪。** 按 `--pid` 从 DB 取行，要求 state∈{approved, listed}（:104-106）+ metrics.spec_path + listing_edits（LE.get_edits）+ assets_dir slot 图；组 /v3/product/import payload → OSS 传图 → 轮询 → 落 ozon_product_id 并置 listed（:121-130）。offer_id=ozp-{pid} 幂等。无 query 级耦合。依赖 config 的 OSS 凭证与 ozon_client。
- **review_server.py：就绪。** 审队列直接查 `state='review_pending'`（:569-571），三动作走 P.record_review→approve→approved / regenerate→imaging / kill→dead（pipeline.py:201-215）；编辑器 /api/price 实时调 pricing.calc（:752-768）。UI 中「趋势/单位经济」两行是「⚠ 未实现」占位（:615-617），「利润为正」tag 仅展示人工判断（:610-611 注释自认「闸未实现」）。无词级耦合。
- **image_worker.py：就绪（按件）。** 消费 `--spec <spec.json> --image <1688图> --out-dir`，逐 slot 出图（$0.033/张），与 query 流程无关。
- **真正的上游缺口（researcher inference）：** 品级链路缺「spec 生成 worker」。content_agent.py 是手工 CLI（--query/--title1688/--category-id，content_agent.py:15-18），品级候选的 cnTitlePath（中文）→ Ozon categoryId 映射未自动化，spec 也不消费 DB 状态——即 imaging/review/listing 随时可接，但 feeding 它们的 spec/资产产线对品级产品不存在。
- **Support:** direct evidence（代码路径）+ inference（缺口综合）。**Confidence:** high。

## Contradictions
- 「trend/econ worker 明示跳过」的说法与代码不符：sync_to_db 不是停在闸前等实现，而是**带备注直接放行**到 checked/profitable（sync_to_db.py:179-180）。对词级遗留数据意味着这两道闸形同虚设——决策时应按「闸缺失且已污染下游状态」对待，而非「闸待建」。
- 其余未发现矛盾。

## Missing evidence
- products 表精确 state 分布（含词级行数、#21 是否 listed）：无 SQL 执行工具，未能给出精确数字；已给复核 SQL。
- monthlySalesTrend 单次调用可携带的 SKU 数 / body 格式：无一手文档在库，1积分/SKU 的批次效率未验证。
- OSS/Ozon seller 凭证是否配置可用（config.py 未读，避免触碰 key）：listing_worker 实跑前提，未验证。
- 1688 skill（vendor/1688-product-find）OAuth keyring 是否就绪：sourcing 实跑前提，未验证。

## Sources
- Kept:
  - sourcing_agent.py（:297-336 main I/O；:31-120 算法层）— 断点 1 的全部证据
  - select_from_pool.py（:89-165 run/approve 落盘契约）— sourcing-approved.json 格式与 scored 入库路径
  - sync_to_db.py（:44-51, :169-183）— 闸「假跳过」与词级格式耦合
  - pricing.py + data/ozon-commission.json + data/ozon-logistics.json — econ 闸内核可用性
  - seerfar_client.py（:24-32, :111-132）— trend 复查替代与积分账
  - pipeline.py（:26-42 TRANSITIONS；:201-215 record_review）— 状态机与审核流转
  - listing_worker.py / review_server.py / image_worker.py / content_agent.py — 下游就绪度
  - data/runs/run-20261114-101626/{shortlist.md, sourcing-approved.json}、data/pipeline.db（只读页扫描）— DB 现状
- Rejected/deprioritized: 无外部网页源（本任务为纯本地代码核查，web_search 不适用）。

## Next steps
1. 最小接线：sourcing_agent.py 加 `--run <run_id>`（:307 输入、:332 输出两处），对 run-20261114-101626 跑 3-5 条验证（默认 --vl 模式，不依赖 queryCn）。
2. 补「scored→sourced」推进器：读 run 目录 sourcing.json，按 ozonId 匹配 products 写 metrics.sourcing 并 advance（sync_to_db 的词级逻辑不可复用）。
3. econ 闸先用 pricing.calc + 佣金档假设（或先做 cnTitlePath→categoryId 映射）跑通一版；trend 闸补 monthlySalesTrend wrapper（先验证单次调用可带 SKU 数）。
4. 有 shell 时跑只读 SQL 精确核对 state 分布（见 Finding 6）。
