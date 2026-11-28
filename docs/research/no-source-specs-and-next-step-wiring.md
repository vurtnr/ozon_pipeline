# 无货源、missing_ozon_specs 与下一步衔接 —— 品级 Run run-20261115-235549-927514 调查

> 调查对象：`data/runs/run-20261115-235549-927514`（20 品）。
> 方法：只读 artifact + SELECT pipeline.db + 读源码。所有结论标 🟢（代码已实现）/ 🔵（部分实现）/ ⚪（仅文档规划）。

---

## A. 无过闸候选（no_source）根因逐品

### A.1 代码事实

- 🟢 同一性闸 `identity_gate`（sourcing_agent.py:179-200）：候选按相似度降序，最多查 `max_checks=5` 个，**第一个 passed 即停（top-1 保留）**（sourcing_agent.py:196-199）。`SIM_REVIEW=0.80`（:36）、`SIM_AUTO=0.90`（:35）、`TOP_KEEP=5`（:37）、`MIN_SALES=30`（:34）。
- 🟢 图搜路径 `search_vl`（:299-353）：`pick_suppliers` 先按 sim≥0.80+销量≥30 过滤（:104-119）；若保留空或 top_sim<0.80 → 降级 `search_text`（:341-346）；文字搜也失败 → 返回图搜原始结果，`status="no_source"`（:347-350）。
- 🟢 文字搜路径 `search_text`（:216-240）：宽松阈值（销量≥30 即保留，sim 仅展示，:227-229），保留 `TOP_KEEP*2=10` 个进同一性闸（:233）。

### A.2 逐品表（数据源：sourcing.json offer_checks[].identity_status / raw_count / vl_keyword；sync_run 产物 source-selection.json）

图搜候选先经 pick_suppliers 的 sim≥0.80 预过滤，故 offer_checks 为空 = 图搜 top10 全部 sim<0.80 或无图。

| ozonId | mode | status | 图搜 offer_checks（sim/status） | 文字搜降级 | 根因 |
|---|---|---|---|---|---|
| 2392973700 | vl+image | no_source | []（raw 10 全 <0.80 被预过滤） | 已触发且失败 | 图搜 sim 全不过 0.80 + 文字搜无合格候选 |
| 1261136187 | vl+image | no_source | [] | 已触发且失败 | 同上 |
| 4593912607 | vl+image | no_source | [] | 已触发且失败 | 同上 |
| 2826168003 | vl+image | no_source | 0.846/0.839 均 rejected | 已触发且失败 | 图搜仅 2 候选均被同一性闸拒 + 文字搜失败 |
| 2241475675 | vl+image | no_source | 0.990/0.972/0.943/0.936/0.916 全 rejected | 已触发且失败 | **高相似全被 VL 同一性闸拒**（牙刷牙刷形态混淆类） |
| 1257623278 | vl+image | no_source | 1.000/0.991/0.968/0.967/0.947 全 rejected | 已触发且失败 | 同上（sim 1.0 仍被拒，说明闸判的是"不同商品"而非相似度不足） |
| 2222000092 | vl+image | no_source | 0.979/0.951/0.940/0.926/0.890 全 rejected | 已触发且失败 | 同上 |
| 5657075853 | vl+image | no_source | 0.994/0.921/0.883/0.828/0.812 全 rejected | 已触发且失败 | 同上 |

（另一类"页面显示暂未找到货源"的品是 review/auto，过闸了但不属本题。）

### A.3 "高相似被拒"与 top-1 即停是否少捞了货源

- 🟢 **本次 Run 没有证据表明 top-1 少捞**：审计 offer_checks 记录了每一个被对拍的候选。8 个 no_source 品里 5 个被查满 5 个候选**全部 rejected**（2241475675、1257623278、2222000092、5657075853、2826168003 只查到 2 个）——旧逻辑（查 5 个、保留所有通过者）在这些品上同样一个都捞不到。
- 🔵 **top-1 确实改变了过闸品的数量**：3281072878 查了 2 个（0.999 拒、0.987 过）只留 1 个；1934738087 查 3 留 1；旧逻辑会多留。但这属于有意收窄，不是漏捞。
- ⚠️ 局限：审计只覆盖 `max_checks=5`；若 1688 图搜 raw 10 中第 6-10 名可过闸，任何逻辑（新旧皆然）都看不到。另外 identity_gate 对 `missing_image` 候选直接跳过（:185-188），不消耗对拍次数。

