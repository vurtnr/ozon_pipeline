# 研究：Seerfar 热销商品接口（productReport/search/ozon）当前过滤逻辑盘点与潜力爆款分析方案

> 调研日期：2026-11-14。只读研究：未修改任何业务代码，未调用任何付费 API（仅抓取公开官方文档）。
> 证据分级：**[实测]** 本项目源码/真实 Run 产物直接读取 · **[官方]** 本轮直接抓取 doc.seerfar.cn 官方文档原文 · **[建议]** researcher 推理，非来源原文。
> 官方一手来源（本轮 HTTP 直接抓取成功，全文已存档核对）：
> - `http://doc.seerfar.cn/api-docs.config.json`（v1.1，整理日期 2026-11-10，约 1.1MB）
> - `http://doc.seerfar.cn/api-pricing.example.json`（全端点积分价）

---

## 0. Summary（直接回答）

当前 `productReport/search/ozon` 调用链在类目白名单之外，只做了三层确定性处理：①服务端下推过滤（weight≤500g、300–5000₽、reviewCount≥10、categoryIds、variationsMerge=1）+ 按 revenue DESC 排序取 TOP100（`select_from_pool.py:29-40`）；②客户端 `check_record` 兜底硬过滤（重量/价格/上架天数/评论数 fail-closed、退货率缺失按通过、跨境可售必须 True、一级禁售+八组中文关键词，`selection_policy.py:53-89`）；③sku 去重（run 内 + DB 活跃行，毙过不复活）与落盘（`select_from_pool.py:65-77,102-113`）。**退货率、增长、卖家类型、评分、销量、竞争强度、单位经济全部没有参与任何评分或排序**——退货率缺失即放行、增长率字段根本没进候选契约、sellerType 仅透传。

官方文档一手确认：productReport 响应逐品自带 `salesRate/revenueRate`（销量/销售额增长率）、`returnCancellationRate`、`convViewToOrder/orderConversionRate`、`promoRevenueShare/discount/drr`、`sessionCount/sessionCountSearch`、`missedRevenue` 等 40+ 字段，且 `monthlySalesRate/grossMargin/returnCancellationRate` 等 14 个指标可直接服务端区间下推、排序字段共 19 个（含 `missedRevenue`）——即**增长、退货、价格竞争、转化、促销依赖度都可以在不增加调用成本的前提下纳入过滤与评分**。月度趋势 `POST /open-api/product/monthlySalesTrend/ozon` 官方确认 body 仅 `{sku:int}` 单品单次、1 积分/次（本轮把上一轮"单次可带 SKU 数未验证"的缺口补上了）。

## 1. 当前代码实际做了什么（全部 [实测]，逐项引用）

### 1.1 服务端下推（零边际积分成本）
`select_from_pool.py:29-40 build_body()`：
- `weight.max=500`、`price 300–5000₽`、`reviewCount.min=10`（常量 `selection_policy.py:14-18`，[user-decided 2026-11-13 Q11]）
- `categoryIds=叶子切片`（白名单 `data/selection-whitelist.json`，由 `build_whitelist.py` 离线零积分构建，实测必须传叶子 id、一级 id 返回 0）
- `variationsMerge=1`（合并变体）
- `page.pageSize=100`、`orders=[{field:"revenue",direction:"DESC"}]`——**唯一排序依据是销售额降序**
- 批大小 BATCH=50（`select_from_pool.py:26`，数组上限官方未写，保守取值）

### 1.2 客户端兜底硬过滤（`selection_policy.py:53-89 check_record`，全过才放行）
| 检查 | 逻辑 | 行号 |
|---|---|---|
| 重量 | `weight` 缺失或 >500g 淘汰（fail-closed） | :57-59 |
| 价格 | 缺失或出 [300,5000]₽ 淘汰（fail-closed） | :61-63 |
| 上架天数 | `upDays`（缺失按 0）<30 淘汰 | :65-66 |
| 评论数 | `reviewCount`（缺失按 0）<10 淘汰 | :67-68 |
| 退货率 | **`returnCancellationRate` 缺失按通过，无阈值**（Q11 决议：待 Run 数据积累再定） | :69 |
| 跨境可售 | `categoryInfo.category.crossBorderSellable is not True` 淘汰 | :71-73 |
| 禁售一级 | cnTitlePath 首段命中 10 个一级禁售（含服装，前缀匹配含子类目） | :75-78, :20-25 |
| 禁售关键词 | cnTitlePath 命中 m.docx 八组中文关键词（武器/烟草/药品/酒精/监控/特殊生活/需资质/物流高风险） | :79-85, :27-51 |

