# 规格失败不阻塞 + 兜底流程可行性研究（只读）

> 日期：2026-11-16。只读调查，零付费调用，未改任何代码。研究方式：读源码 + pipeline.db seerfar_cache 一手响应 + 既有研究笔记。
> 用户提议：「程序不能因为规格停下；规格没对上 → 列出 Seerfar 查到的规格（转中文）→ 1688 详情页抓取 → 仍失败交人工核对填写。是否可行？」
> 无 web 工具，官方文档（doc.seerfar.cn）未能在线核实，相关结论标注为**缺口/二手**。

## 总结论：**有条件可行**

三层兜底各自可行性差异极大：
- **「不停下」最小改法：可行且改动极小**（把 missing_ozon_specs 的 need_confirm 降级为带标记的失败/放行，speculative 顺序问题已修，剩下只是放行语义）。
- **Seerfar 规格列出+转中文：展示可行，「翻译后自动匹配」与现行 `[user-decided]`「未知属性/值不猜、不让 LLM 翻」直接冲突**，且 null 品无值可翻、此路径救不了 null 品（一手证据：ru-RU PoC value 仍全 null）。
- **1688 详情页抓取兜底：最大不确定项，当前是坏的**（offer_detail_not_ready 卡住全部拿到规格的品，根因未诊断），且详情页解析只抽 SKU 表 + 件重尺，是否有结构化属性可对拍取决于 Moli markdown 输出——未验证。

---

## 逐环节核实

### 1. 阻塞点：规格失败卡在哪，「不停下」的最小改法

- 判定顺序已修：`source_selection.py:66-71` 货源检查（no_identity_passed/no_source）**先于**规格检查 `source_selection.py:72-73`（`if not ozon_specs: return _failure("need_confirm", "missing_ozon_specs", ...)`）。无货源品不再被 missing_ozon_specs 盖掉（handoff 2026-11-16 §2）。
- 规格获取失败已留痕不再静默：`ozon_specs.py:51-53` ensure_specs 写 `ozon-specs-report.json`（status: ok/null_values/empty_specs/no_sku_match/call_failed/bad_response/budget_exhausted）。
- **现状仍是"停下"**：spec 未命中 → `need_confirm` → `sync_run`（sync_to_db.py:47-97）只推进 status=="selected" 的品，其余全卡 state=scored（上轮 Run 20/20 卡 scored，研究笔记 A/B 节）。
- **最小改法**：在 `select_source` 中把 missing_ozon_specs 的返回从 `need_confirm` 改为新状态（如 `needs_spec_fallback`），select_source 仍不产出 selected，但 sync_run 把该品照常入库（state=sourced + metrics.sourcing 记 spec_status），下游由兜底/人工补。**纯状态与入库语义改动，不动匹配逻辑，预计只触碰 source_selection.py + sync_to_db.py + run_view.py 文案映射（run_view.py:46-53 ISSUE_MESSAGES）。**
- **下游对规格的依赖**：listing_worker 硬校验只要求 state=approved + listing_edits（listing_worker.py:88-96），**不直接依赖规格**；规格依赖在选源环节（sku_specs 全等匹配，source_selection.py:101-121）和 matched_specs 进 metrics.sourcing（sync_to_db.py:83-96）。缺规格放行 = 产品能走到 sourced，但**没有选中的 offer/sku/采购价**——生图、定价计算、上架缺货源锚点，等于"流程不停但产品空转"，必须有人工核对环节把 offer/sku 补上才有意义。这与用户提议最后一步"交人工"一致，是必需的而非可选。

### 2. Seerfar 数据面：characteristics 实际长什么样，「转中文」行不行

- 一手证据（pipeline.db seerfar_cache，endpoint `/open-api/product/detail/variations/search/ozon`）：
  - 有值品：`[{"sourceName": "Единиц в одном товаре", "name": "单位一种商品", "value": "2"}]` —— **name 字段本身已是中文**（Seerfar 服务端已译），sourceName 是俄文原文。键名多为 `Единиц в одном товаре`（数量类），不在 CANONICAL_KEYS（ozon_specs.py:9）的覆盖面问题不大，但复杂属性（颜色/尺寸的自由文本俄文值）value 无法靠字典覆盖。
  - null 品：characteristics 返回结构但 **value 全 null**（3 品，离线重放证实；ru-RU PoC 3 积分重查 value 仍全 null，run_id=poc-20261116-variations-ru-5703308420）——**Seerfar 上游缺值，换语言/翻译都救不了**。
- 「转中文」的冲突点：
  - 现行决策 `[user-decided]`（handoff 05 延续，handoff 2026-11-16 §1）：未知属性/值不猜、**不让 LLM 翻**；匹配是严格全等（source_selection.py:101-121）。
  - **仅展示给人看**的 ru→zh 翻译：不进入匹配，与现行决策不冲突（且 name 已中文，多数情况无需翻）。
  - **翻译后自动匹配**：等于把翻译结果当真值参与全等比较，违反「不猜」决策——LLM 翻译的属性值（如"深蓝"vs"藏青"）会制造虚假命中。**需用户明确批准才能做，且即使批准，匹配语义也要同步从全等改为可容忍映射（决策 A/B/C 未拍板，handoff 2026-11-16 §1）。**
  - **null 品覆盖：不能**。无值可翻、无值可展示，此路径对 null 品是死路，必须直接落到 1688 详情或人工。

### 3. 1688 详情页抓取：vendor 实现与 offer_detail_not_ready

