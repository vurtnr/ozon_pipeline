# Research：取消推荐选品计划 → 用户填条件直接选品 + 界面中文化

> 日期：2026-11（本仓库源码核查）。范围：只为 redesign 提供事实，不做实现。
> 来源规则：仅本仓库源码/正式规划（file:line）+ Ozon 官方文档（URL）；无法核实处标「未知」。

## 1. 当前「推荐选品计划」入口与启动流程

- **没有用户可见的"推荐计划页"。** `docs/ozon-user-driven-selection-workflow-plan.md:2` 状态行明确：Slice C1–C7 已实现（C6–C7 部分 Mock），**Slice A/B（计划页和 Run 生命周期外壳）未实施**。规划文档 §4（用户旅程图）与 §5 F1（选品计划页：AI 推荐方向、可编辑字段、开始按钮）只是 `[user-decided]/[planned]` 设计，未落地。
- **当前真实启动方式是 CLI/脚本**：`select_from_pool.py:83-89` 的 `run(leaf_ids, run_id, max_calls)` 由"上层计划/agent 给定目标叶子类目 id 切片"（`select_from_pool.py:10-11`），没有 Web 表单入口。
- **现有 Web UI 是图审台** `review_server.py:2`（"图审台 v1"），路由仅 `/board /review /run/ /product/ /slot7 /api/price /edit /action`（`review_server.py:843-923`）——没有任何选品启动端点。
- **默认字段（硬编码，不可由用户改）**：
  - `weight.max=500g`、`price 300–5000₽`、`reviewCount.min=10`、`upDays≥30`：`selection_policy.py:15-19`；
  - 请求体下推 `weight/price/reviewCount/categoryIds + orders=revenue DESC`：`select_from_pool.py:39-49`；
  - 禁售一级类目 10 个 + 八大禁售组关键词：`selection_policy.py:20-58`；离线白名单（俄语一级排除）：`build_whitelist.py:15-30`。
  - 排序唯一键 `revenue DESC`（`select_from_pool.py:47`）；评分为确定性 `ranking.py`，无用户输入。
- **用户可见英文（审计结果：很少）**：Web UI 整体 `lang="zh-CN"`、标签均为中文（`review_server.py:370,187`）。残余英文主要是：`Run {run_id}`（`run_view.py:226`）、状态机英文值 `discovered→imaging→review_pending→approved→listed`（`pipeline.py:6,50`）、`dead`（`pipeline.py:185`）、`need_confirm`（规划文档 §2 条 10）、表名/字段名等。`pipeline.html:6` 标题为中文。结论：**中文化工作量主要是状态值/Run 术语的展示层映射，不是全面翻译**。

## 2. Pipeline 真正支持的类目/价格/重量过滤

**已支持（服务端下推，PoC 实测）**：
- `categoryIds`：必须传**叶子 id**，一级 id 返回 0（`build_whitelist.py:3-4`；id 与 Ozon 官方树同源，"已实测 5/5"，`build_whitelist.py:10`）。每批 50 叶子（`select_from_pool.py:31`，数组上限未实测）。
- `weight {max}` / `price {min,max}` / `reviewCount {min}` 下推且"过滤不额外计费"（`select_from_pool.py:37-49` 注释）。
- 客户端兜底：`crossBorderSellable`、禁售词（cnTitlePath）、upDays、退货率缺失按通过（`selection_policy.py:60-92`）。

**需要新 Adapter / 未支持**：
- 用户按"中文类目名"选择类目：现只有俄语树 `data/categories-leaf.json`（`category_tree.py:3-10`，language="RU" 仅 28 行）+ 运行时中文 cnTitlePath 关键词，**没有正式的中文类目选择器**；需要基于 `categories-leaf.json` 做展示/搜索 Adapter。
- 价格下推单位是 Seerfar 的 price 字段语义（实测响应分布见 `docs/research/ozon-seerfar-response-distribution.md`）；货币口径与用户输入"售价"（CNY）之间的换算无现成代码（仅佣金换算提及 `docs/research/ozon-listing-api.md:19`）。
- 其他 Seerfar 端点（market/search、category/search，配额 `seerfar_client.py:24-28`）存在但选品链路未用。
- 无任何"用户输入表单 → build_body"的通路；`build_body` 只吃 leaf_ids 切片。

## 3. Ozon 官方 API 能支持什么（选品输入 vs 上架属性）

