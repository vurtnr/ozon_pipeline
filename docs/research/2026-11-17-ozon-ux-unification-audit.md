# Ozon Pipeline UX 统一性审计（只读）

- 日期：2026-11-17
- 审计方式：只读代码审计，primary source = 仓库代码本身，未修改任何代码
- 范围：`review_server.py`、`run_view.py`、`selection_view.py`、`selection_runner.py`、`source_selection.py`、`sync_to_db.py`、`sourcing_agent.py`、`imaging_queue.py`、`pipeline.py`、`pipeline.html`、`ui-sketch.html`
- 引用格式：`file:line`（行号为当前工作区快照）

---

## 1. 全部用户可见页面 / 路由

### 1.1 路由表（review_server.py）

GET 路由（`do_GET` 起于 review_server.py:1106）：

| 路由 | 行号 | 页面 | 模板来源 |
|---|---|---|---|
| `/` | review_server.py:1109 | 303 重定向 → `/select` | — |
| `/select` | review_server.py:1111 | 选品表单 | `SV.render()`（selection_view.py:269-294） |
| `/selection/<run_id>` | review_server.py:1118 | 热销榜单 + 人工挑选 | `SV.render_hot_page()`（selection_view.py:296-333） |
| `/runs` | review_server.py:1125 | 选品记录列表 | `SV.render_runs()`（selection_view.py:335-353） |
| `/runs/<id>/log` | review_server.py:1128 | 选品日志 | `SV.render_log()`（selection_view.py:355-372） |
| `/board` | review_server.py:1135 | 流水线看板 | review_server.py 内联 `board()`（review_server.py:514-549） |
| `/review` | review_server.py:1137 | 图审队列 + 详情 | review_server.py 内联 `review()`（review_server.py:804-945） |
| `/run/<id>` | review_server.py:1201 | 选品任务结果（只读 + 生图按钮） | `RV.render_run()`（run_view.py:326-365） |
| `/product/<id>` | review_server.py:1205 | 单品 trace（events + reviews） | review_server.py 内联 `trace()`（review_server.py:948-984） |
| `/media/<f>` | review_server.py:1207 | data/gen 生成图（PNG 直出，防穿越 review_server.py:1210-1211） | — |

共 **9 个 HTML 页面**（不含 `/` 重定向与 `/media` 二进制）。全部页面共用 `page()` 壳（review_server.py:368-497），壳内注入统一 `CSS`（review_server.py:45-186）与 4 个模态框 HTML（zoom/slot7modal/kitmodal/regenmodal，review_server.py:419-447）+ 编辑器大模态 `EDITOR_HTML`（review_server.py:189-229）。

另有 2 个**静态文档页不被服务器托管**：`pipeline.html`（流程文档，仓库根目录直接打开）与 `ui-sketch.html`（审核台 v1 线框，review_server.py:12 注明"布局按此实现"）。

### 1.2 CSS 来源与主题变量

| CSS 套 | 位置 | 说明 |
|---|---|---|
| ① 主壳 CSS | review_server.py:45-186（`:root` 变量 46-47） | 全部 9 页共享；定义 `.tag/.t-*`、`.modal`、`.zoom`、`.qitem`、`.kv`、`.slot`、`.actions button`、编辑器样式 |
| ② run_view STYLE | run_view.py:15-36 | `.run-card/.run-table/.run-offer` 等；**不定义变量，直接消费 `var(--border)` 等**（依赖宿主页注入，run_view.py:15-36），另在 render_run 里追加一段内联 `<style>` 定义 `.run-stage/.btn-imagine`（run_view.py:358-362） |
| ③ selection_view STYLE | selection_view.py:11-56 | `.selection-shell/.selection-form/.hot-table/.lightbox`；同样只消费不定义主题变量；自带一套独立按钮 `.selection-submit/.btn-secondary`（selection_view.py:31-38） |
| ④ pipeline.html | pipeline.html:9-42 | 静态文档，`:root` 变量与主壳**逐值相同**（pipeline.html:10-13 ≡ review_server.py:46-47） |
| ⑤ ui-sketch.html | ui-sketch.html:8-41 | 线框稿，`:root` 变量同样是第三份拷贝（ui-sketch.html:9-12） |