---

## B. "需要补充商品规格"到底是什么

### B.1 规格的定义与判定顺序

- 🟢 **规格 = Ozon 商品的销售变体特征（颜色/尺寸/型号/数量），来自 Seerfar `/open-api/product/detail/variations/search/ozon` 接口**（ozon_specs.py:1-2 docstring、seerfar_client.py:151-158，每次 3 积分，seerfar_client.py:35）。
- 🟢 选源要求**严格匹配**：`select_source` 先把 Ozon 规格经 `normalize_specs` 归一化（中俄颜色字典 + 单位规整，spec_normalization.py:5-13、:32-72），再要求胜出 offer 的 SKU `sku_specs` 归一化后**全等**才 selected（source_selection.py:101-103）；未知词不翻译不猜测（spec_normalization.py:1 docstring）。
- 🔴 **判定顺序是根因：missing_ozon_specs 是 select_source 的第一个检查，先于货源检查**（source_selection.py:59-60：`if not ozon_specs: return _failure("need_confirm", "missing_ozon_specs", ...)`；no_identity_passed 检查在 :66-70）。sync_run 对每个 ok=True 的品都调用 select_source（sync_to_db.py:71-77），无货源品 specs 为空 → 一律先报 missing_ozon_specs，**把 no_source 的事实盖掉了**。这就是"没货源的品也报要补规格"的机制。

### B.2 为什么 20 品只有 3 品拿到规格

- 🟢 `ensure_specs` 只对 `_eligible`（有 identity_status=passed 货源）的品发起付费调用（ozon_specs.py:50-53），预算 20 请求/Run（seerfar_client.py:35 SPEC_MAX_RUN_CALLS=20），循环到额度用尽即 break（ozon_specs.py:93-94）。
- 过闸（有 passed 货源）的品共 10 个：3541410476、5703308420、718461919、1934738087、5112241758、3281072878、2762724421、1158591744、2806321116、1954804773。
- DB 证据（pipeline.db credit_log，SELECT）：
  - 本 Run 的 variations 调用只有 **6 次、18 积分**（credit_log id=18-23，created_at 23:57:50-53）：3541410476、5703308420、718461919、2762724421、1158591744、813611666。全部 HTTP 成功（有 cache 无 error）。
  - **预算 20 未触发**（6 < 20），也没有 CreditFuseError 记录。
  - 结果分类：3 个拿到规格（3541410476、718461919、1158591744，= ozon-specs.json 全部内容）；**3 个调了但没写规格**（5703308420、2762724421、813611666——要么目标变体不在第 1 页，要么 characteristics 归一化后不含 CANONICAL_KEYS 四键之一被丢，ozon_specs.py:13-31）；**4 个过闸品零调用记录**（1934738087、5112241758、3281072878、2806321116、1954804773 中除上述外——最可能是 ensure_specs 内层异常被吞：`except Exception: requests+=1; break`（ozon_specs.py:72-75）不打 credit_log，只打 stderr warn，Run 已 succeeded 无从复查）。
  - 结论分类：**未尝试（无过闸候选）= 10 品；API 调用成功但归一化/翻页未命中 = 3 品；疑似未记录的调用失败 = 4 品；预算上限 = 未触发**。
- ⚪ 另见：selection_runner.py:155 注释"旧 Run 重试不得新增付费规格查询"，:133 只有 source-selection.json 不存在时才 ensure_specs——本 Run 已有快照，retry 不会补规格。

### B.3 页面文案出处与"补充"入口