- **类目树**：`POST /v1/description-category/tree`（`category_tree.py:6`；官方 docs: https://docs.ozon.ru/api/seller/#operation/DescriptionCategoryAPI_DescriptionCategoryTree ，镜像 https://salacoste.github.io/ozon-daytona-seller-api/ ）。支持 `language` 参数（现仅用 RU；中文名需验证是否受支持——**未知**，本仓库未实测 CL/其他语言）。树含 `description_category_id` / `type_id` / `disabled`。
- **类目属性（上架用）**：`POST /v1/description-category/attribute`，按 `description_category_id + type_id` 查必填属性（`ozon_client.py:44`；docs/research/ozon-listing-api.md:32，官方 SDK 镜像 URL 见该文件）。**这是上架属性，不是选品过滤条件**——redesign 中"用户填类目"只需叶子 id，属性确认沿用既有生图前确认点（规划文档 §2 条 11-12）。
- **价格**：上架价通过 product import 传 `price + currency_code`（本店 CNY，docs/research/ozon-listing-api.md:19）；改价/库存 `/v2/products/stocks` 等（docs/research/ozon-listing-api.md:41-43）。**Ozon 侧没有"按价格区间搜索市场商品"的 Seller API**——选品价格过滤只能靠 Seerfar（Nexscope）侧下推；官方 analytics `/v1/analytics/data` 不提供商品级市场搜索（docs/research/ozon-category-product-discovery.md:70）。
- **重量**：上架时传 `weight(g) + dimension(mm)`（`listing_worker.py:37-63`）。选品重量过滤同样只能靠 Seerfar `weight.max` 下推。
- **categoryPath ≠ categoryId（关键风险）**：Seerfar 的 `cnTitlePath`（中文路径，`selection_policy.py:75`）只是展示路径；可直接下推的是 Seerfar/Ozon 同源的**叶子 categoryId**（`build_whitelist.py:3-10`）。Ozon 上架用的是 `description_category_id + type_id` 二元组（`ozon_client.py:36-41` 的 `_` 拼接规则）。三套 id/path 不可混用。

## 4. 最小研究结论（供 redesign 决策，不含实现）

1. "推荐计划"从未上线：取消它没有存量迁移负担；redesign 实际是**给 `select_from_pool.run()` 做一个 Web 前置表单**（类目叶子多选/搜索 + 价格区间 + 重量上限 + 候选数/预算）。
2. 类目选择应基于已拉取的 `data/categories-leaf.json`（7363 叶子，`category_tree.py` + `docs/research/ozon-category-top-level-mapping.md`），传**叶子 id 列表**；不要把 Seerfar cnTitlePath 或 Ozon 上架二元组当输入 id。
3. 价格/重量过滤已 100% 服务端下推且不计费，表单字段可直接映射 `build_body` 现有键；售价（CNY）↔ Seerfar price（₽）口径需换算规则，**当前无代码，汇率来源未定（未知）**。
4. 中文化是展示层小改动：状态值英→中映射表 + `Run` 术语，UI 骨架已是中文（`review_server.py:370`）。
5. 需要新写的唯一"Adapter"性质组件：中文类目浏览/搜索（复用 leaf JSON，可验证 `language` 其他取值）；其余皆是接线。
6. 开放问题：Seerfar `categoryIds` 数组上限（BATCH=50 未实测，`select_from_pool.py:31`）；Ozon tree `language` 非俄语支持情况；这些实施前需一次低成本实测。

## 5. 追加核查（redesign 确认后：类目必选、智能默认、点击只到选源、UI 无内部术语）

### 5.1 中文类目名的可靠性

- `data/categories-leaf.json` **只有俄语**：字段为 `{categoryId, typeId, pathRu, disabled, depth}`（`category_tree.py:34-40`），7363 叶子 / 26 个一级（本次直读验证 7363/26）。无中文字段。
- **已有中文映射证据（仅一级层面）**：`docs/research/ozon-category-top-level-mapping.md` Finding 1/4/5——PoC 100 条 Seerfar 响应实测中文首段分布（服装×17、电子产品×16、家用电器×10、药店×10、家具×9、宠物用品×8、鞋类×7、住宅和花园×6、食品×4、日化×4、美容和卫生×3、建筑和装修×2、儿童用品×2、电影、音乐、视频游戏、软件×1、文具×1）；文档样例直证 `Обувь>鞋类`、`Бытовая техника>家用电器`、`Одежда>服装`、`Канцелярские товары>文具`（同文件 Finding 2）。书籍 / Ozon Fresh食品的 Seerfar 精确中文写法**未知**（同文件 Missing evidence）。
- **Ozon 官方 API 中文**：属性名支持 `language:"ZH_HANS"` 且仓库已实测用于审核台展示（`ozon_client.py:57-58`）；但**类目树 `/v1/description-category/tree` 用 ZH_HANS 是否生效未验证**——`category_tree.py:23` 只用过 RU。标**未知**，一次免费调用即可核实。
- **最简不猜测的展示策略**：叶子选择列表展示官方俄语 `pathRu`（保真），叠加"已证实的 15 个中文一级名"做一级分组/搜索（mapping doc Finding 1 分布即证据）；叶子级中文不猜测——选中类目后由该类目实际拉取的 Seerfar 响应 `cnTitlePath` 回填中文（`selection_policy.py:75` 实测 100/100 存在）。若 ZH_HANS 树实测可用，再替换为官方中文路径。