**主题变量只有一套值**（`--bg:#0f1115 --card:#1a1d24 --card2:#22262f --border:#2e3440 --text:#e6e8ec --dim:#9aa3b2 --accent:#4f8cff --green:#34c759 --yellow:#ffb340 --red:#ff5f57 --purple:#b48cff`），但**物理拷贝了 3 份**（review_server.py:46-47、pipeline.html:10-13、ui-sketch.html:9-12），run_view/selection_view 隐式依赖宿主。字体主壳为 `-apple-system,"PingFang SC",sans-serif`（review_server.py:49），静态两页多 `"Microsoft YaHei"`（pipeline.html:15、ui-sketch.html:14）。

### 1.3 风格割裂点清单

1. **3 套活跃 CSS + 2 份静态拷贝**（见 1.2 表）。
2. **4 套按钮体系**：
   - 审核三动作大按钮 `.actions button.ok/.re/.kill`（review_server.py:86-91，绿/黄/红实底）；
   - 选品表单按钮 `.selection-submit/.btn-secondary`（selection_view.py:31-38，accent 实底/描边）；
   - 结果页生图按钮 `.btn-imagine`（run_view.py:359-362，card2 描边）；
   - 编辑器/模态杂按钮 `.calcbtn`（review_server.py:128）、`.save`（review_server.py:127）、`.modal .go`（review_server.py:147）、`.reason .confirm/.cancel`（review_server.py:83-84）——尺寸圆角各不相同（8px/6px/10px）。
3. **2 套图片放大实现**：review 壳 `.zoom` 遮罩（review_server.py:155-158 + JS `zoom()` review_server.py:400-401）与 selection 热销榜 `.lightbox`（selection_view.py:51-53 + `openLightbox()` selection_view.py:166-180）。后者有 Escape 键与 aria（selection_view.py:172-178），前者没有；类名、z-index（99/99 相同）重复造轮子。
4. **徽章词汇三套并存**（详见 §4）：board 页 `STATE_CN`、结果页 `STAGE_LABELS`、review 队列标题各说各话。
5. **导航壳分叉**：`page()` 对 `select/runs` 走"简单壳"（不同 topbar 文案 "Ozon 运营助手" vs "🛂 审核台"，3 个 tab；review_server.py:371-373），其余页面走 4 tab + 2 个 `pointer-events:none` 占位 tab（"🗂 类目首验""🎬 视频审"，review_server.py:387-389）。
6. **表格风格**：selection_view `.hot-table`（selection_view.py:43-49）vs run_view `.run-table`（run_view.py:23-28）两套相似但独立的表格样式。

---

## 2. 交互现状

### 2.1 模态框 / lightbox / 图片放大

| 模态 | HTML 位置 | 打开/关闭 JS | 提交 |
|---|---|---|---|
| `.zoom` 单图放大 | review_server.py:419-421 | `zoom(src)` review_server.py:400-402；点击遮罩关 | 无（纯查看） |
| `#slot7modal` 规格尺寸人工输入 | review_server.py:422-434 | `openSlot7/closeSlot7` review_server.py:452-454 | fetch POST `/slot7?ajax=1`（review_server.py:468-481 → 路由 1267-1279） |
| `#kitmodal` slot9 套装确认 | review_server.py:435-442 | `openKit/closeKit` review_server.py:455-457 | fetch POST `/kit9`（review_server.py:456-466 → 路由 1280-1285） |
| `#regenmodal` 单图重生 | review_server.py:443-447 | `openRegen/closeRegen` review_server.py:404-410 | fetch POST `/api/slot-regen`（review_server.py:440-451 → 路由 1256-1266），成功后 `location.reload()`（review_server.py:450） |
| `#editmodal` 上架编辑器（大模态 720px 分 section） | review_server.py:189-229 | `openEditor()` EDITOR_JS review_server.py:238-247 | fetch `/api/editor-data`、`/api/attr-values`、`/api/shipping`、`/api/price`、`/edit`（review_server.py:250-318） |
| `.lightbox` 热销榜图片放大 | 动态创建 | selection_view.py:166-180（Escape 支持） | 无（纯查看） |

