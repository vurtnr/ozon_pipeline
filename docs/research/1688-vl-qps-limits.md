# 1688 Ocean Gateway 商品搜索 API 与阿里云百炼 qwen3-vl-plus：官方 QPS / 并发 / 限流 / 429 / 重试调研

- **检索日期**：2026-11-15（Asia/Shanghai，经 timeapi.io 校准确认）
- **证据纪律**：只把 open.1688.com / aop.alibaba.com / terms.alicdn.com / help.aliyun.com 官方页面当事实；第三方文章（CSDN、阿里云开发者社区专栏、51CTO、万邦/代理博客等）一律标注"第三方、未经官方证实"，不作为数字依据。
- **结论标注体系**：🟢 官方明确数字｜🟡 官方规则但数值与账号/模型/地域相关｜🔴 官方未公开或无法核实｜⚪ 第三方说法（仅供参考，不采信）

---

## 0. 术语澄清：什么是"1688 Ocean Gateway"

- 🟢 官方证据：1688 开放平台关键词搜索接口的参数类型名为 `alibaba.ocean.openplatform.biz.search.param.OpenKeywordsSearchParam`（出现在 open.1688.com 官方 API 文档页）。"Ocean" 是 1688 开放平台新搜索服务的官方内部命名空间，网关为 `gw.open.1688.com`。
- 🟡 研究员推断："Ocean Gateway"并非官方对外产品名（官方文档未以该名称命名网关）；本报告按"open.1688.com 官方开放平台 + gw.open.1688.com 网关"口径调研。注意勿与字节跳动"Ocean Engine 开放平台"（open.oceanengine.com，营销 API，与 1688 无关）混淆——搜索时该站高频出现，属完全不同的产品。

### 0.1 本仓库实际调用链校正（主会话补充）

- 本地 skill 实际请求 `https://gateway.1688.com/api/alibaba.1688.find.product/1.0.0/github`，并非上述公开文档的 `gw.open.1688.com` URL。公开搜索接口的额度只能作旁证，**不能视为这个实际 endpoint 的已确认配额**。
- 本地客户端把业务码 `QosAppFrequencyLimit` / `QosApiFrequencyLimit` 映射为 `RateLimitError`；仅对连接/超时及 HTTP 500/502/503/504 做最多 3 次指数退避，未对频控业务码自动重试。
- 一手源码：`vendor/1688-product-find/scripts/_http.py:27-29,50-82,89-113,118-165,209-223`。
- 因此本次代码采用任务层 1 QPS 保守起始限速；实际账号额度仍需在所用网关/应用控制台核实。限速仅约束当前进程内的首次调用，手工并行 CLI 不共享槽位，vendor 内部重试也不占用新槽位，网关抖动重试时仍可能短暂超过 1 QPS。

---

## 1. 结论速览（30 商品本地批处理）

| 调用类型 | 官方限流口径 | 保守 worker 并发建议 | 30 次调用预计耗时 |
| --- | --- | --- | --- |
| 1688 图搜/文字搜 | 🔴 官方未公布这两个搜索接口的 QPS/日额度；官方唯一公开的按接口 QPS 数字样例为图片空间接口"单用户限流 qps 5/S"（🟢） | **1–2 个 worker，客户端令牌桶限速 ≤1 QPS**，串行退避重试 | 约 30–60 秒（1 QPS 时约 30 秒） |
| 百炼 qwen3-vl-plus | 🟢 静态限流：华北2（北京）RPM 3,000 / TPM 5,000,000；可能按 RPS=RPM/60、TPS=TPM/60 秒级执行；突发增速（Traffic Burst）保护 | **4 个 worker（可放宽到 8）**，无需刻意见隔秒发；避免 30 个请求瞬间齐发 | 约 1–2 分钟（受模型推理时延限制，非限流限制） |

要点：两者用**独立 worker 池**，1688 的慢速串行不会拖慢 VL 吞吐；VL 的 429 处理与 1688 的 429/流控处理分 开实现。

---

## 2. 1688 Ocean Gateway 商品搜索 API（open.1688.com）

### 2.1 接口规格（官方 API 文档）

- 🟢 **文字搜（关键词搜索商品）**：`com.alibaba.product:product.keyword.search`（文档版本 -1）
  - 官方示例入参：`keywords`、`categoryIds`、`quantityBegin`、`priceStart`/`priceEnd`、`sortType`、`filter`（如 shipIn48Hours、powerMerchant）、`pageSize`、`pageNum`；示例 pageSize=20。
  - URL：https://open.1688.com/api/apidocdetail.htm?aopApiCategory=category_new&id=com.alibaba.product%3Aproduct.keyword.search-1
  - 注意：该接口文档页要求 `access_token`（用户授权令牌）为系统级必填参数。
