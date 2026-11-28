# ozon-pipeline 桌面化（Tauri + TypeScript）迁移研究报告

- 日期：2026-11-22
- 研究对象：本仓库 HEAD `e4ccdb0`（2026-11-18 02:53:49 +0800），及相邻仓库 `../deepseek-harness`（HEAD `190ac6367e2`，2026-11-18 02:51:11 +0800，其 `packages/extensions/ozon-robot` 存在未提交工作区改动）
- 方法：以现行源码为一手事实来源；`.ua`/`.codegraph` 产物只作导航，其声明逐项与源码比对；Tauri 结论引用官方文档（v2，域名 tauri.app）。未读取 `.env` 的任何值，仅记录 `config.py` 中声明的变量名与用途。
- 本文位置遵循仓库既有研究文档约定（`docs/research/`，kebab-case 命名）。

---

## 0. 核心结论（先读）

1. **业务形态**：这是一个“本地单机 Web 应用”——`review_server.py`（1636 行）用 stdlib `http.server` 起在 `127.0.0.1:8080`，浏览器访问；`pipeline.db`（SQLite）是唯一事实源，14 态状态机驱动 选品→找货→生图→审图→上架 全流程。零框架、零前端构建，页面为服务端拼 f-string HTML + 原生 fetch JS。
2. **Python 业务核 9178 行/33 个模块、366 个测试**，其中付费与外部写入路径（Seerfar 积分熔断、packy 生图、OSS 上传、Ozon `/v3/product/import` 发布）**只有 Python 实现**。
3. **旧决策核实（Main 补充约束）**：`docs/ozon-harness-execution-plan.md:7` 与 `docs/research/ozon-deepseek-harness-migration-feasibility-plan.md:6` 确有“全部业务迁 harness 原生 TypeScript、不运行 Python bridge”的用户决定，且 Python bridge 已被删除。相邻 `deepseek-harness/packages/extensions/ozon-robot`（18 个 src 模块、5038 行 TS、244 个测试用例、版本 0.1.5-rc.2）**真实存在且大部分是纯 Node 模块（无 harness 运行时耦合）**，但其覆盖面只有：只读状态、原生定价、离线选源决策 `evaluateSourcing`、选品工作台队列与卖家数据结构；**在线链路（Seerfar 热销拉取、1688 图搜、LLM 文案、生图、OSS、Ozon 发布、审图台）没有任何 TS 对等实现**。该决策针对“迁入 deepseek-harness 浏览器 agent 工作台”，不是桌面打包决策，对 Tauri 需重新裁定（见 §9、§10）。
4. **最小迁移路径（建议，§11）**：Tauri 壳 + Python sidecar（PyInstaller 打包 `review_server.py` 全家桶）保功能完整度；同时把 ozon-robot 的纯 TS 模块（定价/选源决策）作为原生迁移的第一批资产复用。两条路线的比较与风险见 §10——不默认保留 Python，也不默认原生 TS。
5. **密钥红线**：`.env` 现在 import 时进 `os.environ`（[config.py:5-13](../../config.py#L5-L13)），12 个变量名见 §5。Tauri 打包时**绝不可**把 `.env` 打进安装包资源；官方无 dotenv 特性，密钥应走运行时输入 + OS 级安全存储（官方 stronghold 插件）。

---

## 1. 研究方法与一手来源

| 来源 | 位置 | 用途 |
|---|---|---|
| Python 源码 | 仓库根 33 个 `*.py` | 事实基准 |
| 测试 | [tests/](../../tests)（41 文件，366 个 `def test_`） | 覆盖面证据 |
| 产物① | `.ua/knowledge-graph.json`（731 nodes / 1410 edges / 193 files） | 声明，逐项复核 |
| 产物② | `.codegraph/codegraph.db`（nodes 1891 / edges 4971） | 声明，逐项复核 |
| 历史决策 | [docs/ozon-harness-execution-plan.md](../ozon-harness-execution-plan.md)、[docs/research/ozon-deepseek-harness-migration-feasibility-plan.md](ozon-deepseek-harness-migration-feasibility-plan.md) | 旧决策与其实施现状 |
| 相邻实现 | `../deepseek-harness/packages/extensions/ozon-robot/` | 原生 TS 可复用度 |
| Tauri 官方文档 | 见 §10 各 URL | 外部一手来源 |

Python 运行时：本机 3.13.9；代码使用 `str | None` 联合类型等语法，要求 ≥3.10 [推断：由语法特性得出]。核心业务模块直接第三方依赖为 `oss2`（[listing_worker.py:24](../../listing_worker.py#L24)）与 `Pillow`（[text_overlay.py](../../text_overlay.py)，测试另用）；vendor 的 1688 CLI 另声明 `requests>=2.28.0`、`keyring>=25.0`、`Pillow>=10.0.0`（[requirements.txt](../../vendor/1688-product-find/requirements.txt)）。其余核心模块使用 stdlib（`urllib`、`sqlite3`、`http.server`、`threading`、`subprocess`）。

---

## 2. 产物复核：声明 vs 源码

### 2.1 `.ua`（understand-anything）——**新鲜、可信，但只是摘要**

- [meta.json](../../.ua/meta.json)：`analyzedAt 2026-11-21T16:22:58Z`，`gitCommitHash e4ccdb0` 与本仓库 HEAD **一致** → 产物与源码同代。
- knowledge-graph.json：731 节点（515 function / 114 document / 80 file / 19 class）、1410 边（contains 534 / documents 268 / exports 203 / imports 150 / tested_by 89 / calls 81 / related 78）；9 层分层与 15 站导览（“核心状态机与统一配置”→“审核工作台：HTTP 总入口”→“测试体系与质量闸门”等）。
- 抽查 16 个 file 节点的 summary（pipeline/review_server/selection_runner/sourcing_agent/content_agent/image_worker/imaging_queue/listing_worker/ozon_client/seerfar_client/sync_to_db/pricing/config/listing_view/run_view），**全部与源码 docstring 及实现一致，未发现失真**。例：`file:seerfar_client.py` 摘要所述“日熔断 500、单 Run 10 次、24h 参数缓存、2s 串行限速、429 有界退避”逐项对应 [seerfar_client.py:35-39](../../seerfar_client.py#L35-L39)。
- 结论：`.ua` 可作为导航与结构清单使用；细节仍以下列源码行号为准。

### 2.2 `.codegraph/codegraph.db` ——**陈旧且自相矛盾，勿作事实来源**

- `project_metadata` 表：`index_state=complete`、`indexed_with_version=1.5.0`，时间戳 `1794486686022` = **2026-11-12 12:31:26**，早于 HEAD（2026-11-18）与多数 11-15 后新增模块。
- 但 `files` 表共 84 条，**又包含** 2026-11-15 之后创建的 `selection_runner.py`、`sourcing_agent.py`、`sync_to_db.py` 等，还混入 10 条 `.ua/.trash-*/tmp/*.cjs` 临时脚本；DB 文件 mtime 为 2026-11-21 23:34。即：库被重建过，但元数据时间戳停留旧值——**产物内部不一致**。
- nodes 1891 / edges 4971（calls 2329 / contains 1807 / references 596 / imports 162 / instantiates 77）。
- 结论：调用关系图可参考方向，任何结构性结论以源码 grep/阅读复核为准（本文所有行号均来自源码）。

### 2.3 `.ua/intermediate/scan-result.json`

项目级扫描快照（languages：docx/html/json/markdown/python/txt/webp；frameworks 为空），仅作文件清单，无额外结论。

---

## 3. 项目结构与模块职责

按 `.ua` 九层归类 + 源码复核（行数为 `wc -l`）：

| 层 | 模块（行数） | 职责（源码依据） |
|---|---|---|
| 总入口/集成 | `review_server.py` (1636) | 本地 Web 审核台总入口：5 tab（选品/选品记录/流水线/图审/商品与上架）+ 全部 JSON API；`ThreadingHTTPServer(("127.0.0.1", port))` [review_server.py:1636](../../review_server.py#L1636)，docstring 见 [1-21](../../review_server.py#L1-L21) |
| 状态机 | `pipeline.py` (237) | SQLite `data/pipeline.db` 唯一事实源；`TRANSITIONS` 14 态合法流转表 [pipeline.py:26-42](../../pipeline.py#L26-L42)、`SCHEMA` [44-98](../../pipeline.py#L44-L98)、审核写入 `record_review` [202-218](../../pipeline.py#L202-L218)、CLI init/add/advance/kill/list [10-15](../../pipeline.py#L10-L15) |
| 配置 | `config.py` (27) | import 时读 `.env` → 模块级常量；缺必填键启动即 KeyError [config.py:14-17](../../config.py#L14-L17) |
| 选品 | `selection_input.py` (129)、`select_from_pool.py` (231)、`selection_policy.py` (84)、`ranking.py` (145)、`selection_runner.py` (251)、`selection_view.py` (348)、`run_view.py` (656) | 中文表单解析（含汇率获取 `EXCHANGE_RATE_URL` [selection_input.py:105](../../selection_input.py#L105)）→ Seerfar 热销池筛选 → 后台 run 编排（daemon 线程 [selection_runner.py:206](../../selection_runner.py#L206)）→ 中文只读结果页 |
| 找货/选源 | `sourcing_agent.py` (472)、`source_research.py` (167)、`source_selection.py` (107)、`offer_detail.py` (252)、`seerfar_client.py` (175) | 1688 图搜（vendor skill 子进程 [sourcing_agent.py:31-32,57](../../sourcing_agent.py#L57)）、确定性选源、Seerfar API（积分台账+熔断+缓存 [seerfar_client.py:1-12](../../seerfar_client.py#L1-L12)） |
| 内容/生图 | `content_agent.py` (494)、`image_worker.py` (382)、`imaging_queue.py` (317)、`text_overlay.py` (314)、`style_optimizer.py` (67) | qwen-plus 一次调用产 9-slot content spec（禁忌词机械闸 [content_agent.py:31-40](../../content_agent.py#L31-L40)）；packy gpt-image-2 edits 9 张套图（600s 超时+重试 1 次，docstring [image_worker.py:1-20](../../image_worker.py#L1-L20)）；队列把 sourced 品串行推进到 review_pending [imaging_queue.py:1-10](../../imaging_queue.py#L1-L10) |
| 上架/定价 | `listing_worker.py` (541)、`listing_form.py` (428)、`listing_view.py` (490)、`listing_edit.py` (191)、`rich_content.py` (97)、`pricing.py` (114)、`sync_to_db.py` (282) | approved→listed：组 `/v3/product/import` payload、OSS 传图、货号查重、批量串行队列（docstring [listing_worker.py:1-17](../../listing_worker.py#L1-L17)；import 提交 [listing_worker.py:520](../../listing_worker.py#L520)；OSS [396-400](../../listing_worker.py#L396-L400)）；跨境定价三档佣金迭代 [pricing.py:1-25](../../pricing.py#L1-L25)；artifacts 幂等回填 DB [sync_to_db.py:1-13](../../sync_to_db.py#L1-L13) |
| 数据资产 | `data/`（377MB） | `pipeline.db` + 2 份备份、`categories-leaf.json`（7363 末级类目，[ROADMAP.md](../../ROADMAP.md) V0 表）、`ozon-commission.json`/`ozon-logistics.json` 费率库、`attr-cache/` 类目属性缓存、`gen/<offer_id>/slot{1..9}.png` 生成图、`runs/<run_id>/` 选品 run 状态 |
| 提示词资产 | `prompts/`（24 个 .txt） | slot1–9 模板、packy/qwen-v2 变体（ADR-0001/0002 记录决策） |
| 测试 | `tests/`（41 文件，366 test） | 见 §8；无 CI 目录（`.github/` 不存在） |

文档层约定：`docs/adr/`（2 份 ADR）、`docs/handoffs/`（25 份交接）、`docs/research/`（45 份研究）、顶层 `PRODUCT.md`/`ROADMAP.md`/`GLOSSARY.md`（133 行领域词汇）。

---

## 4. 完整业务流程

### 4.1 状态机（骨架）

`discovered → scored → sourced → checked → profitable → imaging → review_pending → approved → listed → syncing/winning → videoing → video_pending → done`，任何阶段可 `dead`（必填死因，枚举 [pipeline.py:102](../../pipeline.py#L102)）；打回 `review_pending → imaging`，毙品 `→ dead`（[pipeline.py:33](../../pipeline.py#L33)）。

### 4.2 选品 Run（用户主流程，PRODUCT.md 约束）

1. `/select` 表单（默认售价 25–400¥、≤500g、候选 20，[PRODUCT.md:28](../../PRODUCT.md#L28)）→ `POST /api/selection-runs`（[review_server.py:1388-1392](../../review_server.py#L1388-L1392)）。
2. `selection_runner` 拒绝并发重复启动（`SelectionBusy`、`_ACTIVE_RUN_ID` [selection_runner.py:17-21](../../selection_runner.py#L17-L21)），daemon 线程执行 `_execute`（[143](../../selection_runner.py#L143)、[232](../../selection_runner.py#L232)）：获取汇率（exchangerate.fun，失败/过期>2h 不启动，[PRODUCT.md:29](../../PRODUCT.md#L29)）→ `select_from_pool` 过 Seerfar 热销 + 硬约束 → `sourcing_agent` 1688 图搜（vendor skill `subprocess` [sourcing_agent.py:57](../../sourcing_agent.py#L57)，Bailian VL 同一性闸）→ `sync_to_db` 回填 `scored→sourced`。
3. 可恢复状态：`data/runs/<run_id>/selection-status.json` 原子写（tmp+replace，[selection_runner.py:34-40](../../selection_runner.py#L34-L40)）+ `selection-log.jsonl`；重启后页面刷新可恢复进度（PRODUCT.md:31）。
4. 自动执行止于选源；**付费趋势/生图/上架/on_sale 必须显式确认**（[PRODUCT.md:32](../../PRODUCT.md#L32)）。

### 4.3 生图队列（sourced → review_pending）

`imaging_queue` 串行推进“文案→套图→审图”：`content_agent.py` 以 `subprocess.run([sys.executable, ...])` 调用（[imaging_queue.py:123](../../imaging_queue.py#L123)），`image_worker` 按 spec 出 9 slot（部分失败照常进审图，整品失败留可重试痕迹，[imaging_queue.py:1-10](../../imaging_queue.py#L1-L10)）。CAS 推进防并发双跑：`UPDATE products SET state=? WHERE id=? AND state=?`（[imaging_queue.py:28-33](../../imaging_queue.py#L28-L33)）。

### 4.4 审图与上架（review_pending → approved → listed）

- `/review` 工作台：8-slot 网格、决策 kv、打回/毙品三动作 + 死因弹层（[review_server.py:14-21](../../review_server.py#L14-L21)）；slot7 尺寸图/kit9 套装卡为**人工输入最高信任级**弹窗（[review_server.py:329-350](../../review_server.py#L329-L350)）；单 slot 重生直接 `subprocess` 调 `image_worker`（[review_server.py:618](../../review_server.py#L618)、[667](../../review_server.py#L667)）。
- `POST /edit`（intent=approve 校验后进 approved，[review_server.py:1598](../../review_server.py#L1598)）；`/products` 批量选择 + 明确确认后串行上架（`listing_batches` 原子预留，[listing_worker.py:11-17](../../listing_worker.py#L11-L17) docstring）。
- 发布链路：OSS 传图（[listing_worker.py:396-400](../../listing_worker.py#L396-L400)）→ `/v3/product/import`（[520](../../listing_worker.py#L520)）→ 轮询 task → 无 error 才落 `ozon_product_id`+`listed`；防重：offer_id=`ozp-{pid}`，货号已占用拒绝覆盖；**不设库存、导入成功≠在售**（[listing_worker.py:13-17](../../listing_worker.py#L13-L17)）。

### 4.5 HTTP API 面（Tauri 前端可直接对照的契约）

GET：`/select`、`/selection/<run_id>`、`/runs[/id/log]`、`/board`、`/products`、`/review`、`/product/<id>`、`/run/<id>`、`/media/<f>`（防目录穿越 [review_server.py:1341-1346](../../review_server.py#L1341-L1346)）、`/api/editor-data`、`/api/attr-values`、`/api/shipping`、`/api/selection-runs[...]`、`/api/listing-batches[/id]`、`/api/products/<id>/(source-search|listing)`（路由表 [review_server.py:1164-1349](../../review_server.py#L1164-L1349)）。
POST：`/api/selection-runs[/retry|/approve]`、`/api/products/<id>/(source-search|source-choice|imagine)`、`/api/runs/<id>/imagine-batch`、`/api/copy-suggestion`、`/api/slot-regen`、`/slot7`、`/kit9`、`/api/price`、`/edit`、`/action`、`/api/listing-batches`、`/api/products/<id>/(publish|listing-refresh)`（[review_server.py:1349-1628](../../review_server.py#L1349-L1628)）。

---

## 5. 外部服务与 API / 环境变量边界

变量名与必填性来自 [config.py:14-27](../../config.py#L14-L27)（**未读取 .env 值**；`.env` 已被 [.gitignore:1](../../.gitignore#L1) 排除且不随库分发）：

| 变量名 | 必填 | 用途（消费方） |
|---|---|---|
| `BAILIAN_API_KEY` / `BAILIAN_BASE_URL` | 是 | 阿里百炼：qwen-plus 文案链（[content_agent.py:31](../../content_agent.py#L31)）、VL 同一性闸（[sourcing_agent.py:30](../../sourcing_agent.py#L30)）、qwen 生图后端（[image_worker.py:35-39](../../image_worker.py#L35-L39)） |
| `OZON_CLIENT_ID` / `OZON_API_KEY` | 是 | Ozon Seller API `api-seller.ozon.ru`（[ozon_client.py:21-23](../../ozon_client.py#L21-L23)）＋ import 发布（listing_worker） |
| `SEERFAR_API_KEY` | 可选（空则付费调用抛错 [seerfar_client.py:94](../../seerfar_client.py#L94)） | Seerfar `api.seerfar.cn` 热销榜单（[seerfar_client.py:28,175](../../seerfar_client.py#L173-L175)）；日熔断 500 积分、单 Run 10 次、2s 串行限速、429 退避（[35-39](../../seerfar_client.py#L35-L39)） |
| `OSS_ACCESS_KEY_ID/SECRET/BUCKET/ENDPOINT` | 是 | 阿里云 OSS 图床（[listing_worker.py:26-28,396](../../listing_worker.py#L396)） |
| `PACKY_IMAGE_API_KEY` / `PACKY_BASE_URL` | 可选（调用时校验） | packy gpt-image-2 生图（[image_worker.py:37-38](../../image_worker.py#L37-L38)） |
| `SEEDREAM_API_KEY` / `SEEDREAM_BASE_URL` | 可选 | seedream 对比后端（[config.py:25-27](../../config.py#L25-L27)） |

免费/无密钥外部依赖：`https://api.exchangerate.fun/latest?base=CNY` 汇率（[selection_input.py:105](../../selection_input.py#L105)）；1688 Ocean Gateway skill 本体在 `vendor/1688-product-find`（AK 走 OAuth 本地 keyring，[sourcing_agent.py:10](../../sourcing_agent.py#L10) docstring）。

**启动行为**：必填键缺失 → import `config` 即 `KeyError`，进程起不来（[config.py:14-17](../../config.py#L14-L17)）——桌面化时必须转化为首启引导/诊断，而不是闪退。

---

## 6. 持久化与并发模型

- **持久化**：单文件 SQLite `data/pipeline.db`（[pipeline.py:23](../../pipeline.py#L23)），每次操作新建连接（[pipeline.py:105-109](../../pipeline.py#L105-L109)，未设 WAL/timeout，默认 journal 模式）；`events` 表全量留痕、`reviews` 防重复提交（[pipeline.py:202-218](../../pipeline.py#L202-L218)）；Seerfar `credit_log` 也写此库（[seerfar_client.py:63-69](../../seerfar_client.py#L63-L69)）。文件资产：`data/gen/<offer_id>/slot*.png`+`slots-report.json`、`data/runs/<run_id>/*.json(l)`。
- **并发**：`ThreadingHTTPServer` 每请求一线程；长任务全部 daemon 线程（run [selection_runner.py:206,232,249](../../selection_runner.py#L232)，生图 [review_server.py:1530,1549](../../review_server.py#L1549)，上架 [listing_worker.py:126,289](../../listing_worker.py#L289)）；重 CPU/付费子任务用 `subprocess.run` 拉起独立 Python 进程；互斥靠模块级锁 + `_IN_FLIGHT` 集合 + SQL CAS（§4.3）+ 进程内单 run 锁。
- **对桌面化的含义** [推断]：当前"一进程内 daemon 线程 + 短命子进程"模型，移植到 sidecar 即可原样保留；若改写为 Tauri 多窗口/多 webview 并发调用同一 SQLite，必须保留 CAS 与单写者纪律，否则双跑/回退风险复现。

---

## 7. 现有 UI 技术栈与交互

- 服务端渲染：`page()` 统一壳（顶栏保险丝指标 + 5 tab + body + 可选内联 script，[review_server.py:306-328](../../review_server.py#L306-L328)）；暗色主题 CSS 变量（[review_server.py:46-49](../../review_server.py#L46-L49)）。
- 前端 JS：原生 `fetch` + `URLSearchParams` 内联模板（[review_server.py:391,408,423](../../review_server.py#L391-L423)），无构建、无框架、无 npm 依赖。
- 交互资产可迁移：8-slot 图审网格、灯箱、slot7/kit9 人工确认弹窗、批量上架队列页、Run 中文进度页；线框源头 `ui-sketch.html`（[review_server.py:14-15](../../review_server.py#L14-L15) 引用"审核台 v1 线框"）。
- 设计语言已在 PRODUCT.md 固化：**界面只说中文业务语言，不暴露内部状态码/字段/原始 JSON**（[PRODUCT.md:33](../../PRODUCT.md#L33)、[51-54](../../PRODUCT.md#L51-L54) 原则）。

---

## 8. 测试覆盖

- 41 个测试文件、366 个 `def test_`（`grep -c` 实测）；pytest（`.pytest_cache/` 存在）；无 CI 目录。
- 覆盖分布（文件名映射）：状态机/选品（test_selection_flow/runner/input/policy/observability/web、test_select_from_pool、test_sourcing_run）、找货（test_source_research/selection、test_offer_detail）、外部客户端（test_ozon_client、test_seerfar_client、test_seerfar_response_stats）、内容/生图（test_packy_content、test_packy_image、test_qwen_v2、test_image_search_query）、队列（test_imaging_queue、test_imaging_progress、test_image_progress_http）、上架（test_listing_batch[_http]、test_listing_publish、test_listing_worker、test_listing_receipt_errors、test_listing_status、test_listing_edit）、审台 HTTP（test_review_*、test_run_view）、配置（test_config_startup）、治理（test_whitelist、test_identity_gate、test_candidate_trace）。
- `.ua` 图谱 `tested_by` 边 89 条与其吻合。**这些测试是任何迁移路线的黄金对拍资产**（尤其定价 [INFERENCE：test_pricing 与 ozon-robot 对拍用例已按执行计划做过一次 ¥83.30 对拍]）。

---

## 9. 旧决策核实：harness 原生 TS 迁移的现状与可复用度

### 9.1 决策原文

- [ozon-harness-execution-plan.md:7](../ozon-harness-execution-plan.md#L7)：“**全部业务功能使用 harness 原生 TypeScript 迁移，Python 代码只作行为参考；不使用 Python bridge、SDK 主控或运行时调用。**”
- [ozon-deepseek-harness-migration-feasibility-plan.md:6](ozon-deepseek-harness-migration-feasibility-plan.md#L6)：同义修订，并明确“费率/类目/运行数据可以迁移，代码不得通过 Python 兼容层绕过原生迁移”。
- S1 记录：Python bridge **已删除**（执行计划“S1 实施与验收记录”节）。

### 9.2 实施现状（源码复核，非文档声明）

`../deepseek-harness/packages/extensions/ozon-robot`（工作区含未提交改动，`package.json` 版本 `0.1.5-rc.2`）：

- 规模：`src/` 18 个模块共 **5038 行** + React 工作台面板（`src/client/OzonPanel.tsx` 等）；`tests/` 12 个 spec、**244 个用例**（`grep -c "it(\|test("`）。
- 注册面：仅 2 个 agent 工具（`ozon_pipeline_status`、`ozon_calculate_price`，[src/index.ts:113,124](../../../deepseek-harness/packages/extensions/ozon-robot/src/index.ts#L113)）+ Web 侧栏工作台（`registerWorkbench`，[src/index.ts:111](../../../deepseek-harness/packages/extensions/ozon-robot/src/index.ts#L111)）；`evaluateSourcing` 是纯 Interface **不注册为工具**（[ozon-robot/README.md:92](../../../deepseek-harness/packages/extensions/ozon-robot/README.md#L92)）。
- **耦合度核查（关键）**：逐模块看 import——`pricing.ts`/`status.ts`/`sourcing.ts`/`sourcing-quotes.ts`/`unit-economics.ts`/`work-queue.ts`/`catalog.ts`/`saved-search.ts`/`archived-identity.ts`/`source-review.ts`/`merchandise*.ts`/`seller-*.ts`/`approved-steps.ts` 只依赖 `node:fs`/`node:sqlite`/`node:crypto`/`node:path`；**只有 `index.ts` 与 `workbench.ts` 依赖 harness 的 Cordis Context**。即业务核可整体搬离 harness。
- 运行时要求：Node 内置 SQLite（`node:sqlite`），README 明示“Requires Node 22.19+”（[README.md:61](../../../deepseek-harness/packages/extensions/ozon-robot/README.md#L61)）。
- 已覆盖（TS 侧）：只读 pipeline 状态、原生定价（费率快照已迁入 `data/ozon-commission.json`/`ozon-logistics.json`，对拍 ¥83.30 通过）、离线选源决策（目标款/单件报价/最低与备用链/经济拒绝，[README.md:86-101](../../../deepseek-harness/packages/extensions/ozon-robot/README.md#L86-L101)）、选品工作台队列（持久在 `$DSH_HOME/ozon-workbench/`，与旧库读写分离）、卖家对账数据结构。
- **未覆盖（仍只有 Python 有）**：Seerfar 在线热销拉取与积分熔断、1688 图搜/详情采集、Bailian LLM 文案链、packy/seedream/qwen 生图与 9-slot 组装、OSS 上传、Ozon `/v3/product/import` 发布与回执轮询、审图台（slot7/kit9/单 slot 重生）、整条 run 编排与恢复。执行计划切片表 S2–S12 状态仍为“未开始”（[ozon-harness-execution-plan.md 切片表](../ozon-harness-execution-plan.md)），且其头部自述“真实页面、持久任务与生产门槛仍未通过”（[:3](../ozon-harness-execution-plan.md#L3)）。

### 9.3 对本次 Tauri 桌面化的影响 [分析]

1. 旧决策的适用域是“迁入 deepseek-harness 工作台”，其动因（agent 工具面、浏览器 MCP、模型编排）与“打包成双平台桌面 App”不同；两者共享的只是“业务逻辑用什么语言写”这一层。**不能把它直接当成桌面技术选型的结论引用，但它是用户已表达过的强偏好：能原生就不要 Python 运行时。**
2. 该决策已经产出了可搬走的纯 TS 业务核（§9.2），Tauri 侧不必从零开始；反过来，Python 侧 366 个测试对应的在线链路在 TS 侧是空白——“全部迁 TS”在桌面场景同样意味着把 §4.2–4.4 的在线编排重写一遍。
3. 两条路线的真实差距是**完整度与验证程度**，不是语言偏好本身：Python 链路经过真实 Seerfar/Ozon/packy 实测（ROADMAP V0 表、25 份 handoff 记录）；TS 侧按其自身文档“未访问业务账号或平台商品页面”。

---

## 10. Tauri 桌面化：路线比较（外部一手来源 = Tauri 官方 v2 文档）

### 10.1 官方能力边界（引用）

- **Sidecar**：官方明确“外部二进制（任意语言），常见用例即 **Python CLI/打包为 API server 的 pyinstaller 产物**”；配置 `bundle.externalBin`，且**每个目标架构必须有 `-$TARGET_TRIPLE` 后缀的同名二进制**（macOS Apple Silicon 为 `aarch64-apple-darwin`）——https://tauri.app/develop/sidecar/
- **Shell 插件**（sidecar 的运行通道）：`Command.sidecar()` spawn/execute/kill，权限走 capabilities 白名单（`shell:allow-execute/spawn/kill/stdin-write`，默认全拒绝），参数可静态/正则约束——https://tauri.app/plugin/shell/
- **Node 侧车指南**：把 Node 应用打成自包含二进制做 sidecar（无需用户装 Node）——https://tauri.app/learn/sidecar-nodejs/ （对 §9 的 TS 业务核 + `node:sqlite`（Node≥22）同样适用）
- **分发/打包**：`tauri build` 自动 bundle；macOS 出 App/DMG，**App Store 外分发也要签名+公证**；Windows 出 NSIS `-setup.exe` 或 WiX `.msi`，**MSI 只能在 Windows 上构建**，NSIS 可从 macOS/Linux 交叉编译但“官方只测 MSVC target，属最后手段”；WebView2 运行时默认下载 bootstrapper（离线环境可嵌 ~127MB offlineInstaller）——https://tauri.app/distribute/ 、https://tauri.app/distribute/windows-installer/ 、macOS 签名 https://tauri.app/distribute/sign/macos/
- **构建前置**：macOS 需 Xcode CLT；Windows 需 MSVC C++ Build Tools + WebView2；Rust——https://tauri.app/start/prerequisites/
- **密钥存储**：官方无 dotenv 特性 [推断：v2 文档无该概念，env 只来自进程环境]；官方 Stronghold 插件提供 IOTA Stronghold 加密存储——https://tauri.app/plugin/stronghold

### 10.2 路线 A：Python sidecar（最小保留）

做法 [建议]：PyInstaller 把 `review_server.py` + 33 模块 + `data/` 静态资产（费率/类目树/字体/prompts）打成单可执行，作为 Tauri sidecar（`externalBin` + 双 target triple：`aarch64-apple-darwin`、`x86_64-pc-windows-msvc`）；Tauri 窗口直接加载 `http://127.0.0.1:<port>`，前端契约即 §4.5 API 面，服务端渲染页原样可用。

| 维度 | 评估 |
|---|---|
| 功能完整度 | **≈100%**：9178 行业务 + 366 测试 + 真实实测的外部链路原样运行 |
| 风险 | 最低（业务零改动）；主要新风险在打包：PyInstaller 双平台产物体积与杀软误报 [推断：PyInstaller 常见问题]；oss2/Pillow 的 C 扩展需随平台构建 |
| 打包 | 需 macOS、Windows 各自构建机或 CI（GitHub Actions 双 runner）[推断：与 Tauri 官方“MSI 仅 Windows 可建”同构]；NSIS 交叉编译是“最后手段”（官方原文） |
| 生命周期 | sidecar 由 shell 插件 spawn，退出需显式 kill（`shell:allow-kill` 权限）；官方文档未承诺父进程退出自动回收子进程 [推断：需在 app 退出钩子里显式 kill + server 端加 shutdown 端点，现 `serve_forever()` 只认 Ctrl+C，review_server.py:1636] |
| 与旧决策关系 | **冲突**：违背“不运行 Python bridge/运行时”的用户决定，需用户对桌面场景重新拍板 |
| 密钥 | `.env` 留在用户数据目录运行时读取，不进包；`config.py` 的 `os.environ.setdefault` 语义可原样兼容进程环境注入 |

### 10.3 路线 B：原生 TS 迁移（对齐旧决策）

做法 [建议]：Tauri（Rust 壳 + TS 前端）为唯一运行时；第一批直接搬 ozon-robot 纯模块（pricing/sourcing-quotes/sourcing/unit-economics/catalog/work-queue），SQLite 访问二选一：Node sidecar（`node:sqlite`，Node≥22，按官方 Node 侧车指南打包）或改接 `better-sqlite3`/Rust 侧 rusqlite [推断：模块只依赖 `DatabaseSync` 接口面，适配层小]。前端按 §7 的交互资产重写为 TS 组件。

| 维度 | 评估 |
|---|---|
| 功能完整度 | **起步 ≈ 定价+状态+离线选源+工作台队列**（5038 行 TS 可复用）；在线链路（Seerfar/1688/LLM/生图/OSS/Ozon 发布/审图台/run 编排，§9.2 未覆盖清单）需全部新写 |
| 风险 | 高在“重写未验证”：付费熔断、429 退避、CAS 防双跑、OSS/import 回执对账这些**钱和平台写入**路径只有 Python 实测过；366 个 pytest 无法直接复用（需按 `evaluateSourcing` 模式重立对拍） |
| 打包 | 最干净：无 Python 运行时；若走 Node sidecar 则体积/供应链与路线 A 的 PyInstaller 同级 |
| 生命周期 | 业务跑在 Tauri 主进程/前端，无长命 sidecar（除 Node 方案）；并发模型需自建（§6 的 CAS 纪律必须重实现） |
| 与旧决策关系 | **一致**：延续“原生 TS、Python 只作行为参考”，且其纯模块成果被继承 |

### 10.4 对照结论 [分析]

- 若目标是“**尽快有一个和今天网页版能力等同的桌面 App**”：路线 A 是唯一完整度达标的路径。
- 若目标是“桌面版就是原生 TS 终态、接受功能分批上线”：路线 B 成立，且应把 §8 的 366 个测试用例转译为对拍规格（定价已验证此法可行，¥83.30 对拍）。
- 两者不互斥：ozon-robot 纯 TS 模块在路线 A 下也能作为后续替换的桥头堡（先 sidecar 保业务，逐模块用 TS 重写 + 对拍下线 Python 分支）。此为 [建议]。

---

## 11. 最小迁移路径建议 [建议，非源码事实]

1. **壳**：Tauri v2 单窗口应用；`externalBin` 挂 sidecar；capabilities 只放 `shell:allow-execute/spawn/kill` 指名该 sidecar（官方权限模型，https://tauri.app/plugin/shell/）。
2. **业务**：阶段 1 走路线 A（PyInstaller sidecar = review_server 全家桶 + `data/` 静态资产作 resource），窗口加载 `127.0.0.1` 端口；阶段 2 按 §10.4 逐模块原生 TS 化（先定价/状态——已有对拍资产，再 run 编排，最后付费与发布链）。
3. **打包矩阵**：macOS（aarch64）本机出 .app/.dmg + 签名公证；Windows（x86_64-pc-windows-msvc）在 Windows 机/CI 出 NSIS setup.exe（官方：MSI 仅 Windows 可建；交叉编译是最后手段）；PyInstaller 产物同样按 target triple 命名放进 `src-tauri/binaries/`（官方 sidecar 规则）。
4. **进程生命周期**：app 启动→spawn sidecar→健康检查（GET `/board`）→加载窗口；app 退出→显式 kill（官方未承诺自动回收）；sidecar 崩溃→前端显示中文诊断 + 重拉。注意现 server 无 shutdown 端点（[review_server.py:1636](../../review_server.py#L1636)），kill 即可，无需改造 [建议]。
5. **密钥**：不打包 `.env`；首启向导收集 12 个变量（§5 表）→ 存 Stronghold（https://tauri.app/plugin/stronghold）→ 注入 sidecar 进程环境（`config.py` 的 `setdefault` 语义兼容）。缺失必填键时给中文引导而非闪退（对照 [config.py:14-17](../../config.py#L14-L17) 现状）。
6. **数据目录**：`data/`（377MB）随首次运行生成于 app data 目录，不入安装包；`pipeline.db` 迁移沿用 `pipeline._migrate`（[pipeline.py:111-137](../../pipeline.py#L111-L137)）。

---

## 12. 对主 agent 实现的最直接约束

1. **不得泄露/打包 `.env`**；报告中只允许出现变量名（本文已如此处理）。
2. **UI 语言纪律**：全部界面中文业务语言，不出现内部状态码/字段名/原始 JSON（[PRODUCT.md:33,51-54](../../PRODUCT.md#L51-L54)）；产品文案基调见 PRODUCT.md「Brand Commitments」。
3. **付费/写操作必须显式确认**：生图、上架、Seerfar 付费查询、on_sale 声明，均不可默认自动执行（[PRODUCT.md:32](../../PRODUCT.md#L32)；Seerfar 熔断常量 [seerfar_client.py:35-39](../../seerfar_client.py#L35-L39) 必须保留）。
4. **SQLite 单写者 + CAS 纪律**：任何并发改造不得绕开 `TRANSITIONS` 校验与 `UPDATE ... WHERE state=?` 模式（[pipeline.py:26-42](../../pipeline.py#L26-L42)、[imaging_queue.py:28-33](../../imaging_queue.py#L28-L33)）。
5. **上架防重红线**：offer_id=`ozp-{pid}`、货号占用拒覆盖、提交结果未知先查原任务、导入成功≠在售、不写库存（[listing_worker.py:8-17](../../listing_worker.py#L8-L17)）。
6. **旧决策需重新拍板**：桌面场景“Python sidecar vs 原生 TS”应作为决策点呈给用户，附 §10.2/§10.3 对照；不要默认任一方。
7. **`.codegraph/codegraph.db` 不可作为事实来源**（§2.2 陈旧且自洽性存疑）；`.ua` KG 可用于导航（与 HEAD 同代）。
8. **测试即验收**：迁移对拍以 [tests/](../../tests) 366 用例 + ozon-robot 244 用例为基线；定价已有 ¥83.30 官方对拍锚点。

---

### 附：本文引用清单（本地源码行号均已在上文内联）

- 本仓库：`config.py`、`pipeline.py`、`review_server.py`、`selection_runner.py`、`selection_input.py`、`sourcing_agent.py`、`seerfar_client.py`、`ozon_client.py`、`content_agent.py`、`image_worker.py`、`imaging_queue.py`、`listing_worker.py`、`pricing.py`、`sync_to_db.py`、`PRODUCT.md`、`ROADMAP.md`、`docs/ozon-harness-execution-plan.md`、`docs/research/ozon-deepseek-harness-migration-feasibility-plan.md`、`.ua/knowledge-graph.json`、`.ua/meta.json`、`.codegraph/codegraph.db`
- 相邻仓库：`deepseek-harness/packages/extensions/ozon-robot/{README.md,package.json,src/index.ts,src/*.ts,tests/}`
- Tauri 官方（v2）：[Sidecar](https://tauri.app/develop/sidecar/) · [Shell 插件](https://tauri.app/plugin/shell/) · [Node sidecar 指南](https://tauri.app/learn/sidecar-nodejs/) · [分发总览](https://tauri.app/distribute/) · [Windows Installer](https://tauri.app/distribute/windows-installer/) · [macOS 签名公证](https://tauri.app/distribute/sign/macos/) · [前置依赖](https://tauri.app/start/prerequisites/) · [Stronghold](https://tauri.app/plugin/stronghold)