### 1.3 去重、排序、落盘、入库
- run 内 sku 去重 + 过滤（`select_from_pool.py:65-77`）；对 `products.ozon_id` 求差（活跃行跳过、毙过不复活，`select_from_pool.py:80-84,103` 与 `approve()` :128-164）
- 客户端再按 `revenue DESC` 排序（`select_from_pool.py:104`）
- 落盘 candidates.json / image-search-tasks.json / shortlist.md（:106-122），approve 后入 `products` 表并推进 `discovered→scored`（:128-164）
- Run 预算：榜单 10 积分/次、日熔断 330、单 Run 硬上限 10 次调用、24h 相同参数缓存、业务失败扣 1 分禁重试、HTTP 失败退积分重试一次、quota 免费对账（`seerfar_client.py:25-34,111-136`；测试佐证 `tests/test_seerfar_client.py`）

### 1.4 字段实际使用一览（任务要求逐字段）
| 字段 | 服务端下推 | 客户端过滤 | 排序/评分 | 透传候选 | 结论 |
|---|---|---|---|---|---|
| price | ✅300–5000₽ | ✅同区间 | ❌ | ✅ | 只做绝对区间，**无价格竞争力分析** |
| weight | ✅≤500g | ✅同 | ❌ | ✅ | 双层，fail-closed |
| sales（销量） | ❌（官方支持 `monthlySales` 区间） | ❌ | ❌ | ✅仅展示 | **无销量门槛**（只靠 revenue 间接体现） |
| revenue | ❌ | ❌ | ✅唯一排序键 | ✅ | 头部通吃：小池子也会被巨头占满 TOP100 |
| reviewCount | ✅≥10 | ✅≥10 | ❌ | ❌（to_candidate 不含） | 门槛极低，**无"评论护城河"度量** |
| reviewRating | ❌（官方支持区间） | ❌ | ❌ | ✅ | 完全未用 |
| upDays（上架天数） | ❌ | ✅≥30 | ❌ | ❌ | 只排除新品；未度量"老品垄断度" |
| returnCancellationRate | ❌（官方支持区间） | ⚠️缺失即过，无阈值 | ❌ | ❌ | **形同未用** |
| sellerType | ❌ | ❌（Q9：不硬过滤） | ❌ | ✅ | 仅透传，"LLM 排序信号"尚未实现（`select_from_pool.py:13`：LLM 排序是独立后续切片） |
| salesRate/revenueRate（增长） | ❌（官方支持 `monthlySalesRate` 区间） | ❌ | ❌ | ❌ | **完全未使用** |
| volume/dimension | ❌（官方支持 volume 区间） | ❌ | ❌ | ❌丢弃 | 物流体积/抛重风险选品期不可见（`pricing.py` 只按采购价货值+重量选档） |
| 转化/流量/促销（convViewToOrder、orderConversionRate、sessionCount*、promoRevenueShare、discount、drr、missedRevenue） | ❌ | ❌ | ❌ | ❌ | 完全未使用 |

### 1.5 真实 Run 实测观察（[实测]）
- `data/runs/run-20261114-101626/`（fetched_at 2026-11-14T10:16:28）：1 次调用 × pageSize=100 → 100 条全过过滤（shortlist.md:3），全部为服装类目（该 Run 早于白名单 11:28 重建，服装当时未禁）；价格 413–3204₽、月销 1.3万–13.8万、评分 4.7–4.9，TOP10 revenue 1.25亿–0.61亿 ₽。
- **关键缺口**：run 目录里 candidates.json 是 `to_candidate` 裁剪后的派生数据（`select_from_pool.py:47-61`），真实响应的 returnCancellationRate/salesRate/转化率等逐品真值只存在于 `data/pipeline-backup-20261114-114608.db` 的 `seerfar_cache` 表（本会话无 SQL 工具未解析，复核 SQL：`SELECT endpoint,response_json FROM seerfar_cache;`）。
- 该 Run 第 10 条（ozonId 5618418988）`sellerType=1`（跨境），其余可见样本均 `sellerType=0`（本土）。

## 2. Seerfar 官方 API 能力（全部 [官方]，本轮直接抓取原文核对）