- 🟢 **图搜（图片搜索商品）**：`com.alibaba.product:alibaba.public.image.similar.offer.search`
  - 官方请求 URL：`POST https://gw.open.1688.com/openapi/param2/1/com.alibaba.product/alibaba.public.image.similar.offer.search/${APPKEY}`
  - 官方入参含 `imgBase64`（待查询图片的 Base64）、`imageKeywords` 等；返回 `imageSearchUrl`（1688 图搜结果页地址）与 `imageSearchResult`（offerId、detailUrl、subject、image 等商品列表）。
  - URL：https://open.1688.com/api/apidocdetail.htm?id=com.alibaba.product%3Aalibaba.public.image.similar.offer.search-1
- 🟢 **图搜（CPS/联盟变体）**：`com.alibaba.linkplus:alibaba.cross.similar.offer.search`
  - 官方入参：`picUrl`（必填，图片链接；**官方明确：图片尽量控制在 2MB 以内，尺寸 450x450 以内，超标会被压缩**）、`page`、`priceMin`/`priceMax`、`sortFields`（仅支持价格和销量）、`cpsFirst`、`categoryID`、`classify` 等；返回 `success`/`code`/`message`/`result`。
  - URL：https://open.1688.com/api/apidocdetail.htm?aopApiCategory=linkplus&id=com.alibaba.linkplus%3Aalibaba.cross.similar.offer.search-1
- 🟢 **跨境多语言图搜/词搜**：`product.search.imageQuery` / `product.search.keywordQuery`（1688 官方跨境解决方案，版本日志持续更新，最近一次页面更新时间 2026-11-11）。
  - URL：https://open.1688.com/solution/solutionDetail.htm?solutionKey=1697014160788
- 🟢 系统级公共参数：`_aop_timestamp`、`_aop_signature`、`access_token`（各接口文档页均列出）。

### 2.2 限流（QPS/频控）

- 🟢 **官方明确数字（唯一找到的按接口公开 QPS）**：`alibaba.photobank.photo.add`（图片空间上传）官方错误码表：错误码 36「调用频繁——**单用户限流 qps 为 5/S，请减少调用频次**」。这证明 1688 按"接口 × 用户"维度设秒级限流，且具体数值写在各接口文档的错误码表中，而非全局文档。
  - URL：https://open.1688.com/api/apidocdetail.htm?aopApiCategory=photobank_new&id=com.alibaba.product%3Aalibaba.photobank.photo.add-1
- 🟢 **官方限流框架性证据**：《1688 开放平台合作伙伴开发协议》（官方条款，2025 年第 1 版，2025-11-07 修订）：平台有权按规则"中止或终止开放平台 API 的调用"，并有惩罚性违约金条款——即限流/限权是官方明确的机制，但**未在协议中公布具体 QPS**。
  - URL：https://terms.alicdn.com/legal-agreement/terms/suit_bu1_b2b/suit_bu1_b2b202002111645_28701.html
- 🔴 **官方未公开**：`product.keyword.search` 与 `alibaba.public.image.similar.offer.search` 两个搜索接口的默认 QPS、单用户/单应用配额、日调用量、限流错误码值——公开文档页（渲染内容）均未给出；官方公告列表（open.1688.com/support/notice/list）未检索到针对搜索接口限流的公开公告。
- 🔴 **真实配额的唯一权威入口**：登录 open.1688.com 开发者控制台，在"应用详情 → 接口权限"查看该应用对每个接口的实际额度（官方控制台为账号级事实来源；本次调研无法登录，故无法核实具体数值）。

### 2.3 429 与重试口径

- 🔴 1688 官方公开文档**未发布**搜索接口的超限 HTTP 状态码约定（是否返回 429）、`Retry-After` 响应头支持、官方重试间隔建议。以下仅作错误处理框架（依据官方错误码表的结构：每个接口自带 errorCode/errorMessage/解决方案表）：
  - 🟡 官方各接口错误表均含"错误码/错误描述/解决方案"三列结构（如 photo.add 的错误码 36 明确解决方案是"减少调用频次"），重试策略需按各接口错误码表逐一核对。
  - 🟡 官方协议层面确认：触发风控/违规时平台可限流甚至停服，重试无法解决权限/封禁类错误（错误分类先行，盲目重试有害）。