- 🟢 文案"需要补充商品规格后才能自动匹配货源"= `ISSUE_MESSAGES["missing_ozon_specs"]`，run_view.py:48。卡片阶段标签"需要补充规格"在 run_view.py:169-170。
- 🔴 **代码里不存在人工补规格的任何入口**：review_server.py 的 POST 只有 `/action`（图审过/打回/毙）与 `/api/selection-runs/<id>/retry`（:928-939）；retry 因 :133 的快照短路不会补规格，且仅限 state=failed（selection_runner.py:143-144，本 Run 是 succeeded）。无 CLI、无路由能手动写入 ozon-specs.json。⚪ "补充"动作只存在于文案暗示，属文档/文案先行。

---

## C. 选品完成后的衔接路径

### C.1 入库与推进

- 🟢 sync_run（sync_to_db.py:45-118）把 status=selected 的品从 scored 推到 sourced 并写 metrics.sourcing。**本 Run 20/20 都是 need_confirm，DB 里 20 条产品全部卡在 state=scored**（products id=101-120，SELECT 验证），advanced=0。
- 🔵 词级 `sync()`（sync_to_db.py:122-263）**品级商品不经过**——它只读全局 `data/candidates-*.json`/`sourcing-*.json`（:124-126），且其中的 trend/econ 是"假跳过"：有 sourcing 即直接 `to("checked", "sync 跳过：trend worker 未实现")`、`to("profitable", "sync 跳过：econ worker 未实现")`（sync_to_db.py:254-255）——不做检查直接放行（docs/research/ozon-next-step-priority.md:21-22、:53 已指出此污染）。品级 sync_run 不含这两个闸，只推进到 sourced 即停（:118 返回）。
- ⚪ trend/econ 闸本体：仅文档规划。seerfar_client 有 monthlySalesTrend 积分价（1 分）但无 wrapper；pricing.calc 本地可用但缺 categoryId 来源（ozon-next-step-priority.md:26-32）。

### C.2 sourced → listed 的实际可执行命令序列（存在，但需手工串联 + 手工推进状态）

状态机（pipeline.py:26-44）：sourced → checked → profitable → imaging → review_pending → approved → listed。品级 sync_run 只到 sourced；checked/profitable 无 worker，只能用 `python3 pipeline.py advance <pid> <to>` 手工推（pipeline.py:166-177，允许合法流转）。随后：

```bash
# 1) 手工（或等未来 worker）过闸：
python3 pipeline.py advance <pid> checked
python3 pipeline.py advance <pid> profitable
python3 pipeline.py advance <pid> imaging
# 2) 生图：content_agent 产出 spec，image_worker 按 spec 出 8 slot（均为 CLI，无路由）
python3 content_agent.py --query ... --title1688 ... --category-id ... --out data/specs/x.json
python3 image_worker.py --spec data/specs/x.json --image <1688图url> --out-dir data/gen/<offer_id>
# 3) 图审：产品需在 state=review_pending 且 metrics 有 assets_dir/spec_path
python3 pipeline.py advance <pid> review_pending
python3 review_server.py 8080   # 打开 /review（review_server.py:566-570 只列 review_pending/imaging 品），POST /action 通过 → approved
# 4) 上架（前置：state=approved + listing_edits 已保存）
python3 listing_worker.py --pid <pid>            # listing_worker.py:88-96 硬校验
python3 listing_worker.py --pid <pid> --dry-run  # 先演练
```

注意：imaging→review_pending 的自动推进只存在于词级 sync()（sync_to_db.py:257-259，依据 data/gen 目录存在）；品级路径没有等价逻辑，advance 到 imaging 后没有东西把它推进 review_pending（除手工）。🟢 各 worker 本体已实现且就绪；🔵 编排缺失。

### C.3 结果页/看板的衔接缺口

- 🟢 run 结果页完全只读：run_view.py:244 "只读结果，不会自动生图或上架"。每卡尾部的"趋势复核与收益检查将在你确认后继续"（run_view.py:237）**没有任何对应确认入口**——页面无按钮、无 POST 路由；唯一 POST 是 retry（仅 failed Run）与图审 /action。⚪ 该文案与 PRODUCT.md:32「付费趋势、生图、上架…必须确认后执行」呼应，但确认机制零实现。
- 缺口清单：① 无"确认继续"路由/按钮；② 无人工补规格入口（B.3）；③ 无 trend/econ worker，advance 靠 CLI 手敲；④ 品级路径无 imaging→review_pending 自动推进；⑤ /review 队列与品级 Run 无联动标记。

