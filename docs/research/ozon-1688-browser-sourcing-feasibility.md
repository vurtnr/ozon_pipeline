# Research: 「LLM 控制 lightpanda/browser 模拟人类操作 1688 网页图搜 → 点最低价详情 → 抓画廊/规格存库 → 接生图」可行性评估

> 研究日期：2026-11-17 · 只读研究：未改任何代码/测试，未 commit，未调用生图 API，未登录任何账号。
> 产物落点：`~/.pi/agent/sessions/.../subagent-artifacts/outputs/969b1737-.../research.md`（供主会话转存 `docs/research/ozon-1688-browser-sourcing-feasibility.md`）。
> 证据标注：[direct]=直接目验源码/官方原文/本地一手数据；[interpretation]=对证据的解读；[agent-suggested]=本 agent 推断建议；[未验证]=无法在本研究条件下核实。
> Lightpanda 核实基线：`lightpanda-io/browser` main 分支 commit `88fb36db0a6ce4c0011c6cb31cf53e3d3b4a4fbf`（2026-11-16，"Merge PR #4651 Faster layout"）；最新 release `1.0.4`（2026-11-13）。无 shell 权限未 clone，全部经 GitHub API/raw 逐文件核实，blob URL 均锚定该 commit。
> 本地一手：`sourcing_agent.py`、`vendor/1688-product-find/cli.py`、`dimensions.py`、`pipeline.py`、`GLOSSARY.md`、`data/runs/run-20261116-155811-557958/{sourcing.json, image-search-trace/5722887191.json}`、`docs/research/ozon-qwen-constraint-loss-diagnosis.md`、`~/.pi/agent/skills/{ego-browser,moli-cdp-server}/SKILL.md`，全部已读。

---

## Summary

Lightpanda 的 CDP 自动化面比预期完整（文件上传 `DOM.setFileInputFiles`、鼠标/键盘/触摸 trusted 事件、`Page.navigate`/`Runtime.evaluate`/Network/Emulation 均已实现，1.0.4 已发布），**技术上能承担"打开 1688 详情页抓画廊/规格"这类 DOM 级确定性抓取**；但它无图形渲染引擎，官方明示 `Page.captureScreenshot` 返回的是占位渲染而非真实像素，加上 captcha 类诉求全部被官方标记 not-planned，**不适合作为"LLM 看页面操作"或抗反爬主路**。更关键的是提案逻辑本身：已证实根因（图搜 top1=赠品收纳包 SKU、¥10 全场最低价）与交互通道无关——现有 `search_trace` 已经按价格升序输出，"网页图搜点最低价"只会把同一个病在更贵更脆的通道上再演一遍；真正治根因的是**详情画廊多图 + 参考图主体闸**，治 `query_failed` 的才是浏览器环节（抓详情），二者应拆开裁决。

---

## 1. Lightpanda 能力事实表（一手引用，commit `88fb36db`）

事实表逐项裁决（ blob 基址 `https://github.com/lightpanda-io/browser/blob/88fb36db0a6ce4c0011c6cb31cf53e3d3b4a4fbf/`）：