模态关闭统一走"点击遮罩自身 classList.remove('on')"模式（如 review_server.py:189、443）。slot7/slot9/regen 三个模态 JS 结构几乎相同（open→disabled→fetch→err→redirect），可抽象为一个通用确认-提交模态。

### 2.2 JS 轮询模式

| 位置 | 轮询端点 | 间隔 | 退出条件 |
|---|---|---|---|
| run_view `RUN_STAGE_SCRIPT` | run_view.py:282-323 | 3s（run_view.py:306） | 所有卡进入 terminal 集（`review_pending/dead/approved/listed/done`，run_view.py:288）；网络错误视为仍活跃（run_view.py:307） |
| selection_view `HOT_SCRIPT` poll | selection_view.py:206-230 | 1s（selection_view.py:222） | state ∈ succeeded（跳 `/run/`，205）/failed（显示重试 211-214）/awaiting_selection（加载榜单 215-219） |
| `/review`、`/board`、`/product/<id>` | **无轮询** | — | 靠模态动作后 `location.reload()`（review_server.py:450）或 `location.href` 跳转（review_server.py:317、465、480）整页刷新 |

轮询徽章文案在 run_view.py 内**重复定义两份**：Python `STAGE_LABELS`（run_view.py:258-262）与 JS `LABELS`（run_view.py:283-286），改词要改两处。

### 2.3 表单提交方式

- **fetch + JSON**（主流）：选品启动（selection_view.py:66-77 → POST `/api/selection-runs`）、确认找货（selection_view.py:246-261 → POST `/approve`）、重试（selection_view.py:234-243 → POST `/retry`）、生成素材/重试生图（run_view.py:310-320 → POST `/api/products/<pid>/imagine`，带 `confirm()` 二次确认 run_view.py:311）、三个图模态、编辑器全家桶。
- **传统 form POST + 303 重定向**：仅审核三动作 `/action`（review_server.py:894-929 表单 → 路由 review_server.py:1296-1320，成功后 redirect `/review` 或 `/review?regen=<pid>`）；`/slot7` 保留非 ajax 兜底（review_server.py:1273-1279 直出 HTML）。
- flash 消息靠 query string 回传（`?ok=1`、`?edited=1`、`?regen=<pid>`，review_server.py:1139-1148）。

---

## 3. 流程接线

### 3.1 selection_runner.py:141 `IQ.run_queue` 的调用上下文

调用链：POST `/api/selection-runs/<id>/approve`（review_server.py:1225-1229）→ `SR.confirm_selection()`（selection_runner.py:187-210）。confirm_selection 在持锁完成 `SFP.approve`（写 sourcing-approved.json + 入库 scored，selection_runner.py:197）与状态写入后，**启动后台 daemon 线程** `_execute_sourcing`（selection_runner.py:203-206）立即返回 JSON——**同步部分只做校验与勾选入库，找货+生图全程异步**。`_execute_sourcing` → `_sourcing_phase`（selection_runner.py:135-143）：`SA.run(run_id)`（1688 图搜写 sourcing.json）→ `SYNC.sync_run(run_id)`（选源入库 sourced）→ **`IQ.run_queue(run_id)`（selection_runner.py:141，串行自动生图队列）** → 状态 succeeded。`IQ.run_queue`（imaging_queue.py:148-163）对该 run 全部 `state='sourced'` 品逐个同步调用 `imagine_product`（imaging_queue.py:162 `return [imagine_product(pid) for pid in pids]`），单品失败隔离留痕不阻断整 Run（imaging_queue.py:2 模块注释）。另一触发口 POST `/api/products/<pid>/imagine`（review_server.py:1241-1255）在 HTTP handler 里开 `threading.Thread(target=IQ.imagine_product, ...)`（review_server.py:1251）。

