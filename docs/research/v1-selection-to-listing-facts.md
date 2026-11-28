# v1 选品→图搜放行→审图补规格→API 上架：只读事实清单

> 日期：2026-11-16。只读侦察，零付费调用，未改任何代码。每条带 file:line；缺口标注「缺口」。
> 背景输入：docs/handoffs/2026-11-16-ozon-top1-sourcing-and-specs-diagnosis.md、docs/research/specs-nonblocking-fallback-feasibility.md。

## 1. 同一性闸与 1688 图搜

- 图搜调用链：`sourcing_agent.py:31` 指向 `vendor/1688-product-find/cli.py`；默认品级入口 `run()` → `_run_tasks(..., auto_fallback=False, use_raw=False)` → `search_vl()`（sourcing_agent.py:378-422, 407-421）。
- `search_vl`（sourcing_agent.py:308-356）：qwen3-vl-plus 识别图 → 中文关键词（`vl_describe` sourcing_agent.py:262-303）→ 直接调 skill 内部 `_http.search_products`（sourcing_agent.py:323-336，`sys.path` 注入 vendor scripts），`imgBase64 + query` 平层 JSON。
- vendor 端点：`gateway.1688.com` + `/api/alibaba.1688.find.product/1.0.0`（`vendor/1688-product-find/scripts/_http.py:25,176`），AK 走 OAuth 本地 keyring（SKILL.md metadata `primaryEnv: ALI_1688_AK`）。**是否扣积分/付费：缺口**——vendor 代码无 credit_log、无计费字段；docs/research/1688-vl-qps-limits.md 明确该私有 endpoint 配额官方未公开，需控制台核实。进程内 1 QPS 限速（sourcing_agent.py:39-53）。
- 返回字段映射（`_parse_product_item` _http.py:180-205）：`product_id/title/image_url/detail_url/similarity_score(=score)/price(currentPrice)/sku_id/sku_title/yx_index/quantity_begin/supplier(company)/sold_count(soldOut)` 等。无 offer_detail 内容，只有列表级字段。
- 相似度阈值：`SIM_AUTO=0.90 / SIM_REVIEW=0.80`（sourcing_agent.py:34-36）；`pick_suppliers` 还要 `MIN_SALES=30`（sourcing_agent.py:33, 82-99）。
- 同一性闸：`identity_gate`（sourcing_agent.py:167-191）相似度降序、最多对拍 5 个、首个 VL「是」即停（top-1 契约，handoff 2026-11-16 §1）。判定模型 qwen3-vl-plus，双图 + 双标题 + Ozon 描述，规则含「适用人群/尺码体系、袖长、核心功能或形态冲突必须否」；异常按不通过（sourcing_agent.py:128-165）。审计 `offer_checks` 只记录被对拍过的候选（sourcing_agent.py:186-189）。
- **上轮 Run（run-20261116-001019-357245）拒绝原因实证**：sourcing.json 逐品 offer_checks 显示高 sim 候选 `identity_status=rejected`，例如 ozonId 2069598413 sim=1.0 rejected、6022150967 sim=0.999 rejected、2140436967 sim=0.9996 rejected——即 VL 对拍答「否」，纯代码路径为 `vl_same_product` 返回 False → `checked["identity_status"]="rejected"`（sourcing_agent.py:179-184）。多个 auto 品也是 top-1 被拒、靠后续候选 passed 才放行。VL 误杀与否未抽样核实（缺口）。
- Seerfar Ozon 主图字段：`select_from_pool.py:157-158` 从 Seerfar `product_report` 候选拼 `{"query","imageUrl","ozonId"}` 写 image-search-tasks.json；imageUrl 最终源自 Seerfar records（`ir.ozone.ru` / `ir-20.ozone.ru` 多媒体 URL，run-20261116-001019-357245/image-search-tasks.json 实证）。下载在 `localize()`（sourcing_agent.py:60-84，主域失败回退 ir-20 镜像）。

## 2. select_source 去掉规格闸后剩什么