### 2.1 productReport/search/ozon（POST，10 积分/次，3次/3秒）
- **服务端可下推的区间过滤（各含 min/max）**：reviewCount、drr、reviewRating、questionsAndAnswers、price、monthlyRevenue、monthlySales、**monthlySalesRate（销量增长率）**、weight、volume、grossMargin、variants、convToCartPdp、**returnCancellationRate**；另有 `creationDate`（**新近上架分档**：null 不筛/1 近30天/3 近90天/6 近180天/12 近一年/24 近2年——语义是"新"，**不能表达"上架超30天"**，客户端 upDays≥30 兜底是正确设计）、`categoryIds[]`、`fulfillment[]`、`skus[]`≤10、`sellerName[]`、`brand{type}`、`labels[]`（0新品/1正品/2畅销品）、`keywords[]`、`variationsMerge`、`searchDate`（默认近30天；传日期查上一自然月，最多回查 1 年）、`filterRemoveProduct`（出现在 bodyExample/curl 但 bodyParams 未声明，文档内部不一致，实测前按可选布尔处理）。
- **排序字段全集（19 个）**：revenue, price, sales, grossMargin, views, sessionCountSearch, sessionCount, convToCartPdp, orderConversionRate, drr, **returnCancellationRate**, **missedRevenue**, variants, reviewCount, reviewRating, upTime, weight, volume, questionsAndAnswers。
- **records 逐品字段（与选品决策相关的全部）**：sku/title/productUrl/brand*/imageUrl/seller*/fulfillment[]/weight/volume/dimension(毫米)/upTime(毫秒)/upDays/upMonths/price/**grossMargin(毛利率)**/reviewCount/reviewRating/**sales+salesRate(销量增长率)**/**revenue+revenueRate(销售额增长率)**/categoryInfo{…crossBorderSellable, cnTitlePath…}/**sellerType(0本土/1跨境)**/**sessionCount(产品卡浏览)/sessionCountSearch(曝光)**/drr(广告费用份额)/convToCartSearch/**discount(平均折扣)/promoRevenueShare(促销销售占比)****/convViewToOrder/convToCartPdp/returnCancellationRate/orderConversionRate/views(展示总量)/missedRevenue(错失销售额)**；分页唯一有效依据 `data.total`（示例响应仍带已弃用 total/totalPages 等字段，勿依赖）。

### 2.2 配套端点（价目一手核对：热销榜单/查店铺/查市场热词/查类目均 10 积分/次；查竞品 3；查相似 15；**月度销量趋势 1 积分/次**；quota 0）
- `POST /open-api/product/monthlySalesTrend/ozon`：**body 仅 `{"sku": <int>}`，单品单次**；返回按月份组织的销量(int64)/销售额数组，null=暂无数据；sku 非法 400。→ 上一轮研究标注"单次可带 SKU 数未验证"的缺口本轮已由官方文档闭合：**不可批量**。
- `POST /open-api/market/search/ozon`（查市场热词，10/次）：词级 `searchVolume/searchChange30(30日搜索增长)/sellers/products/productViews/conversionSharing(转化集中度)/marketSpace`，matchType 0精准/1模糊——**竞争强度与需求增长的词级证据源**。
- 计费规则（官方 tip）：HTTP200 且 code≠200 业务失败仍扣 1 积分禁重试；HTTP 非 200 退积分可重试一次（`seerfar_client.py` 已按此实现并有测试）。

## 3. Gap 分析（现状 vs 可用能力）

1. **增长维度全空白**：records 自带 salesRate/revenueRate、服务端支持 monthlySalesRate 区间，代码零使用；monthlySalesTrend 已在 CREDITS（`seerfar_client.py:30`）但无 wrapper、无闸（`docs/research/ozon-next-step-priority.md` Finding 5）。
2. **退货率形同虚设**：官方支持区间下推+排序，代码"缺失按通过、有值也不看"（`selection_policy.py:69`）。
3. **价格竞争只看绝对区间**：无类目内价格分位、无"对手 discount/promoRevenueShare→价格战识别"、无"竞品价反推可承受采购价"（`pricing.py:calc` 具备该能力但选品期不接）。
4. **销量无门槛、revenue 单键排序头部通吃**：官方 monthlySales 可下推；19 个排序字段只用了 1 个（`missedRevenue` 供不应求信号完全浪费）。
5. **评论只有数量门槛**：reviewRating、评论增长护城河（大 reviewCount 头部=难撼动）未度量。
6. **竞争强度零度量**：同页 records 可免积分统计 TOP 集中度、variants 数、sellerType 构成、sessionCountSearch→sales 转化效率；词级 sellers/products/conversionSharing 可从 market/search 佐证。
7. **单位经济后置**：trend/econ 两闸在词级链路是"带备注假跳过"（sync_to_db，见 next-step 研究 Finding 3），品级链路根本没有闸；选品期不反算采购价上限，容易选出一堆"价格覆盖不了成本"的品再死在 sourced 之后。
8. **体积信息丢失**：volume/dimension 官方逐品返回，to_candidate 丢弃（`select_from_pool.py:47-61`），抛重风险到物流报价才暴露。
9. **只取每批第 1 页**：`data.total` 未用，白名单 6354 叶子 × 每批仅 TOP100，长尾潜力品系统性不可见（Run 10 次调用预算下需按类目瘦身而非翻页堆量）。