### 3.2 sourcing.json 的 suppliers 结构（真实样例）

文件由 `sourcing_agent._run_tasks` 写出（sourcing_agent.py:419-427，`data/runs/<run_id>/sourcing.json`）。顶层为 list，每项 keys：`query / ozonId / ozonImage / ok / mode / suppliers / raw_count`（实测 run-20261117-171350-557712）。suppliers 字段由 `_supplier()`（sourcing_agent.py:79-91）构造：

```json
{
  "title": "跨境户外暴力风扇小型手持小风扇高速吹吸尘器户外露营吹风机风扇",
  "price": 33.0,
  "soldCount": 700,
  "yxIndex": 4.23,
  "similarity": 0.79723217,
  "supplier": "广州萱怡贸易商行(个人独资)",
  "quantityBegin": 1,
  "url": "https://detail.1688.com/offer/1035126023913.html?&object_id=1035126023913",
  "imageUrl": "https://cbu01.alicdn.com/img/ibank/O1CN01ojxtsb2CoDZ6NK8Pm_!!2219530318520-0-cib.jpg",
  "sku_id": 6218408970973
}
```

- **排除原因不在 suppliers 里**：整条查询失败时该项 `ok:false` + `error` 字符串（如 "1688 AppKey 已过期"，selection_runner.py:124-126 据此生成日志失败明细）；货源被选源淘汰的原因在配套 `source-selection.json`：`status ∈ selected/no_source/need_confirm/query_failed` + `issues:[{code,message}]`（source_selection.py:48-52），code 全集见 run_view `ISSUE_MESSAGES`（run_view.py:40-54，如 `similarity_below_threshold`、`no_single_piece_moq`、`sku_conflict`）。选源规则：sim≥0.70 且单件起订取最低价 offer（source_selection.py:19-20 `SIM_MIN=0.70 / SELECTION_RULE`）。
- 写入点：`sourcing_agent.run(run_id)`（sourcing_agent.py:441-443）读 `sourcing-approved.json` 任务清单 → `search_trace`（sourcing_agent.py:96-117，纯图搜全量轨迹，原始响应另存 `image-search-trace/<ozonId>.json`，sourcing_agent.py:421-427）。

### 3.3 metrics.sourcing 写入点

`metrics["sourcing"]` 只由 sync_to_db 写入 DB，共 3 处：

1. **sync_run（品级 Run 主路径）** sync_to_db.py:112-121：按 `source-selection.json` 的选中 offer 写 `{price_cny(=offer_unit_price_cny), sold_count, offer_id, sku_id, image_url, url(=offer_url), quantity_begin, matched_specs, sku_purchase_price_cny}`，同时 scored→sourced（sync_to_db.py:122-127）。
2. **sync()（旧词级路径）** sync_to_db.py:164-169：取 `suppliers[0]`（top1），写 `{price_cny, sold_count, offer_id, image_url, url}`。
3. **gen 目录对齐修正** sync_to_db.py:188-192：当资产目录名对应另一 supplier 时改写 sourcing 对齐 offer。

即 **offer_id/url/image_url 由 sync_to_db 从 sourcing.json + source-selection.json 派生**，view 层只读不写。

### 3.4 run_view._sourcing / _source 展示字段 vs review 页

- **run_view `_sourcing`（run_view.py:155-181）展示多货源**：优先 `offer_checks` 中 identity_status=passed，否则 `suppliers` 前 **5** 条（run_view.py:161-162），且强制把选中 offer 插入列表防跌出（run_view.py:164-172）。每个 offer 卡（`_offer`，run_view.py:96-131）：缩略图 imageUrl、标题超链接 url、同一性状态 tag（t-info）、价格/销量（soldCount）/起订量（quantityBegin）/相似度（similarity）/发货时效（shippingTime）/现货信息（stockAmount）/货源选择（已选中/未选中/需要人工确认）。`_source`（run_view.py:67-68）只显示"市场数据采集时间 fetched_at"。`_selection`（run_view.py:140-153）展示匹配规格/货源报价/起订量/所选规格采购价/包装重量/包装尺寸（毫米）/采集时间。
- **review 页只展示单货源**：kv 行 "1688 货源"＝`¥{price_cny} · 月销 {sold_count} · offer 链接`（review_server.py:877-882），无相似度/起订量/多货源对比；编辑器初始成本取 `sourcing.price_cny`（review_server.py:1022）；生图原图取 `sourcing.image_url`（review_server.py:647、710、756）。
- 结论：**结果页已有多货源 UI，审图页未复用**——统一 UX 时审图页货源区可复用 run_view `_offer` 卡片数据源（selection JSON 仍在 run 目录）。