### 5.2 run() 的调用/数量/预算实际限制

- `max_calls` 默认 **10**（`select_from_pool.py:102`），每 call = 1 次 `productReport/search/ozon` = **10 credits**（`seerfar_client.py:26`），即默认 Run 上限 **100 credits**。
- 每 call：50 个叶子 id（`BATCH=50`，`select_from_pool.py:31`，数组上限未实测）× pageSize 100（`PAGE_SIZE`，`select_from_pool.py:32`）。默认 Run 覆盖 ≤500 叶子、≤1000 条原始记录（服务端已过滤后）。
- **没有"候选数量"参数**：只有调用数硬上限（`select_from_pool.py:113-114` `if calls >= max_calls: break`）；产出候选数 = 过滤+去重后剩余（`select_from_pool.py:116-118`），无上限截断。**"目标候选数量"字段只在规划文档（`docs/ozon-user-driven-selection-workflow-plan.md` §5 F1）中，无实现**。→ redesign 若要"候选数量"输入，需新增截断逻辑或映射为 max_calls。
- 每日积分余量查询免费：`SF.quota()`（`seerfar_client.py:131-133`，0 积分）——可用于 UI 显示预算。
- 点击只到选源：`run()` 产物即 `candidates.json + image-search-tasks.json + shortlist.md`（`select_from_pool.py:118-136`），仅落盘不含图搜调用；`approve()`（`select_from_pool.py:139`）才推进 DB/图搜任务。

### 5.3 300–5000₽ / 500g 作为全局 fallback

- 可作 fallback：两者均为 `[user-decided 2026-11-13 Q11]` 全局阈值（`selection_policy.py:1-19`），且已实测 100% 服务端下推命中（`select_from_pool.py:4,37` 注释）。
- **无按类目默认值数据**：仓库无 per-category 价格/重量阈值（`data/ozon-commission.json`/`ozon-logistics.json` 是佣金/运费表，非选品阈值；`ozon-logistics.json` _meta 仅含运费公式）。`docs/research/ozon-seerfar-response-distribution.md` 头部限制声明：200 行样本来自旧服装 Run 且已过服务端筛选，"不能外推为全类目分布或硬淘汰阈值"。→ 类目默认值**未知**，需按所选类目 Run 数据积累；redesign 首版只能全局默认。

### 5.4 UI 无内部术语映射建议（事实）

- 需隐藏的内部值→中文：状态机 `discovered/imaging/review_pending/approved/listed/dead`（`pipeline.py:6,34-35,185`）、`need_confirm`（规划文档 §2 条 10）、`Run {run_id}`（`run_view.py:226`）、`hard_filter` 淘汰阶段（`select_from_pool.py:78`）。展示层可全部映射，DB 值不必改。

## 6. 用户指定的人民币汇率来源（2026-11-15 核查）

- `[user-decided]` 售价输入使用人民币 CNY；汇率来源为用户指定的 `haxqer/FreeExchangeRateApi`，不是助手自行选择的第三方服务。
- 官方中文 README：`https://github.com/haxqer/FreeExchangeRateApi/blob/master/README_zh.md`。接口为 `GET https://api.exchangerate.fun/latest?base=CNY`，无需 API Key；文档声明每小时更新，响应含 Unix `timestamp`、`base` 与 `rates`。
- 2026-11-15 对该接口做一次只读 GET，返回 `base=CNY`、`timestamp=1794715207`（`2026-11-15T04:00:07+00:00`）、`rates.RUB=12.414986`，即当时 1 CNY = 12.414986 RUB。此值只证明接口结构可用，**不得写死为业务汇率**。
- `[user-decided]` 每个选品任务获取并保存一次汇率与时间戳；接口失败、RUB 缺失/非正数或数据超过 2 小时未更新时不启动选品，不使用写死或陈旧汇率。