- **不是 1688 官方 API，是 HTML 抓取**：`offer_detail.py:159-215` `load_offer_detail` 调 `moli fetch --dump markdown`（Moli 未登录只读浏览器抓取，offer_detail.py:2 docstring），把 detail.1688.com 页面转 markdown 再正则/表格解析。
- 解析内容（offer_detail.py:123-157 + 87-101）：SKU 表（sku_id/采购价/规格列）+ "包装信息 → 商品件重尺" 段的重量/尺寸。**sku_specs 来自 markdown 表格列名**——若页面渲染出规格表，就有结构化键值可对拍；但实际页面是否每次渲染该表**未验证**。
- offer_detail_not_ready 判定：`source_selection.py:81-87`——snapshot.status != "ok" 即失败。status 可能是 query_failed（URL 非法/超时/Moli 失败/需登录验证码，offer_detail.py:166-206）或解析后缺 SKU 表。**3 品全卡此关的根因未诊断**（handoff 2026-11-16 §4 第 2 条待办），是可行性最大不确定项。
- **是否付费**：Moli 是本机 CLI（`/Users/jiaoyumin/.local/bin/moli`），代码中无积分/计费逻辑，offer_detail.py 无 credit_log 调用 → **不扣 Seerfar 积分**。但 Moli 自身是否计费/限流无文档，标注缺口。1688 反爬（登录墙/验证码检测已在代码里，offer_detail.py:200-205）说明未登录抓取随时可能被墙。
- 结论：此环节**当前是坏的且未诊断**，把它当兜底第 2 层之前必须先修好主链路里的同一环节——两者是同一份代码。

### 4. 人工入口现状

- 结果页完全只读：run_view.py:2 docstring、:242、:256「只读结果，不会自动生图或上架」。POST 路由只有图审 `/action`、listing `/edit`（清内容闸 need_confirm，非选源）、failed Run 的 retry（review_server.py:928-939）。
- **代码里不存在人工补规格/人工选源的任何入口**（研究笔记 B.3：无 CLI、无路由能写 ozon-specs.json 或改写 source-selection.json）。
- 最小切片（参考研究笔记 C 节缺口清单 ①②）：一条 POST 路由 + 表单，针对 need_confirm 品允许：a) 人工填/改 ozon 规格 → 重跑 select_source（离线重放已证明函数可离线跑）；b) 人工直接指定 offer_id+sku_id 写入 source-selection.json 对应条目并推进状态。前者更贴合"核对填写"提议，且复用现有 select_source，不需要新匹配逻辑。retry 因快照短路（selection_runner.py:133）不会补规格，人工入口不能走 retry。

### 5. Seerfar `/open-api/product/detail/search/ozon` 文档（仅文档研究，未调用）

- **缺口：本轮无 web 工具，官方文档（doc.seerfar.cn / api-docs.config.json）未能打开核实字段与积分价。**
- 仓库内唯一相关一手记录：`docs/research/ozon-seerfar-agent-architecture-research.md:50` 价格表列「查竞品（product detail）3/次」——与 variations 同价（3 积分/次，seerfar_client.py:35），但**未确认该条目即此端点，也未确认响应含 characteristics 值**。handoff 2026-11-16 §1 该项仍是 `[agent-suggested] 未确认`，维持待办，不猜。

---

## 与现行决策的冲突清单

1. 「转中文后自动匹配」vs `[user-decided]` 未知属性/值不猜、不让 LLM 翻（handoff 05 延续）——翻译结果参与匹配即"猜"，需明确批准。
2. 「不停下放行缺规格品」vs sync_run 只推进 selected 的既有契约（sync_to_db.py:47 注释）——放行 = 引入"未选货源但已入库"的新状态，需要拍板该状态下下游 worker 是否冻结。
3. 「1688 详情抓取兜底」与主链路共用 offer_detail.py——兜底自动绕不开主链路的失败根因（offer_detail_not_ready 未诊断），先修主链路才有兜底。
4. 人工填写规格/货源入口 vs PRODUCT.md「付费/写库操作必须确认后执行」——人工入口本身是确认机制的落地，方向一致，无冲突。

## 最小实现切片建议（只建议不实现）

1. **切片 1（纯放行）**：select_source 对 missing_ozon_specs 返回新状态；sync_run 照常入库该品并记 spec_status；run_view ISSUE_MESSAGES 加文案。含 1 个 assert 级测试。
2. **切片 2（展示翻译）**：结果页对 need_confirm 品展示 ozon-specs-report.json 的原始 characteristics（name 已中文 + sourceName 俄文并列），仅展示不参与匹配。零新依赖。
3. **切片 3（诊断 offer_detail）**：先离线重放 3 个失败 offer 的 Moli markdown（若 raw_content 有留存）定位根因，再决定兜底层 2 是否现实。
4. **切片 4（人工入口）**：POST 路由写入人工规格 + 触发离线 select_source 重选；边界（谁能改、改后是否需二次确认）先 grilling。
5. 翻译自动匹配：不做，除非用户明确推翻「不猜」决策并同步拍板匹配语义 A/B/C。

## 开放边界问题（供后续 grilling）

1. 缺规格放行到 sourced 后，pricing/生图 worker 用什么货源锚点？没有 offer/sku 是否应冻结在 sourced？
2. null 品（Seerfar 无值）占比若高，兜底链第 2 层（1688 详情）能否稳定给出规格？根因未诊断前无法回答。
3. 人工填写入口的写入对象：ozon-specs.json（重跑自动选源）还是直接指定 offer/sku？两者信任级别不同。
4. `product detail` 接口（3 积分档）是否即 `/open-api/product/detail/search/ozon`、是否带 characteristics——需联网查官方文档后确认，再决定是否花 3 积分 PoC。
5. 翻译兜底若获批，边界是"仅当 name 非中文时翻 name"还是"连 value 一起翻"？后者几乎必然引入误匹配。