- 当前实现 `source_selection.py:55-121`：offers 校验（:57-58）→ identity-passed 过滤（:59-64，无通过者 no_source/need_confirm）→ **规格闸**：缺 ozon_specs → need_confirm "missing_ozon_specs"（:66-73）、sku_specs 全字典严格全等匹配（:100-101 `== expected`）。废除规格闸后剩余：identity-passed 检查 + offer 可比性（URL/单价/起订量 :75-81）+ 最低价胜出（:83-84）+ offer_detail 快照与 SKU 冲突检查（:86-97）+ 采购价可比（:113-117）→ 返回 selected。
- offer_detail 提供什么（offer_detail.py:15-26, 123-157, 251）：`skus[]{sku_id, sku_specs, purchase_price, package_weight_g, package_dimensions_mm}` + 件重尺（"包装信息→商品件重尺"段解析 :84-122）。抓取 = `moli fetch --dump markdown` HTML 抓取（:190-196），非官方 API；不扣 Seerfar 积分（docs/research/specs-nonblocking-fallback-feasibility.md §3）。当前 offer_detail_not_ready 卡过拿到规格的全部品，根因未诊断（handoff 2026-11-16 §4）。
- 下游消费 offer_detail/sourcing 数据：
  - `sync_run`（sync_to_db.py:65-117）只在 status=="selected" 时入库 metrics.sourcing（offer_id/sku_id/image_url/url/quantity_begin/matched_specs/sku_purchase_price_cny），推进 scored→sourced。**废除规格闸后 sync_run 的 selected-only 契约必须同步改**。
  - content_agent 的 `title1688` 来自 CLI 参数 `--title1688`（content_agent.py:187-190）并写入 spec `_meta.title1688`（content_agent.py:31, 83-85）——喂 title1688 是人/编排层的事，代码未自动取自 offer_detail；title 实际来源是 sourcing 供应商标题（sync() 词级路径 sync_to_db.py 曾用 sup 数据）。
  - image_worker 的参考图 = 1688 供应商主图 `--image`（image_worker.py:9-10, 347-352），对应 metrics.sourcing.image_url / sup.imageUrl；slot2 白底直接用供应商原图（image_worker.py:252-276）。
  - pricing.py 定价计算器是独立函数库（docs/research/sourcing-match-and-post-selection-flow.md:77；review_server.py:799 `/api/price`），输入含采购价/重量，靠人工在审核台触发，非闸。

## 3. listing 现状

- `listing_worker.py`（:9-142）在 approved 后：读 spec + listing_edits（:93-99）→ `build_item` 组 /v3/product/import payload（:32-63：尺寸 cm→mm、缺品牌注入 126745801「Нет бренда」、currency_code=CNY、vat="0"、images 首图=主图、offer_id=`ozp-{pid}` 幂等）→ 本地 slot 图传阿里云 OSS（:66-81）→ `OC._post("/v3/product/import")` 真实 API 调用 → 轮询 `/v1/product/import/info` → 落 ozon_product_id + state=listed（:101-139）。**「上架」是真 API 调用，不是生成文件/人工**。
- Ozon 商家端 client 存在：`ozon_client.py`（:13-25 `_post`，HEADERS 含 Client-Id/Api-Key，API=https://api-seller.ozon.ru；:27-39 parse_category_ids；:41-71 get_attributes 磁盘缓存 data/attr-cache/；:74-88 get_attr_values 字典值）。凭证在 `.env`（config.py:16-17 `OZON_CLIENT_ID/OZON_API_KEY`，.env 不进 git）。
- listing_edits 结构（listing_edit.py:26-46, 77-79；review_server.py:819-836）：`{ozon_title, description_ru, dimensions_cm{length,width,height}, weight_g, attributes[](标准类目属性 {id,complex_id,values}), pricing{price_cny,old_price_cny,...}}`，写回 spec JSON `listing_edits` 区块，保存即清 need_confirm（listing_edit.py:66-67）。
- 编辑入口：审核台 `/edit` POST（review_server.py:819-836），编辑器渲染类目属性 `attributes`（review_server.py:246,310,779）。**「人工补自定义规格键值」目前没有现成字段**——listing_edits.attributes 是 Ozon 官方属性（dictionary_value_id 约束，docs/research/ozon-listing-api.md §2），自由键值需新增（缺口/新功能）。

## 4. 中间态步骤链与最小步骤序列