| # | 能力项 | 事实 | 一手出处 | 裁决 |
|---|---|---|---|---|
| 1 | 定位与成熟度 | "The headless browser built from scratch for AI agents and automation. Not a Chromium fork. Not a WebKit patch."；42k stars、AGPL-3.0；有 `1.0.4` release（2026-11-13）+ nightly 双通道；main 当日仍在大幅重构 layout（PR #4651, ±6206 行） | `README.md`；releases API tag `1.0.4`；commit `88fb36db` | 可试用，非生产稳定件；迭代极快意味着 API 行为会漂移 |
| 2 | JS 引擎 | V8（"Javascript support (v8)"；`orderfile/v8.txt` 2.1MB orderfile；`make download-v8`） | `README.md`、`orderfile/v8.txt` | 主流引擎，脚本兼容面好于预期 |
| 3 | HTML/网络栈 | html5ever（Rust）解析 + libcurl 加载；CORS/XHR/fetch/WebSocket；adblocker；`--obey-robots` | `README.md` Status 清单；架构文档 | 完整 |
| 4 | **渲染/截图（LLM 能否"看见"页面）** | 官方架构文档原文：**"no rendering engine and never draws a page to a screen"**、**"`Page.captureScreenshot` returns a placeholder image, not a real render. Reach for a full browser when you need actual pixels"**；`--dump png` 为 "text-only rendering"。源码证实：captureScreenshot 仅接受 `format="png"`（jpg 直接报错 unsupported），经 `lp.screenshot` 文本渲染栅格化，支持 clip/scale/deviceScaleFactor | lightpanda.io/docs/core-concepts/architecture-overview（原文引用）；`src/server/cdp/domains/page.zig`（`fn captureScreenshot`：`if (!std.mem.eql(u8, format, "png")) … return cmd.sendError(-32000, "unsupported screenshot format.")`） | **不合格**：LLM 无法经 Lightpanda 截图看见商品图/滑块/页面真实视觉。1688 这类图片型电商页"看图决策"路线在该引擎上不成立 |
| 5 | CDP `Page.navigate` / `reload` / `Runtime.evaluate` | 均已实现（navigate 含 referrer/referrerPolicy；navigateToHistoryEntry、stopLoading、getFrameTree、Lifecycle 事件、isolated worlds） | `src/server/cdp/domains/page.zig`（processMessage enum + `fn navigate`）；`runtime.zig`（32KB 实现） | 合格 |
| 6 | CDP `Input.dispatchMouseEvent` / 键盘 / 触摸 | 全套实现且派发 **trusted** 事件：mousePressed/Released/Moved/Wheel（button/clickCount/modifiers）、dispatchKeyEvent（keyDown/rawKeyDown/char/keyUp，Puppeteer/Playwright 兼容注释）、insertText、dispatchTouchEvent（单点）、dispatchDragEvent（注意：**DragData.files 未实现**） | `src/server/cdp/domains/input.zig`（`Frame.user_input.triggerMousePress` 等 + 多个 e2e test） | 合格（点选/滚动可用；拖拽上传文件不可用） |
| 7 | **CDP `DOM.setFileInputFiles`（图搜上传必需）** | **已实现**：解析 `files` 数组 + nodeId/backendNodeId/objectId，校验 `input[type=file]`，从磁盘读文件（上限 `MAX_FILE_BYTES = 100MB`）后 `input.selectFiles(files, frame)`，经 EventManager 派发 input/change | `src/server/cdp/domains/dom.zig`（`fn setFileInputFiles` 及注释 "Cap matches Chrome's effective per-file limit"） | 合格——修正常见旧认知（issue #2043 时代 v0.2.7 为 UnknownMethod，2026-09 closed completed） |
| 8 | 其他 CDP 域 | 已实现域清单（`src/server/cdp/domains/`）：accessibility, audits, browser, console, css, debugger, dom, emulation, fetch, input, inspector, io, log, lp, network, page, performance, runtime, security, storage, target, webmcp。含 cookies（`storage.zig`）、UA 覆盖（`Network.setUserAgentOverride`，1.0.4 release notes 有行为变更）、请求拦截 | `src/server/cdp/domains/` git tree `ab6eea73`；release 1.0.4 notes | 覆盖面广但属"选择性感知"（同 moli 的姿态），非全量 Chrome parity |
| 9 | Playwright/Puppeteer 兼容 | README 官方 Puppeteer 示例（`browserWSEndpoint` connect）；`serve` 模式官方文档列 Puppeteer/Playwright/chromedp；源码注释多处按 Playwright 行为适配（如 `scrollIntoViewIfNeeded` "Playwright's click"、`setInterceptDrags` "Playwright enables this around every mouse move"） | `README.md`；lightpanda.io/docs/usage/cdp/playwright；`dom.zig`/`input.zig` 源码注释 | 合格（Playwright `connectOverCDP` 可用，但深度依赖其子集实现质量） |
| 10 | SPA / 重 JS 站点 | V8+html5ever 可跑 React 类页面；但 Web API 覆盖 "partial and grows over time"（官方原文）；`history.pushState` 曾有 bug（issue #2043 中报 pathname 不变，1.0.4 仍有 `history.pushState(undefined)` 修复条目）；无真实布局（官方：element position "simulated from DOM depth and sibling order, not real layout"）——最新 main 大力补 layout/faux-layout（getBoundingClientRect/hitTest）但追赶中 | 架构文档原文；`README.md`；1.0.4 release notes；commit #4651 diff（StyleManager.zig +2117 行） | **受限**：1688 详情页重 JS + 复杂布局，几何/事件遗漏概率显著高于真 Chromium |
| 11 | 反检测/指纹 posture | 无官方 stealth 承诺：社区 stealth PR #3176（window.chrome/plugins/UA-CH 伪装）**未合并**（closed, author NONE）；captcha 求助 issue #3749（Lightpanda 过不了 deepinfra/google 验证）closed **not_planned**；captcha 打码集成请求 #825/#889 均 **not_planned**；缺 API 导致过不了 Cloudflare Turnstile 的先例 #358（closed completed 2025-08） | 各 issue API 响应（原文字段） | **官方立场明确不做反检测/打码**。非 Chrome 引擎 = 指纹天然另类，电商风控下更易被识别 [interpretation] |
| 12 | 已知电商/上传/截图相关 issue | #2043（CDP 自动化能力问卷：setFileInputFiles/键盘/hover 曾缺失，现已实现）、#3749（captcha 失败）、#358（Location 缺失致 Turnstile 挂）、PR #3119（社区 render 服务，未合并） | 各 issue | 截图/反爬是该项目的公开短板，非本研究臆测 |