---

## 4. 状态徽章词汇表（面向用户的状态词全集）

**STAGE_LABELS（run_view.py:258-262，结果页徽章；JS 副本 run_view.py:283-286）**：
`sourced=待生图、checked=生图排队、profitable=生图排队、imaging=生图中、review_pending=待审图、approved=已通过、listed=已上架、dead=已毙`；特判 `imaging+失败=生图失败`（run_view.py:268-271）。

**STATE_CN（review_server.py:323-325，board 看板列头）**：
`discovered=① 发现、scored=① 选品、sourced=② 找货、checked=③ 趋势、profitable=④ 算账、imaging=⑥ 生图、review_pending=👤 待审`；GATE_CN 闸门副标（review_server.py:326-328）：`六维漏斗 / 1688 图搜 / 防促销脉冲 / 含推广准备金 / $0.5/张 / 唯一人工闸`。

**review 页 queue 标题**（review_server.py:849-852）：`待审队列 · imaging →【待审】（N）`、`🔁 生图阶段 · imaging（N）`、`空闲（未在生图）/生图中/生图失败：…`（review_server.py:837-843）。

**review 详情头部 tag**（review_server.py:872-884）：`imaging → 待审`、`利润为正`（t-ok）、`✏️ 已编辑·已确认`（t-manual）、`⚠ need_confirm（机械校验未过）`（review_server.py:831）。

**决策词 DECISION_CN（review_server.py:329）**：`approve=✅ 通过、regenerate=🔁 打回重生、kill=❌ 毙品`；按钮副文案（review_server.py:899-901）：`→ 进上架队列（listed）/复用规格重出图 · $0.5/张 / → dead · 死因反哺阈值`；死因枚举 `KILL_REASONS`（pipeline.py:102）：`图片质量/商品形变/功能虚构/文案错误/侵权风险/利润不足/其他`。

**select 流程阶段文案（selection-status.json message，经 poll 显示）**：`正在准备选品`（selection_runner.py:228）、`正在分析商品`（selection_runner.py:150）、`热销榜单已生成，请挑选需要找货的商品`（selection_runner.py:155）、`正在匹配货源`（selection_runner.py:137、192）、`正在生成素材`（selection_runner.py:140）、`选品完成`（selection_runner.py:142）、`任务已中断，请重新尝试`（selection_runner.py:70）、失败文案 `_failure_message`（selection_runner.py:172-178）：`今日选品积分已用完…/选品接口限流…/选品暂时未完成…`。

**结果页 `_stage` 候选阶段词（run_view.py:211-228）**：`已匹配货源/需要补充规格/需要人工确认/找货失败/暂未找到货源/正在评估商品/正在匹配货源/需要人工确认 · 相似度较低`；同一性词 `IDENTITY_LABELS`（run_view.py:33-37）：`一致性检查通过/一致性检查未通过/缺少货源图片，未检查一致性/同一性由人工审图核对`；flag 词 `FLAG_LABELS`（run_view.py:27-32）。

**割裂点（同一状态多词）**：`sourced`＝board "② 找货" vs 结果页 "待生图"；`review_pending`＝board "👤 待审" vs 结果页 "待审图" vs 队列标题 "imaging →【待审】"；`imaging`＝board "⑥ 生图" vs 结果页 "生图中"；`checked/profitable` 在 board 是独立闸（③ 趋势/④ 算账）在结果页合并为 "生图排队"。数字编号 ①②③④⑥ 不连续（无 ⑤）。