- ⚪ 第三方常见说法（**未经官方证实，仅作对照，不得当事实**）：超限返回 `ISP_FLOW_CONTROL_LIMIT` 或 HTTP 429；搜索类 QPS≈10、订单类≈20；默认 QPS=1 且日免费 3000 次；图搜 QPS≤3；资源包可提频至 50/100/200。**这些说法互相矛盾**（见 §6），一律以控制台实测为准。

---

## 3. 阿里云百炼 qwen3-vl-plus

### 3.1 限流数值（官方明确，静态限流）

来源（已直接抓取原文核对）：https://help.aliyun.com/zh/model-studio/rate-limit

| 地域 | 服务部署范围 | RPM（每分钟调用次数） | TPM（每分钟 Token，含输入+输出） |
| --- | --- | --- | --- |
| 华北2（北京） | — | **3,000** | **5,000,000** |
| 美国（弗吉尼亚） | 全球 | 6,000 | 10,000,000 |
| 新加坡 | 国际 | 1,200 | 1,000,000 |
| 德国（法兰克福） | 全球 / 欧盟 | 2,000 | 1,000,000 |
| 中国香港 | 中国香港 | 6,000 | 1,000,000 |

- 🟢 用 **Batch API** 调用 qwen3-vl-plus 时不受限流限制（官方表格原文备注，北京地域条目）。
- 🟡 限流按**主账号维度**合并计算：账号下所有 RAM 子账号、业务空间、API Key 合并计入；不同模型限流相互独立；业务空间可单独设限流但总和不得超过账号级上限。
- 🟡 **官方无"QPS"数字**：qwen3-vl-plus 属静态限流模型，官方以 RPM/TPM 表达；并明确"限流除分钟级 RPM/TPM 外，还可能按秒级 **RPS（RPM/60）** 与 TPS（TPM/60）执行"——即北京地域隐含秒级请求上限约为 3,000/60 = 50 RPS，短时爆发即使未超分钟级上限也可能触发。
- 🟡 **动态因素**：静态限流值不随充值变化（充值不影响静态 RPM/TPM 阈值）；实际配额可随时用官方"查询模型限额"接口核实（返回 `request_limit`、`request_limit_period` 秒值 60/1、`usage_limit` 等）：
  - URL：https://help.aliyun.com/zh/model-studio/list-quotas
- 🟢 主流生成模型（qwen3.8-max 等）为动态限流，**qwen3-vl-plus 不在其列**（不在动态限流档位表中），按上表静态值执行。

### 3.2 429 口径（官方）

来源：https://help.aliyun.com/zh/model-studio/error-code （已直接抓取原文核对）、https://help.aliyun.com/zh/model-studio/rate-limit

- 🟢 超出静态限流：请求被**拒绝并返回 429**，"通常在一分钟内自动恢复"。
- 🟢 错误码分类：
  - `Throttling.RateQuota`：RPM 类限流；`Throttling.AllocationQuota` / `insufficient_quota`：TPM/额度类；快速排查表 429 行明确处理为"降低请求频率、并发数或单位时间内的 Token 用量"。
  - 动态限流模型触发时为 `Throttling.ResourceExhausted` / `Throttling.ServiceOverloaded`（"Too many requests."）——qwen3-vl-plus 为静态模型，不适用。
  - 平台资源不足返回 503 `ServiceUnavailable`，与限流额度无关，稍后重试即可。
- 🟢 官方错误信息判别：`Requests rate limit exceeded`（RPM）/ `Allocated quota exceeded`（TPM）/ `Request rate increased too quickly`（**突发增速保护，即使未达 RPM/TPM 上限也会触发**）。
- 🟢 限流不会降低已接受请求的生成速度；免费额度耗尽返回 403（与 429 语义不同：403=配额耗尽，429=速率超限）。

### 3.3 重试口径（官方）

来源：https://help.aliyun.com/zh/model-studio/error-code （"恢复调用"章节）、https://help.aliyun.com/zh/model-studio/rate-limiting-best-practices

- 🟢 触发限流时：降低请求频率、并发数或单位时间 Token 用量；**重试时逐步延长间隔，并设置最大重试次数和总耗时，达到任一上限后停止重试**。
- 🟢 请求执行状态不明（超时/连接中断）时：先查询执行结果（如任务 ID），再决定是否重提交，避免重复创建资源。
- 🟢 仍无法恢复时：停止自动重试，携带 HTTP 状态码、错误码、Request ID 联系技术支持。
- 🟢 官方限流应对最佳实践（平台机制说明）：限流有三类——分钟级 RPM/TPM、瞬时 RPS/TPS、增速限制（Traffic Burst，阈值动态）；应对方案包括客户端 RPM+TPM 双令牌桶、匀速预热与平滑限速；突发流量触发时官方推荐先尝试服务端排队等待。
  - URL：https://help.aliyun.com/zh/model-studio/rate-limiting-best-practices