## 2. Playwright / 真 Chromium 官方要点（对照基准）

- **文件上传**：`locator.setInputFiles()` 官方支持（单/多文件、目录、内存 buffer、清空），另有 `page.on('filechooser')` 流程 —— https://playwright.dev/docs/input （原文已核）[direct]
- **鼠标/键盘/滚动**：click/fill/pressSequentially/mouse.wheel，含 actionability 检查与自动滚动 —— 同页 [direct]
- **截图**：https://playwright.dev/docs/screenshots （页面级/元素级/全页）[direct，URL 核实]
- **CDP session**：`chromium.connectOverCDP()` 与 CDPSession 类 —— https://playwright.dev/docs/api/class-cdpsession [URL 核实，正文未逐字引用]
- **headless 检测官方表述**：Playwright 文档区分 "chromium headless shell" 与 "new headless mode"，并引用 Chrome 官方："New Headless … is the real Chrome browser, and is thus more authentic, reliable" —— https://playwright.dev/docs/browsers （原文已核）[direct]。含义：headless shell 比真浏览器更易被识别；任何非 Chrome 引擎的检测面更大 [interpretation]
- 本地能力：`moli-cdp-server`（headless CDP，`--layout` 提供"真实布局与截图面"，Playwright connectOverCDP 示例齐备）与 `ego-browser`（用户登录态 Chromium，"Agents can use the user's logged-in websites"）——两者 SKILL.md 一手已读 [direct]

## 3. 1688 网页通道可公开观察事实（不登录、不绕过）

1. 本研究直接 HTTP 抓取 `s.1688.com` **无法取得可读内容**（fetch 提取失败，页面为 JS/反自动化渲染）[direct，本研究观察]。
2. 1688 图搜网页入口（上传图片→列表）与详情页在浏览器内的登录墙/滑块形态：**未验证**（任务禁止登录与绕过；仅记录"网页通道存在风控是普遍公开事实"这一点不作断言）。
3. 现有 API 通道（一手源码）：`sourcing_agent.py run_skill` → `vendor/1688-product-find/cli.py`（官方 Ocean Gateway，AK 走 OAuth 本地 keyring），进程级 1 QPS 限速（`_throttle_1688`）[direct]。
4. 详情 API 现状：`dimensions.py` docstring 一手载明 1688 详情 API（productShippingInfo）需 `open.1688.com` 企业入驻，现有 AK 拿不到 → run 中 `detail_snapshot status=query_failed` 的根因 [direct]。

## 4. 提案逐环节裁决（对照已证实根因）

**根因事实回顾 [direct]**：`image-search-trace/5722887191.json` 中原始 top10 含 offer `1092035268920`（sim 0.88963，SKU="单独皮盒子"，¥10）与正确产品 `1077531858651`（sim 0.88586，¥23.8）；`sourcing.json` 的 `suppliers[0]` 即该皮盒子（价格升序第一位）——`search_trace` 源码 `suppliers = sorted(..., key=price)` 且"无 VL、无同一性闸"（docstring 一手）。即：**图搜返回粒度是 SKU 级，赠品/包装 SKU 价格最低、相似度反超正确产品**；VL 闸在纯图搜模式下已摘除（user-decided）。