---

## 5. 可复用资产

### 5.1 CSS 变量表（review_server.py:46-47，唯一权威值）

```
--bg:#0f1115  --card:#1a1d24  --card2:#22262f  --border:#2e3440
--text:#e6e8ec  --dim:#9aa3b2  --accent:#4f8cff
--green:#34c759  --yellow:#ffb340  --red:#ff5f57  --purple:#b48cff
```

### 5.2 类名清单

- **tag 体系**：`.tag` + `.t-ok/.t-warn/.t-bad/.t-info/.t-manual`（review_server.py:54-60；pipeline.html:24-29 与 ui-sketch.html:22-27 同款拷贝）——五色语义徽章，全站通用。
- **卡片**：`.card`（review_server.py:164-165）、`.run-card/.run-offer/.run-offer-head/.run-offer-thumb`（run_view.py:19-34）、`.mini`（board 小卡，review_server.py:76-79）、`.qitem/.qitem.on/.qitem .t/.qitem .m`（review_server.py:106-110）、`.col`（看板列 review_server.py:68-75）。
- **按钮**：`.actions button.ok/.re/.kill`（review_server.py:87-91）、`.calcbtn/.save`（review_server.py:127-128）、`.modal .go`（review_server.py:147-148）、`.selection-submit/.btn-secondary`（selection_view.py:31-38）、`.btn-imagine`（run_view.py:359-362）、`.reason .confirm/.cancel`（review_server.py:83-84）。
- **表格**：`.run-table`（run_view.py:23-28）、`.hot-table`（selection_view.py:43-49）、`.kv .row`（review_server.py:112-117，detail 键值行）。
- **模态/遮罩**：`.modal/.modal.on/.modal .box`（review_server.py:138-145）、`.zoom`（review_server.py:155-158）、`.lightbox`（selection_view.py:51-53）、`.slot7/.kit/.regen` 三个模态共用 `.box`（360px，review_server.py:139）与 `.editbox`（720px，review_server.py:167）。
- **布局**：`.app/.topbar/.tabs/.rl/.queue/.detail/.detail-grid/.slots(.nine)/.slot`（review_server.py:60-105、118-125）、`.selection-shell(.wide)/.selection-form`（selection_view.py:13-22）、`.board`（review_server.py:67）。

### 5.3 可复用 JS

- `zoom(src)` 图片放大（review_server.py:400-402）与更完善的 `openLightbox`（selection_view.py:166-180，含 Escape/aria）——统一时可取后者。
- 三个"确认-提交"模态的 open/close/fetch/error/disabled 模式（review_server.py:404-481）——可直接抽通用模态 helper。
- 轮询框架两套：`RUN_STAGE_SCRIPT`（带 terminal 集与按钮显隐，run_view.py:282-323）与 `HOT_SCRIPT poll`（带 retry/错误降级，selection_view.py:206-243）。
- fetch+URLSearchParams+JSON 错误处理惯例（如 selection_view.py:91-101 `request()` 包装）。

---

## 6. 约束核对：核心引擎（UX 升级不应触碰）与现有 seam

### 6.1 核心业务流程（禁改清单）