## 4. 推荐方案（本节全部为 [建议]，权重/阈值为起点，需 Run 数据校准；未标注"官方"的字段用法均以第 2 节官方字段清单为边界，不使用官方文档之外的字段）

### 4.1 指标定义（全部可由已购响应派生，零新增积分）
- **需求规模** D = sales（月销，近30天口径）；辅助 revenue。
- **增长** G = salesRate（缺省用 revenueRate；两者皆缺=中性）。语义未验证（对比窗口/单位官方未注明，见 Missing evidence），只作方向性信号。
- **退货健康** R = returnCancellationRate（缺失=中性并打标，沿用 Q11 原则；积累真值分布后再设阈值）。
- **评论质量** Q = reviewRating；**评论护城河** M = 同类目 TOP 的 reviewCount 分位数（自己作为新品前 90 天可积累评论量有限，头部 >~1000 条时应降权）。
- **竞争强度** C（批内免积分派生）：同 cnTitlePath 的 TOP3 revenue 占比、variants 总数、sellerType=0（本土）占比（本土 FBO 时效优势=跨境劣势的直接证据）、promoRevenueShare>50% 或 discount 高位=销量靠促销/价格战、drr 高位=广告依赖。
- **价格竞争/单位经济** E：竞品价格带中位 P̄ → 用 `pricing.calc` 反算"在 P̄ 下达标利润的最高采购价"，低于 1688 常见价即淘汰；并把候选价格档与佣金三档（≤1500₽/≤5000₽/>5000₽，档差最高约 6 点，`pricing.py:82-83`）对齐；volume/dimension 预检抛重。
- **供给侧缺口** S = missedRevenue>0 或按 missedRevenue DESC 追加一页排序调用（10 积分，仅对入围类目用）。

### 4.2 淘汰/评分顺序（省积分原则：先免费，后 1 积分，最后外部成本）
```
第0步 服务端下推（不额外计费）：categoryIds 白名单切片 ∪ weight≤500 ∪ price带 ∪ reviewCount≥10
      ∪ monthlySales≥门槛(建议≥300/月) ∪ variationsMerge=1（新增 monthlySales 下推是零成本收益）
第1步 客户端 check_record（现状保留）：跨境可售/禁售词/upDays≥30/重量价格兜底
第2步 免费确定性评分（新文件，如 ranking.py，对已购 records 派生）：
      硬淘汰：promoRevenueShare>50%（促销虚火）｜reviewRating<4.2｜grossMargin<15（官方估算毛利率）
      打分 S = 0.25·G(增长) + 0.20·logD(需求) + 0.20·E(价格可穿透度/单位经济) + 0.15·(1−C竞争强度)
            + 0.10·(1−R退货) + 0.10·Q评论 —— 权重起点，Run 复盘后校准
第3步 趋势复查（1积分/SKU，仅 S 前 N≈10-20）：monthlySalesTrend 单 SKU 确认近3月非趋势性下行
      （注意：需新增 wrapper；24h 缓存对趋势数据 OK，但同 run 重复 SKU 会命中缓存）
第4步 去重 → shortlist → 人工 approve（现状不变）→ 1688 找货 → pricing 核算（econ 闸落点）
```
- 价格竞争专项（中国卖家视角）：对入围品在**同价格档下**比较——若该档 Top10 全部 sellerType=0 且 discount 均值高，说明本土卖家在打价格战，跨境直邮无时效优势时应**换价格档或换品类**，而不是跟随降价；`sellerType` 构成建议进 shortlist 表格列（现在只透传不展示）。
- 成本护栏：榜单 10/次、趋势 1/SKU、日熔断 330、Run 10 次上限不变（`seerfar_client.py:32-33`）；第 0 步新增的 monthlySales 下推不增加调用次数。

### 4.3 monthlySalesTrend 未验证限制（任务指定注明）
- **已官方确认**：单品单次 `{sku:int}`、1 积分、按月数组、null=无数据、400 非法 sku。
- **仍未验证**：返回月份的实际跨度与条数（文档只说"按月组织的数组"，未写几个月）；与榜单 searchDate 窗口的数据一致性；null 的常见程度（新品/低销量品）——wrapper 落地时先对 2-3 个已知 SKU 小样本实测。