| 环节 | 治什么 | 裁决 | 证据 |
|---|---|---|---|
| A. 网页图搜（上传图→看列表） | 图搜通道本身 | **不治**。1688 网页与 Ocean Gateway API 的搜索排序同源（同一套相似度引擎）[interpretation]；皮盒子 SKU 卡在网页列表同样会出现。额外引入登录/滑块墙【未验证】+ 浏览器时延 + 反爬风险，负收益。且 Lightpanda 截图占位渲染，"LLM 看列表"不成立（见 §1-4） | §1-4；§3-1/3-3；trace 一手 |
| B. 点最低价商品 | 选源政策执行 | **不治反害**。GLOSSARY 选源政策=相似度达标中取起订量满足且价格最低；本 run 实证全场最低价恰是皮盒子 SKU（¥10，qb=1，sim 0.8896>正确品 0.8859）。无论网页点选还是 API 比价，都会选中它。病根是 **SKU 粒度 + 无主体闸**，与"谁来点"无关 | sourcing.json/trace 一手；GLOSSARY.md 选源词条 |
| C. 详情页抓头图/画廊/规格 | `query_failed` | **治（有条件）**。浏览器打开 `detail.1688.com/offer/*.html` 解析画廊/规格，可绕开 open.1688.com 企业 API（该 API 才是 query_failed 根因，dimensions.py 一手）。Lightpanda 的 DOM/CDP 能力面够用（§1-5/6/7），但重 JS+无真实布局+反爬风险下，真 Chromium（moli/Playwright）成功率与可调试性显著更优 [interpretation]。前提：详情页未登录可访问性**未验证** | §1-4/10；dimensions.py；§3-4 |
| D. 画廊多图 + 参考图主体闸 | **参考图错锁（真药方）** | **治**。生图诊断文档：参考图错锁在本 pilot 权重 ~10%，但 slot4"多一段把手"实证了错误参考细节向成图传导；VL 闸曾被"共同配件"放行。画廊图集（多张不同视角）+ 多图联合主体判定（剔除配件/包装/氛围图，而非单图 sim）才是治"参考错锁"的关键，也正是 A/B 环节完全不给的东西 | docs/research/ozon-qwen-constraint-loss-diagnosis.md §2/§5-4；sourcing_agent.py `vl_same_product` |
| E. 存库 | 数据落点 | 可做且与浏览器选型解耦：`pipeline.py` products 表 `metrics_json`（各阶段指标快照）+ run artifacts（GLOSSARY"图搜轨迹全量落盘"契约） | pipeline.py SCHEMA；GLOSSARY.md |
| F. 接生图 | 参考图质量 | 生图成败取决于 D 的产物（正确主体的画廊参考+规格）；A/B 换通道对生图零增益 | 诊断文档 §Summary |

**总裁决**：提案"LLM 控浏览器网页图搜→点最低价"对已证实根因为**负收益**（同病换贵通道）；其中唯一有真实价值的是 C（详情抓取替代 query_failed 的 API）与 D（画廊+主体闸），这两者用**确定性 CDP 脚本 + 真 Chromium** 即可达成，无需 LLM 全程控浏览器。

## 5. 最小可行架构建议 [agent-suggested]

1. **主路不动**：保留 API 图搜（Ocean Gateway，1QPS）作为搜索与候选生成；不引入网页图搜。
2. **新增确定性详情抓取 worker**（治 query_failed）：Playwright `connectOverCDP` → `moli-cdp-server serve --layout`（headless Chromium，真实渲染/截图面，SKILL.md 一手）打开详情页 → 固定解析器抽取画廊 URL 列表、SKU 表、规格参数 → 落 run artifacts（含全量 HTML 快照，满足图搜轨迹契约）+ `products.metrics_json`。失败降级维持现状"列表级锚点"（GLOSSARY 原文）。
3. **SKU 主体闸（治错锁，零浏览器依赖）**：对候选 SKU 的 `imageUrl` 与详情画廊前 N 张做 VL 多图联合判定（判"图中主体是否为 Ozon 主图商品本体"，明确"包装盒/收纳包/赠品=否"），不过则顺延 suppliers[1..]；把闸放回 sourcing 主链（替代纯图搜无闸模式需 user 决策，本研究不擅自改）。
4. **LLM 角色**：仅异常决策——滑块/改版/超时的分类与"重试/降级/人工"路由；常规流全程确定性脚本（与 sourcing_agent.py "确定性 worker" 定位一致）。
5. **Lightpanda 定位**：不作主路。仅当第 2 步验证通过后、可作为详情抓取的省资源备选（内存 1/16 官方基准），验收门槛=对 1688 详情页实测跑通（本次未做）。
6. **ego-browser 登录态路线**：能力上限最高（真实登录可过墙），但本研究未获授权，且把用户个人登录态用于批量抓取有封号/隐私外溢风险——列为需用户显式决策的选项，非默认。

## 6. 风险清单