### C.4 设计意图 vs 现状

- ⚪ ROADMAP.md V1（:27-46）：目标是"一条命令从候选词跑出已上架商品卡，全程只有图审一次人工"；任务 3（trend_check）、任务 4（unit_econ）验收标准明确——**均未实现**（trend_check.py 已删除，见 ozon-next-step-priority.md:32）。任务 1/2/5/6/7（生图、状态机、文案、图审、上架）🟢 已实现。
- ⚪ PRODUCT.md:15 承诺"用户清楚知道下一步该做什么"：现状是下一步对用户不可见也不可操作（C.3），与承诺差距最大。

---

## 离线重放修正（2026-11-16，推翻 B.2 猜测）

用 seerfar_cache 真实响应 × ozon_specs 真实函数离线重放（/tmp/replay_specs.py，零积分）：

- **6/6 调用全部第 1 页 sku 精确命中，totalPages=1——翻页问题不存在**；B.2 “目标变体不在第 1 页”猜测被证伪。
- 3 品（5703308420/2762724421/813611666）：characteristics 结构返回但 **value 全为 null** → characteristics_to_specs 跳过所有项 → {}。不是“归一化后被丢”，是空值壳。
- 3 品“成功”提取的规格含**俄文原键**（如 Производительность, м3/час）：CANONICAL_KEYS 未命中时 fallback 保留原键（ozon_specs.py:27-28），与 1688 中文键严格匹配注定失败——“成功”也是无效成功。
- 12 品过闸（非 B.2 的 10 品），6 品零调用零缓存：最可能 SF.product_variations 抛异常被 except Exception 吞（ozon_specs.py:72-75），stderr 随进程重启丢失，无法确证异常类型。
- 结论：空值壳 + 归一化字典过窄 + 失败不可见三层叠加；PoC 成功是幸存者偏差（该品恰好有值且命中字典）。

### ru-RU PoC（2026-11-16，3 积分，run_id=poc-20261116-variations-ru-5703308420）

- 一手事实：variations 接口 clientLanguage 必须匹配 `zh-cn|ru-ru|en-us`（网关 400 响应体原文）；裸 "ru" 被拒，代码现行 zh-CN 合法。
- SKU 5703308420 用 ru-RU 重查：**value 仍全 null**，与 zh-CN 一致 → null 非翻译管线问题，是 Seerfar 上游缺值，任何语言都拿不到。该品无法从此接口获得规格，need_confirm 是正确行为。
- 待验证的替代源：`/open-api/product/detail/search/ozon`（商品详情接口）是否带 characteristics 值，可作缺值品的补规格候选（先查官方文档字段与积分价，再 PoC）。

### 已落地修复（2026-11-16，196 测试全绿）

- source_selection.select_source：货源检查（no_identity_passed/no_source）提前到规格检查之前，无货源不再被 missing_ozon_specs 盖掉。
- ozon_specs.ensure_specs：每品尝试结果原子写入 ozon-specs-report.json（status: ok/null_values/empty_specs/no_sku_match/call_failed/bad_response/budget_exhausted + error + requests），异常不再静默。
- 两项修复只影响新 Run（旧快照不重建，既定决策）。

---

## 一句话总结

本 Run 全军覆没的直接原因是一条链：**同一性闸拒掉高相似候选（8 品无货源）→ ensure_specs 只补过闸品且失败被吞（3/10 成功）→ select_source 把 missing_ozon_specs 排在第一位盖住 no_source（20/20 need_confirm）→ sync_run 无 selected 可推进（20 条全卡 scored）→ 结果页只读且无任何确认/补规格入口**。下游 worker（生图/图审/上架）齐备但只能 CLI 手工串联。