---

## 4. 本地 30 商品批处理：保守 worker 并发建议

（以下为研究员基于上文的工程推断，非官方建议）

### 4.1 1688 搜索类调用（图搜/文字搜）

- **worker 数：1–2**（单应用、单买家账号维度）。理由：官方未公布这两个接口的 QPS，唯一官方公开的同平台 QPS 数字样例是 5 QPS（且按"单用户"计）；30 个商品本就是小批量，串行完全够用，不冒进。
- **客户端限速：≤1 QPS 令牌桶**（≈每秒最多 1 个请求），即使实际配额更高也只损失分钟级时间。30 次调用约 30 秒跑完。
- **重试策略**：
  - 仅对网络异常、网关 5xx、以及明确频控类错误（按接口错误码表核对，如"调用频繁/限流/flow control"类）做指数退避 + 随机抖动重试，建议 3 次、间隔 1s/2s/4s 起步。
  - 权限类错误（no permission、未开通接口权限）与参数/签名错误**不重试**，直接失败进日志。
  - 官方未发布 `Retry-After`，不要依赖该响应头；也不要对 429 立即重试（容易从瞬时限流升级为持续限流甚至风控惩罚）。
- **必要前置**：确认控制台该应用已开通 `product.keyword.search` / 图搜接口权限、买家账号已完成 OAuth 授权（系统级必填 access_token）、出口 IP 白名单已配置。

### 4.2 百炼 qwen3-vl-plus 调用

- **worker 数：4（保守），上限 8**。理由：北京地域 3,000 RPM ≈ 50 RPS，30 个请求远低于分钟配额；真正约束是单次推理时延（数秒级），4 并发即可在 1–2 分钟完成。8 并发仍极安全，但官方有"增速保护"（Traffic Burst），建议避免 30 个请求同一瞬间齐发——worker 池天然排队即可，无需额外延时。
- **限速**：不必限到 1 QPS；保持 worker 数上限即可。若走新加坡/国际地域（1,200 RPM ≈ 20 RPS）同样安全。
- **429 处理（官方口径落地）**：捕获 429 后指数退避并逐步延长间隔，设最大重试次数与总耗时上限；`Throttling.RateQuota` → 降并发；`Throttling.AllocationQuota` → 减少单请求 Token（压缩图片分辨率/裁剪）；503 直接稍后重试；403 不是限流，查额度。
- **省额技巧**：qwen3-vl-plus 用 Batch API 调用不受限流（官方明示），30 商品批量离线场景可考虑，但本地实时流水线用同步调用 + 4 worker 已足够。

### 4.3 调度结构建议

两个独立 worker 池 + 各自令牌桶：`1688_pool(1–2 workers, ≤1 QPS)` 与 `vl_pool(4–8 workers, 无需限速)` 互不阻塞；每商品先跑 1688 搜索拿到候选图/标题，再投递 VL 池做视觉核对（流水线重叠，总时长 ≈ max(1688 串行时间, VL 时间) ≈ 1–2 分钟）。

---

## 5. 矛盾与冲突证据记录

| 冲突点 | 说法 A（来源） | 说法 B（来源） | 处理 |
| --- | --- | --- | --- |
| 1688 搜索接口默认 QPS | ≈10 QPS（阿里云开发者社区/CSDN 文章） | 默认 QPS=1、日 3000 次（51CTO 文章）；QPS≤2（另一开发者社区文章）；图搜 QPS≤3（万邦博客） | 🔴 全部为第三方、互相矛盾、无官方出处；不采信，以控制台实测为准 |
| 1688 超限表现 | `ISP_FLOW_CONTROL_LIMIT` 文本错误 | HTTP 429；亦有文章称错误码 15 | 🔴 官方文档未见统一口径；实现上应同时识别 HTTP 429 与业务错误码 |
| "频控限制"文档 | open.oceanengine.com（开发者频控 40110 / 接口总频控 40100、qps 滑动窗口口径）详细完整 | 与 1688 无关，属字节跳动商业开放平台 | 排除；不可将 Ocean Engine 频控文档当作 1688 口径 |
| 官方限流文档页含"未来"型号名（qwen3.8-max 等） | 百炼官方页如此展示（当前日期 2026-11，文档内容自洽） | 无冲突 | 直接抓取官方页核对过，非索引污染 |

## 6. 缺失证据（无法核实项）