- checked/profitable 的 econ/trend 闸**未实现**：sync_to_db 直接跳过（docs/research/sourcing-match-and-post-selection-flow.md:65-66, 76-77「🔴 闸未实现，直接跳过 sync_to_db.py:255-256」）。
- `pipeline.py cmd_advance`（:165-176）：校验 TRANSITIONS（:27-46）后改 state + 落 event；用法 `python3 pipeline.py advance <id> <to_state> [note]`（:217）。record_review（:202-215）approve→approved / regenerate→imaging / kill→dead。
- 从放行品到 review_pending 的最小步骤序列（品级 Run 路径）：
  1. `python3 select_from_pool.py`（或审核台入口）→ Run 目录落 candidates.json + image-search-tasks.json（select_from_pool.py:140-158）；
  2. `sourcing_agent.run(run_id)`（sourcing_agent.py:415-418）→ sourcing.json（含 suppliers + offer_checks）；
  3. 选源：`sync_to_db.sync_run(run_id)`（sync_to_db.py:47-117，内部调 select_source）→ selected 品 scored→sourced，metrics.sourcing 带 offer/sku/采购价/image_url；
  4. 生成内容 spec：`content_agent.py --query <俄语词> --title1688 <1688标题> --category-id <categoryId> [--out ...]`（content_agent.py:186-193）——输入目前靠人工提供，categoryId 可从 keywords.top_products/candidates 取（缺口：品级 Run 无自动接线）；
  5. 生图：`image_worker.py --spec <spec路径> --image <1688供应商主图URL> --out-dir data/gen/<offer_id>`（image_worker.py:347-352）→ slot1-8.png + slots-report.json；
  6. 状态推进：`pipeline.py advance <id> imaging` → `advance <id> review_pending`（sync 检测 assets_dir 或手动，docs/research/sourcing-match-and-post-selection-flow.md:78）；或词级 `sync_to_db.sync()` 自动入库；
  7. 审图：review_server /review approve → approved（pipeline.py:202-215）。
- 其中第 4/5 步输入来自选源结果的只有 title1688（供应商标题）与 image_url（供应商主图）；件重尺在 offer_detail.sku.package_*，目前**没有自动喂给 listing_edits.dimensions_cm/weight_g 的代码**（编辑器人工填，listing_worker 硬校验必填 listing_worker.py:44-49）。

## 5. Ozon API payload

- **client 存在且已实测**：payload 见 `listing_worker.build_item`（listing_worker.py:32-63）：offer_id/name/description/description_category_id/type_id/currency_code/vat/price/old_price/depth/width/height/dimension_unit=mm/weight/weight_unit=g/attributes[]/images[]。
- attributes 结构：`[{id, complex_id:0, values:[{dictionary_value_id?, value}]}]`（NO_BRAND listing_worker.py:27-28）；字典值经 `ozon_client.get_attr_values`（ozon_client.py:74-88）。
- variants：**仓库无 variations/多变体 payload 代码**；官方文档调研见 docs/research/ozon-listing-api.md §1-3（import 必填、异步 task、审核通过≠在售、更新是全量覆盖、realFBS 可不传 barcode）。
- 价格/库存独立接口 `/v1/product/import/prices` 未在代码中实现（docs/research/ozon-listing-api.md §3）。

## 与新决策的差距（非建议，仅事实）

1. 放行充分条件「sim 极高即过」与现行代码差异：现行要求 VL 同一性通过 + 销量≥30；若改为 sim≥阈值直过，需动 `identity_gate`/`pick_suppliers`（sourcing_agent.py:82-99, 167-191）并决定 VL 闸去留。
2. 废除规格闸需改：source_selection.py:66-73,100-101（或调用方跳过 specs）、sync_run selected-only 契约（sync_to_db.py:47, 92-96）、ozon_specs 调用点。
3. 人工在审图弹窗补规格（自定义键值）：review_server 无此路由/字段；listing_edits 无自定义键值区（缺口）。
4. 品级 Run 的 content_agent/image_worker 无自动接线（CLI 人工触发，content_agent.py:186-193、image_worker.py:347-352）。

## 缺口清单

- 1688 find.product 私有网关是否扣费/配额：未核实（控制台/文档缺）。
- Run 5 品高 sim 被拒是否 VL 误杀：未抽样人工核对 1688 链接。
- offer_detail_not_ready 根因：未诊断（handoff 2026-11-16 §4）。
- Ozon 官方文档本机不可达，listing payload 事实全部来自仓库一手代码 + docs/research/ozon-listing-api.md 镜像调研（未在线复核）。