| 模块 | 关键函数/逻辑 | 位置 |
|---|---|---|
| 选源引擎 | `select_source`（sim≥0.70、moq=1、最低价；`SIM_MIN/SELECTION_RULE`） | source_selection.py:19-20、52-88 |
| 状态机 | `record_review`（approve→approved / regenerate→imaging / kill→dead）+ `TRANSITIONS` 校验 | pipeline.py:202-217、cmd_advance pipeline.py:132-143 |
| 死因枚举 | `KILL_REASONS` | pipeline.py:102 |
| 生图队列 | `imagine_product`（状态守卫、`_IN_FLIGHT` 去重、`_advance` CAS）、`run_queue` 串行 | imaging_queue.py:40-146、148-163、`_advance` imaging_queue.py:22-28 |
| 生图 worker | `generate_slots`（image_worker.py，slot7/9/regen 均以 subprocess 或直调复用） | review_server.py:673-676、723-726、789-791 |
| 找货 agent | `sourcing_agent.run/search_trace/_supplier`（1 QPS 节流 sourcing_agent.py:41-49） | sourcing_agent.py:96-117、441-443 |
| 入库桥 | `sync_run`（选源快照→metrics.sourcing→scored→sourced；no_source→dead） | sync_to_db.py:72-135、104-112 |
| 定价 | `pricing.calc/commission_tiers/logistics_class/shipping_options` | review_server.py:1032-1050 调用，pricing.py |
| 选品编排 | `start_selection/confirm_selection/retry_selection`（锁 + 后台线程 + status 文件原子写） | selection_runner.py:187-250、`_write_status` selection_runner.py:31-43 |

⚠️ 灰色地带（引擎与视图混合，改 UX 需谨慎）：`review_server.gen_slot7/gen_slot9/regen_slot`（review_server.py:633-802）本质是"写 spec + 触发 image_worker + 更新 metrics"的业务动作，只是恰好长在 view 文件里；`IQ._IN_FLIGHT` 被 view 层直接读（review_server.py:838、1177；run_view.py:269）——UX 统一时建议封装为 `IQ.is_in_flight(pid)` 之类的只读 seam 而不是改其内部。

### 6.2 view ↔ engine 现有 seam（API 端点清单）

**GET JSON**：
- `/api/products/<pid>/stage`（review_server.py:1163-1178）→ `{state, imaging_error, imaging_active}`（轮询用）
- `/api/selection-runs/<id>`（review_server.py:1191-1200）→ `SR.get_selection_status`
- `/api/selection-runs/<id>/candidates`（review_server.py:1179-1190）→ `SR.selection_candidates`
- `/api/editor-data?pid=`（review_server.py:1150-1153）、`/api/attr-values?pid&attr&q=`（review_server.py:1154-1158）、`/api/shipping?purchase&weight`（review_server.py:1159-1162）

**POST JSON**：
- `/api/selection-runs`（启动）/`/retry`/`/approve`（review_server.py:1218-1240）
- `/api/products/<pid>/imagine`（review_server.py:1241-1255，线程化）
- `/api/slot-regen`（review_server.py:1256-1266，阻塞）
- `/slot7`（ajax 双模式，review_server.py:1267-1279）、`/kit9`（review_server.py:1280-1285，阻塞）
- `/api/price`（review_server.py:1286-1292）、`/edit`（review_server.py:1293-1295）
- `/action`（form POST + redirect，review_server.py:1296-1320）

**库级 seam（view 直调 engine 函数）**：`SV.render*`（4 页）、`RV.render_run`（run_detail review_server.py:1085-1090）、`SR.active_selection/get_selection_status/list_selections/selection_log/selection_candidates`（review_server.py:1112-1134）、`IQ.imagine_product/_IN_FLIGHT`、`P.record_review/_event/conn`、`LE.get_edits/save`、`OC.get_attributes/get_attr_values`、`pricing.*`。

**统一 UX 的推荐做法**：只动 `CSS` 常量（review_server.py:45-186）、`run_view.STYLE/STAGE_LABELS/RUN_STAGE_SCRIPT`、`selection_view.STYLE/SCRIPT` 与各页 HTML 字符串；词汇表收敛为单一 `STAGE_LABELS` 源（Python 常量 + `json.dumps` 注入 JS，消掉 run_view.py:258-262 vs 283-286 双份）；所有端点契约保持不变。

---

## 附：审计方法备注

- 路由表、CSS、模态、轮询、提交方式均从源码逐行核对；sourcing.json / source-selection.json 样例取自 `data/runs/run-20261117-171350-557712/`（真实运行产物）。
- `pipeline.html` / `ui-sketch.html` 为静态文档（不被 review_server 托管，仅被 review_server.py:12 注释引用），其 CSS 仅作风格对照。