1. 🔴 `product.keyword.search` / `alibaba.public.image.similar.offer.search` 的官方默认 QPS、日配额、限流错误码——open.1688.com 公开页未给出，需登录开发者控制台"接口权限/接口频控"页核实。
2. 🔴 1688 官方是否对搜索接口返回 HTTP 429 或 `Retry-After` 头——未找到官方说明。
3. 🔴 qwen3-vl-plus 控制台侧展示的账号实际限流值——官方提供查询接口（list-quotas）但需 API Key 调用，本次未执行。
4. 🟡 open.1688.com 部分文档页为 JS 渲染，本次通过搜索引擎渲染副本读取官方页内容；个别描述行（如关键词搜索页顶部描述）可能与图搜接口描述串行，接口名与参数表以官方页为准，建议上线前人工复核两份文档页。

## 7. 引用清单（逐项 URL，检索日期均为 2026-11-15）

**一手/官方来源（采信）：**
1. 百炼限流规则与各模型限流额度（qwen3-vl-plus 静态限流表、账号维度、秒级执行、429/恢复）：https://help.aliyun.com/zh/model-studio/rate-limit （已直接抓取核对）
2. 百炼错误码（429 → Throttling.RateQuota / Throttling.AllocationQuota；重试与恢复调用口径）：https://help.aliyun.com/zh/model-studio/error-code （已直接抓取核对）
3. 百炼限流应对最佳实践（RPM/TPM/RPS/TPS/Traffic Burst、令牌桶、匀速平滑）：https://help.aliyun.com/zh/model-studio/rate-limiting-best-practices
4. 百炼查询模型限额 API（request_limit / request_limit_period / 异步并发）：https://help.aliyun.com/zh/model-studio/list-quotas
5. 1688 关键词搜索商品 API 官方文档（ocean 命名空间参数）：https://open.1688.com/api/apidocdetail.htm?aopApiCategory=category_new&id=com.alibaba.product%3Aproduct.keyword.search-1
6. 1688 图搜 API 官方文档（alibaba.public.image.similar.offer.search，imgBase64/imageKeywords）：https://open.1688.com/api/apidocdetail.htm?id=com.alibaba.product%3Aalibaba.public.image.similar.offer.search-1
7. 1688 CPS 图搜 API 官方文档（picUrl ≤2MB、450x450）：https://open.1688.com/api/apidocdetail.htm?aopApiCategory=linkplus&id=com.alibaba.linkplus%3Aalibaba.cross.similar.offer.search-1
8. 1688 图片空间上传 API 官方错误码表（错误码 36：单用户限流 qps 5/S——官方公开 QPS 数字样例）：https://open.1688.com/api/apidocdetail.htm?aopApiCategory=photobank_new&id=com.alibaba.product%3Aalibaba.photobank.photo.add-1
9. 1688 跨境解决方案版本日志（product.search.imageQuery / keywordQuery）：https://open.1688.com/solution/solutionDetail.htm?solutionKey=1697014160788
10. 1688 开放平台合作伙伴开发协议（平台限流/停服权利条款）：https://terms.alicdn.com/legal-agreement/terms/suit_bu1_b2b/suit_bu1_b2b202002111645_28701.html
11. 1688 开放平台公告列表（未检索到搜索接口限流公告，用于确认"官方未公开"）：https://open.1688.com/support/notice/list

**第三方来源（仅对照，不采信其数字）：**
- 阿里云开发者社区《1688开放平台API真免费？QPS 10的限制怎么破》：https://developer.aliyun.com/article/1752960
- 阿里云开发者社区《1688 接口 QPS 怎么申、被限流了怎么兜底》：https://developer.aliyun.com/article/1772753
- 51CTO《1688 API 官方完整接入手册》（默认 QPS=1、日 3000 次说法）：https://blog.51cto.com/u_15979955/14741432
- CSDN《1688 图搜接口 alibaba.product.image.search 完整使用教程》：https://blog.51cto.com/u_15979955/14771973
- 字节跳动商业开放平台频控文档（**非 1688**，仅作排混淆记录）：https://open.oceanengine.com/labels/12/docs/1699633682588749

## 8. 后续建议（仅最有用项）

1. 登录 open.1688.com 控制台，截图记录当前应用对 `product.keyword.search` 与图搜接口的实际频控值（唯一权威数字来源）。
2. 用 5 个真实商品做一次 1688 搜索接口压测（1→2→5 QPS），记录首个被限流的具体返回（HTTP 码 + 业务错误码），补齐官方未公开口径。
3. 调用百炼 list-quotas 接口核实现账号 qwen3-vl-plus 实际配额。