| 风险 | 说明 | 等级 |
|---|---|---|
| ToS/反爬/封号 | 1688 对自动化访问有风控（本研究直接抓取 s.1688.com 即失败）；浏览器批量访问详情可能触发滑块/封 IP；若用登录态则有封号风险 | 高 |
| 会话维护 | cookie/登录态过期、风控升级导致脚本周期性失效，需人工介入通道 | 中 |
| 非确定性 | 网页改版使解析器脆断；LLM 异常决策引入结果抖动；需 trace 全量落盘兜底（GLOSSARY 已有契约） | 中 |
| 时延 | 浏览器路线每 offer 秒级 vs API 毫秒级；叠加 1QPS 限速，批量吞吐受限 | 中 |
| Lightpanda 成熟度 | 无真实布局（官方自述 position 为模拟）、截图为占位渲染、Web API 部分覆盖、main 每日大改；captcha/反检测官方不做 | 高（对本任务） |
| 数据质量 | 画廊含水印图/氛围图/商品多 SKU 混排，主体闸需过滤否则污染生图参考 | 中 |

## 7. 来源清单

**一手（web，锚定 commit `88fb36db`）**
- README.md：`/README.md` — 定位、Status 能力清单、V8、`--dump png` 文本渲染、Puppeteer 示例、Why Lightpanda"无图形渲染引擎"
- 官方架构文档：https://lightpanda.io/docs/core-concepts/architecture-overview — "never draws a page to a screen"、captureScreenshot=placeholder image、position 模拟、V8/html5ever
- 官网首页：https://lightpanda.io — "no graphical rendering"；云服务"Lightpanda innovation, Chrome reliability"（官方自认用例需 Chrome 兜底）
- `src/server/cdp/domains/dom.zig` — setFileInputFiles 实现（100MB 上限、selectFiles）
- `src/server/cdp/domains/input.zig` — dispatchMouseEvent/KeyEvent/Touch/insertText trusted 事件；DragData.files 未实现
- `src/server/cdp/domains/page.zig` — navigate/captureScreenshot（PNG-only 报错路径）/printToPDF/dialog
- `src/server/cdp/domains/` tree — 22 个 CDP 域清单
- GitHub issues：#2043（v0.2.7 缺口→closed completed）、#3749/#825/#889（captcha→not_planned）、#358（Turnstile 失败先例）、PR #3176（stealth 未合并）
- Release 1.0.4 notes（2026-11-13，行为变更/CDP/工具链全录）
- Playwright：/docs/input（setInputFiles 原文）、/docs/browsers（headless shell vs new headless + Chrome 官方引文）

**一手（本地）**
- `sourcing_agent.py`（run_skill/_throttle_1688/search_trace 价格升序/纯图搜无闸/vl_same_product）、`vendor/1688-product-find/cli.py`（Ocean Gateway+OAuth keyring）、`dimensions.py`（open.1688.com 企业入驻 docstring）、`pipeline.py`（products/metrics_json/事件表）、`GLOSSARY.md`（选源/图搜轨迹/打回词条）、run-20261116-155811-557958 两份 JSON、`docs/research/ozon-qwen-constraint-loss-diagnosis.md`、两份 SKILL.md

**二手/降权**：newreleases.io（版本转述，已被 releases API 替代）；中文拆解博客 yesmiracle.net（观点参考，未采信事实）；grep.app（被 Vercel 拦截，弃用）。

## 8. 缺失证据与矛盾

- **未验证**：1688 详情页未登录可访问性（本研究不能访问验证）；s.1688.com 图搜上传入口是否强制登录、滑块类型；moli-cdp 对 1688 详情页实测成功率；Lightpanda WPT 通过率（perf.lightpanda.io/wpt 为 SPA 无法提取）；网页图搜与 API 排序"同源"的官方确认（高置信推断，非实锤）。
- **已解决的矛盾**：issue #2043（2026-03）称 setFileInputFiles 为 UnknownMethod，与本研究源码（已实现）矛盾——经 issue 时间线（closed completed 2026-09-16）+ 源码验证，属"先后实现"而非矛盾，记录在案。
- **遗留矛盾**：官方文档称 element position "simulated from DOM depth and sibling order"，而 main 最新提交（#4651）正在大补 faux-layout（boundingClientRect/hitTest）——文档可能滞后于代码；以实测为准。

## Next steps（仅最有用项）

1. 用 moli-cdp/Playwright 对 1 个已知 offer（如 `1077531858651`）做一次未登录详情页实测（可访问性、画廊/规格可解析性、是否出滑块）——这是 C 环节唯一的决策级缺口。
2. 若 1 通过，再决定是否值得为省资源评测 Lightpanda 同页实测；若 1 失败（强制登录/滑块），浏览器详情抓取全案降级，转攻"列表级数据+SKU 主体闸"（零新依赖）。