## 5. Contradictions（记录，不静默解决）
1. `selection_policy.py:6` "Q9：TOP100 实测跨境=0" vs run-20261114-101626 实际含 sellerType=1 记录（第 10 条 5618418988）→ "跨境=0"只是特定切片观察，非普遍规律；Q9"不硬过滤、仅作排序信号"的决议本身不受影响。
2. 官方 bodyExample/curl 带 `filterRemoveProduct:true` 但 bodyParams 未声明（本轮抓取再次亲眼确认）→ 文档内部不一致，PoC 验证语义前不依赖。
3. 官方分页字段 total/totalPages 已弃用但示例仍返回值（27,744,276）→ 翻页只信 `data.total`。
4. run 数据含服装类目 vs 现白名单已禁服装：时序原因（白名单 2026-11-14T11:28:31 重建晚于 Run 10:16:28），非矛盾。

## 6. Missing evidence（未验证/未公开，禁止脑补）
- **原始 Run 响应逐品真值**（returnCancellationRate/salesRate 等实际取值与缺失率）：仅在 `data/pipeline-backup-20261114-114608.db` seerfar_cache；本会话无 SQL 执行工具未解析（只读复核 SQL 已给）。在拿到真值分布前，4.2 的 R/G 阈值只能是占位。
- salesRate/revenueRate/monthlySalesRate 的**对比窗口与单位**（示例值 7/1050 推测为 %，官方未注明）；grossMargin 的估算口径。
- `keywords[]`、`tag` 在 productReport 中的确切语义（文档未展开）。
- categoryIds 数组官方上限（代码保守 50/批）；pageSize=100 服务端行为未实测（沿用既有记录）。
- monthlySalesTrend 月份跨度（见 4.3）。
- 本项目佣金/物流费率库（`data/ozon-commission.json`/`ozon-logistics.json`）来自毛子ERP 逆向（`docs/research/ozon-pricing-formula.md`），未对照 Ozon 官方卖家费率页；做严肃单位经济前建议抽查核对。
- Seerfar 积分货币定价/Key 申请入口/HTTPS 可用性：公开文档仍无（沿用既有 Missing evidence）。

## 7. Sources
**Kept：**
- `http://doc.seerfar.cn/api-docs.config.json`（本轮抓取）— productReport 全参数/19 排序字段/逐品字段/sellerType 语义/月度趋势 {sku} 规格/market 热词字段
- `http://doc.seerfar.cn/api-pricing.example.json`（本轮抓取）— 全端点积分价与频率
- 本项目源码：`select_from_pool.py`、`selection_policy.py`、`seerfar_client.py`、`build_whitelist.py`、`pricing.py`、`tests/test_select_from_pool.py`、`tests/test_selection_policy.py`、`tests/test_seerfar_client.py`
- 真实 Run 产物：`data/runs/run-20261114-101626/{candidates.json,shortlist.md,sourcing-approved.json}`、`data/selection-whitelist.json`
- 仓库既有已审核研究（复读核对，未发现与一手冲突）：`docs/research/ozon-seerfar-agent-architecture-research.md`（官方规格来源）、`docs/research/ozon-next-step-priority.md`（链路断点）、`docs/research/ozon-seerfar-market-20261113-analysis.md`（词级分析口径）、`docs/research/ozon-pricing-formula.md`

**Rejected/deprioritized：**
- 各二手博客/教程 — 任务明令禁用，未检索使用
- `api.seerfar.cn` 实际调用 — 任务禁令（不烧积分）
- HTTPS 版文档站 — 既有记录存在 Mixed Content/证书问题，沿用 HTTP

## 8. Next steps
1. 用备份库只读 SQL 取回原始响应，统计 returnCancellationRate/salesRate/promoRevenueShare 真值分布，把 4.2 占位阈值换成实测分位数。
2. 最小实现切片：`ranking.py`（免费确定性评分 + 竞争派生指标 + sellerType 进 shortlist）+ `seerfar_client.monthly_sales_trend()` wrapper（{sku:int} 单品）+ build_body 增加 `monthlySales` 下推——三处都不改既有过滤语义。
3. 有 shell 的会话对照 Ozon 官方费率页抽查佣金/物流库，随后把第 4 步 econ 闸（pricing.calc 反推采购价上限）接入 approve 之后的推进器。
