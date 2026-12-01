# Ozon 换 API Key 后 403/code 7（Api access disabled）研究笔记

研究日期：2026-11-20。最初研究只做官方第一手资料调研与本地历史证据对照，未新打私有 Ozon 接口、未读取 `.env` 或凭据备份、未改数据库、缓存或业务代码；下方“用户同时替换 Client ID 与 Key 后的实测”是随后经用户明确授权执行的独立验证。官方规则给出 Ozon 官方 URL；未找到的公开信息不当作不存在，推测不当作平台结论。

## 问题

时间线（来自既有记录与父端本地证据）：

1. **2026-11-19**：旧凭据真实成功导入 2 件商品（批次 `4fd587f5297a4252b60927d96e3eceec`，任务 `6078544312`）；本地库 #1/#3 `state=listed`、`stage=imported`，均有原 `task_id` 与 `ozon_product_id`。
2. **2026-11-20（换 key 之前）**：旧 key 调 `/v3/product/info/list`、`/v3/product/list`、`/v1/roles`、`/v1/product/import/info` 已全部返回 **HTTP 403、`code: 7`、`Api access disabled, please contact support`**；curl 与 Python、显式代理与绕过显式代理结果一致。#12 发布失败，无任务号。
3. **经用户授权创建新 key** `ozon-pipeline-20261120`（Client ID `6123964`，非秘密）：后台显示已激活，勾选 `Product` + `Description Category`，授权清单包含 `/v1/description-category/attribute`、`attribute/values`、`/v3/product/import`；默认有效期至 **2027-02-18**。旧 key 未删除，ERP 未动。
4. **换 key 之后**：`/v1/roles`、`/v3/product/info/list`、厨房秤 `17028912/91418` 的属性接口**仍返回 403/7**。#14/#15（`_meta.categoryId` 末两段均为 `17028912/91418`，`data/attr-cache/17028912_91418.json` 均不存在）停留在 `review_pending`。

用户问题：为什么换 key 后“这么多问题”，而旧版本没这种报错。注意两个不许翻转的事实边界：**旧 key 在换 key 前就已 403/7（换 key 不是故障起点）**；**两把 key 同类拒绝 ≠ 整个账号永久封禁，也 ≠ 缺某个角色**。

## 后续实测：用户同时替换 Client ID 与 Key 后恢复

2026-11-20，用户明确说明已在 `.env` 中同时替换两项，并要求重新测试。测试使用 `env -u OZON_API_KEY -u OZON_CLIENT_ID /opt/miniconda3/bin/python3` 启动独立进程，确认加载值与 `.env` 一致，无重复定义、引号或空白问题；不输出 Key。当前 Client ID 为 **4101758**，此前为 **6123964**，测试对象已改变，不是同一 Client ID 下只换 Key。

| 实际请求（2026-11-20 UTC） | 新组合结果 | 观测 |
|---|---|---|
| 13:23:50，`POST /v1/roles` | HTTP 200 | 返回 `roles` 与 `expires_at=2027-02-04T02:23:38.165016Z` |
| 13:23:52，`POST /v3/product/info/list` | HTTP 200 | 查询 `ozp-14`、`ozp-15` 返回 0 件；只证明查询成功且本次响应未包含这两个货号，不证明整店为空 |
| 13:23:54 起，`POST /v1/description-category/attribute`，RU 与 ZH_HANS | 均成功，正常返回 | 强制刷新厨房秤 `17028912/91418`，合并后 41 项，必填 ID 为 85、8229，包含主题标签 23171 与富内容 11254 |

本次走真实 `ozon_client._post` 和 `get_attributes(..., refresh=True)`，不是旧缓存命中或模拟响应；属性成功后按现有代码更新同类目缓存。未测试真实商品导入、OSS 上传、文案或图片生成，因此不能据上述只读成功宣称写入权限或上架端到端均已验证。

确认没有执行中的发布、生图或图搜后，使用同时清除两个旧环境变量的命令重启 8080：`env -u OZON_API_KEY -u OZON_CLIENT_ID /opt/miniconda3/bin/python3 -u review_server.py 8080`。真实浏览器打开 `/review?pid=14`，观察 `attrsState=ready`、无 403 提示、标签和富内容可见且启用、更多属性可见；页面显示 1 项需人工填写的必填属性“品牌”（8229 类型按既有映射从 `type_id` 提交）。未点击生成、保存、入队或发布。

**结论更新**：当前这对凭据可用，图审类目读取已恢复；之前的拒绝不应再泛化为“所有凭据都无法访问”或“接口代码普遍不可用”。更换 Client ID 与 Key 后同一客户端、同一接口能成功，把差异收窄到凭据组合及其对应卖家上下文；但两项同时变化、请求时间也不同，**不能单独证明原 Client ID 填错、原 Key 无效、二者不配对，或原 Client ID 被限制**。原组合的 403/7 仍需原卖家授权信息或平台日志解释；本轮不交叉混配新旧凭据，也不擅自恢复旧配置测试。

**发布风险**：Client ID 变更可能代表切换目标店铺。本地 `listed`、历史商品 ID、货号和审核记录不会自动迁移或变成新店记录；本次未修改它们。发布前必须核对目标店铺身份、币种、税务及历史记录归属，不能把新组合可查询等同于允许向新目标批量导入。


## 官方已证实的规则（均于 2026-11-20 直接核对原文）

### 1. Key 的创建与 Client-Id 配对

- 请求头固定为 `Client-Id` + `Api-Key` 两个都必填（[英文文档 Authorization via API Key][auth-en]、[中文文档][auth-zh] `询问格式`）。官方未说明“Client-Id 与 key 不配对”时的报错形态；[dev.ozon.ru 新闻 505][news-505] 只定义了 key 不存在时的 `404 Invalid Api-Key, please check the key and try again`。
- 生成入口：个人中心 `设置 → 卖家 API`（新版叫 `API 集成` 的 Seller API 标签）→ `生成密钥` → 命名 → **选择访问级别（角色/令牌类型）** → 选择用途（个人使用 / 外部服务并填服务名）→ 生成（[英文文档][auth-en]、[中文文档][auth-zh]、[dev.ozon.ru/start/454][start-454]、[卖家帮助 Working with API][help-api]）。
- key 只在创建时显示一次，之后不可找回；Ozon 检测到可疑活动或系统负载过高**可能撤销 key**（[英文][auth-en]/[中文][auth-zh] 原文均核对）。

### 2. Key 并存与更换

- 官方明确**允许同时创建多个 key**（例如给不同访问级别的多个用户）（[英文文档][auth-en] "You can create several API keys"、[中文][auth-zh] “您可以创建多个API密钥”、[帮助页][help-api]）。已核对材料未说明创建新 key 会使旧 key 自动失效；官方流程里“key 泄露”场景要求删除泄露的旧 key 并新建（[中文文档][auth-zh] `API-密钥泄露`、[dev.ozon.ru/start/297][start-297]）。因此不能把“生成新 key 必然停掉旧 key”当作官方规则；本店旧 key 在此前后台核对时也仍显示已激活。
- 每把 key 可以单独设置 `允许的网络`（IP 段，CIDR）（[帮助页][help-api]、[文档 Edit API key][auth-en]）。本店后台已核对未设置网络限制（既有记录），该项与官方 403 家族里的 `Api-Key is restricted to specific IP addresses` 对不上。

### 3. 有效期（rotation）

- [dev.ozon.ru/news/649][news-649]（2026-02-10）：2026-02-13 起创建的 key 有效期 6 个月（180 天）；旧的“无限期” key 也会在后续宣布日期后被限时。
- [dev.ozon.ru/start/454][start-454]（2026-08-27 更新）：**2026-09-03 起新建 key 一律 90 天**；到期日可在后台 API 集成的表格里看到；旧 key 将统一转成有限期。
- 官方频道提醒 [t.me/OzonSellerAPI/728][tg-728]（2026-11-16）：新 key 3 个月；6 个月期旧 key 用到原到期日，续期只能 3 个月；**原“无限期” key 自 9 月 3 日起一律再给 3 个月**；到期日查后台或 `/v1/roles` 的 `expires_at`。同类公告：[613][tg-613]、[685][tg-685]；`expires_at` 参数见 [620][tg-620] 与文档 [/v1/roles][roles-doc]。
- 对照本店：新 key 2026-11-20 创建、有效期至 2027-02-18（90 天），与新规则吻合。旧 key（“自动化测试”）的创建日期和到期日尚未取得；若原为“无限期” key，可按公告核对是否在 2026-12-03 前后到期。**不能仅凭错误文案认定旧 key 未过期，但旧 key 过期无法单独解释有效期内的新 key 也返回 403/7。**

### 4. 激活/生效延迟

- 本次已核对的官方文档、开发者公告、帮助中心和频道材料中，**未找到明确的 key 生成后“激活延迟/等待生效”规则**。未找到不代表不存在；目前没有依据承诺“等一段时间就会好”。

### 5. 角色边界（官方角色↔方法映射表）

[dev.ozon.ru/start/300 《Маппинг ролей и методов Seller API》][start-300]（2024-08-15 发布，官方自述“方法偶尔会过时，我们尽量持续更新”，即表格可能滞后）给出官方映射：

- **`Description Category`** 角色：`/v1/description-category/attribute`、`/v1/description-category/attribute/values`、`/v1/description-category/tree`、`/v2/category/*`、`/v3/category/attribute`。
- **`Product`** 角色：`/v3/product/import`、`/v1/product/import/info`、`/v2/product/info/list`、`/v2/product/list`、`/v3/product/info/stocks`、`/v3/products/info/attributes` 等。
- `/v1/roles` 与 `/v3/product/info/list` **不在这张表的任何角色里**（已 grep 原文核对）——表没覆盖不代表无权访问，只说明该表不全。

据此：新 key 的 `Product` + `Description Category` 按官方映射覆盖 `/v1/description-category/attribute`、`attribute/values` 和 `/v3/product/import`。结合后台授权清单，现有证据不支持继续以“漏勾上述角色”为首要解释。`/v1/roles` 也返回同样拒绝，进一步说明问题不局限于厨房秤属性方法；**但这不能证明 Ozon 内部先执行哪一层权限判断，也不能确定停用范围。**

### 6. 官方已列出的 key 相关错误——未找到 code 7 的精确定义

[dev.ozon.ru/news/505][news-505]（2025-02-03，官方）列出下列 key 相关错误；[Seller API 英文文档的常见错误表][auth-en] 也包含无效 key、停用、缺角色和 IP 限制文案。**这不是所有 HTTP 403 原因的完整清单。**

| 官方原文 | 状态码 | 官方释义 |
|---|---|---|
| `Invalid Api-Key, please check the key and try again` | 404 | key 无效；不能由此穷尽 Client-Id 与 key 不配对的全部响应 |
| `Api-Key is deactivated, use another one or generate a new one` | 403 | key 已停用/删除 |
| `Api-Key is missing a required role for a method` | 403 | key 角色不匹配该方法 |
| `Api-Key is restricted to specific IP addresses` | 403 | key 限制 IP 来源 |
| `Offer not signed` | 403 | 未签署 offer（合同），见[文档 Getting Started][auth-en]：“offer 过期会限制 Seller API 访问，重新签署恢复” |

文档“常见错误”总表（[英文版 Errors/All methods][auth-en]）另外还有 `Circle is open`、`You have reached request rate limit per second`（429/50 rps per Client-Id）等。

本次在上述官方文档、开发者网站、帮助中心及频道的检索中，**未找到 `Api access disabled, please contact support` / `code: 7` 的精确定义**。这不证明官方任何地方都没有定义；现有公开证据不足以确定是 key、Client ID、合同还是其他策略导致拒绝。

### 7. 官方写明的“可以停你访问”的条款

- [文档 Methods Workflow][auth-en] / [中文对应段落][auth-zh]（原文已核对）：“如果以您的名义出现了很多相同的或错误的请求，我们可以在没有提醒的情况下限制访问 Seller API。”注意措辞是**限制对 Seller API 的访问**，未区分是停 key 还是停账号。
- [文档 Authorization][auth-en]：Ozon 可因可疑活动或过载**撤销 key**。
- [dev.ozon.ru/start/298 《Seller API: как избежать блокировок》][start-298] 描述可疑活动相关的出口 IP 限制，列出的表现包括超时、504 和 `fab_...` 事件号。本店已取得结构化 HTTP 403 JSON，与这些例子不同；**但不能据此排除其他网络出口、边缘节点或平台安全策略**。
- [文档 Limits][auth-en] 的通用请求限额是每 Client ID 每秒最多 50 次，部分方法另有限额；常规超限返回 429。403/7 不符合该常规超限形态，但不能排除另一种访问限制策略。

## 与本地证据的对照：为什么“旧版本没这种报错”

官方规则之外，本地代码历史解释了“报错显隐变化”，这是父端 2026-11-20 提供并回放验证的证据：

1. **凭据加载**：`config.py:5-17` 用 `os.environ.setdefault`，环境变量优先于 `.env`；Ozon 凭据在导入时读取，`ozon_client.py:17-23` 构造模块级 `HEADERS`，改 `.env` 不会热更新。此前及当前已验证的 8080 启动命令显式使用 `env -u OZON_API_KEY /opt/miniconda3/bin/python3 -u review_server.py 8080`，历史核验确认加载新 key。因此“只改文件未重启、仍被旧环境覆盖”有代码上的风险，但不符合此次已核验的切换过程。
2. **缓存差异（当前代码）**：`ozon_client.py:64-101` 只在“version2 非空 + 同类目 + mtime<86400 秒”时直接返回缓存；缓存文件按类目命名、**不区分 key**，换 key 不会清缓存。鼓风机 `17039623/91617` 缓存存在（52 项），厨房秤 `17028912/91418` 缓存不存在。
3. **旧提交的无限期缓存**：`git show c963245:ozon_client.py`（2026-11-14）第 44-51 行——只要 version2 缓存文件存在就**永久使用、无 24h TTL**；同文件 25-33 行已有真实 `HTTPError→RuntimeError`（含 HTTP 状态与上游正文）。所以**旧版本遇到 403 一样会失败**，只是无限期缓存可能长期掩盖外层访问失效；且该提交没有 `listing_form.py`，**不能把它当作用户刚才所用上一版的完整快照**。
4. **无网络回放实验（2026-11-20，父端，零请求零写入）**：载入 c963245 原函数与当前函数，注入同一 52 项缓存和受控 403/7——
   - 25 小时前的缓存：旧提交返回 52 项、零 API 请求；当前代码超 24h 需请求 → 回放 403/7；
   - 1 分钟前的缓存：当前代码也直接返回 52 项、零新请求；
   - 无厨房秤缓存：新旧代码都要请求 → 都被 403 阻断；
   - 对 `LE.category_attributes` 抛旧式 `RuntimeError('HTTP403code7')` → 显示通用“未能读取类目属性，请重试”；抛 `OzonAPIError`（`listing_edit.py:71-86` 区分、`review_server.py:996-1015` 传递、`listing_form.py:295-338` 展示）→ 保留完整 403/7 受控诊断。断言全部通过。
   - 边界：这证明“错误显隐机制”，**不能证明上一次页面实际命中了哪个缓存**。
5. **同一依赖源，一处 403 多处报障**：类目读取、商品详情读取、导入和回执查询共用 Seller API 出口。403/7 可能同时影响多项操作，本次只读实测覆盖的是商品列表、类目和原导入回执。 [listing_worker.py](../../listing_worker.py) · [ozon_client.py](../../ozon_client.py)
6. **其他服务不受 Ozon key 影响**：Seerfar 用 `SEERFAR_API_KEY`（`seerfar_client.py:24-28`）、1688 用 OAuth keyring + 百炼（`sourcing_agent.py:4-5,27`）、图片/文案用百炼与 Packy（`image_worker.py:30-32`、`content_agent.py:24`），`config.py:14-24` 各自独立。进度 UI、生图、找货的问题**不能归咎于 Ozon key**。
7. **“旧版不显示错误 = 接口成功”不成立**：本地 11-19 有真实成功记录（#1/#3 `imported` 带 `task_id`/`ozon_product_id`），11-20 的既有记录显示旧、新 key 均发生 403/7（#12 失败无任务号，#14/#15 无 listing 任务）。缓存命中与错误被通用提示替代，能解释“没看到同样报错”的机制；**没有足够记录认定用户上一次页面实际走了哪一种路径**。

## 假设的排除、存疑与未知

| 假设 | 状态 | 依据 |
|---|---|---|
| 新 key 漏勾 Description Category / Product | **现有证据不支持** | 后台已核对角色；[官方映射表][start-300] 覆盖所需方法，不能用漏勾角色解释已有证据 |
| Client-Id 与 key 不配对 / key 串填错 | **可能性降低，不能只凭状态码排除** | 后台 Client ID、掩码和启动加载已核对；[官方文案][auth-en] 区分无效 key，但没有穷尽配对错误的全部形态 |
| 换 key 是故障起点 | **与已知时间线矛盾** | 旧 key 在换 key 前已 403/7；这不证明新 key 的所有条件均正确 |
| 新版错误展示凭空制造平台 403 | **与独立请求证据矛盾** | 既有 curl 请求也返回 403/7；缓存和错误处理改变的是触发请求及展示时机 |
| 只有 Python 客户端或显式代理导致 | **现有证据不支持** | 既有 curl/Python、显式代理/绕过结果一致；未排除它们仍共享的网络出口或平台策略 |
| start/298 所举 IP 限制情形 | **典型形态不符，未完全排除网络策略** | 官方例子主要是超时/504/事件号；本店是结构化 403 JSON |
| 常规请求限流 | **典型形态不符** | 官方常规超限为 429；不能因此排除其他访问限制 |
| 旧 key 过期/停用 | **待核对，不能独立解释新 key 同拒** | 旧 key 到期日未取得；新 key 在已知有效期内也返回同样拒绝 |
| 新 key 激活延迟 | **未知，无已找到的官方规则支持** | 不承诺等待即可恢复 |
| 账号、合同或其他共享访问策略 | **待证实假设** | 两把 key 同拒与该假设相容；ERP key 当前可用性未观测，不能认定所有 key 或整个账号永久停用 |
| 风控触发重复/错误请求条款 | **未知** | 官方允许限制访问；本轮未取得完整调用量、平台风控记录或触发判定，不能归责于本项目或 ERP |
| offer/合同未签 | **待核对，公开示例文案不同** | 官方示例是 `Offer not signed`；需后台或平台确认实际合同状态 |

## 最小只读判别方案（不新打私有 API）

目标：区分“**key 级问题**（这两把 key 特有）”与“**账号级共享策略**（该 Client ID 下所有 key 一起被拒）”。现有证据只覆盖项目两把 key。

1. **首选查既有 ERP 成功日志或平台日志（零新请求）**。只比较同一 Client ID、相同端点及重叠时间窗：ERP 同期成功会削弱“账号下所有 key 无差别停用”的假设；同期也为 403/7 则增加共享策略的可能。两种情况都不能仅凭本地日志确定平台内部原因。只读已有日志，不动 ERP 凭据。
2. 卖家后台只读核对（不发 API 请求）：`设置 → 卖家 API / API 集成` 里两把 key 的状态与到期日（对照 `expires_at` 规则）、通知中心有无 API/合同相关公告、合同（offer）状态是否正常。
3. 若用户日后授权再发请求，最小集合是**任一 key 调一次 `/v1/roles`**（只读、key 自描述）：成功返回角色与 `expires_at` → 问题收窄到个别方法；仍 403/7 → 维持“访问层拒绝”结论。是否执行由用户决定，本研究未执行。
4. 现有工具无法读取平台访问判定；需要 Ozon 支持或账号方提供服务端解释。

## 支持工单所需的非敏感信息

- Client ID：`6123964`；店铺/法人名称（用户自填）。
- 现象：`POST /v1/roles`、`/v3/product/info/list`、`/v1/description-category/attribute`（厨房秤 `17028912/91418`）返回 HTTP 403、`code: 7`、`Api access disabled, please contact support`。
- 时间窗：2026-11-19 曾成功导入（任务 `6078544312`）；2026-11-20 已发生多次 403/7，换新 key 后仍出现。提交工单时附实际请求时间与时区；本地历史时间尚未完整换算，**不将其标作 UTC，也不声称中间始终连续失败**。
- 涉及 key（**只给名称与创建日期，绝不给 key 值或认证头**）：`ozon-pipeline-20261120`（2026-11-20 创建，Product + Description Category，`expires_at` 2027-02-18）与旧 key“自动化测试”（创建日期待查，后台显示已激活）。
- 若平台要求，提供实际请求的公网出口 IP、网络方式及对应时段的调用统计；不发送凭据，也不声称已验证静态 IP、非 VPN 或不存在重试风暴。
- 想问 Ozon 的具体问题：code 7 / `Api access disabled` 的官方定义是什么？针对的是 key、Client ID 还是合同？恢复条件与预计时间？

## 证据如何复核

**官方一手（2026-11-20 浏览器直读原文）**：[Seller API 英文文档][auth-en]（Authorization via API Key、Methods Workflow、Limits、Errors/All methods、Getting Started 全文）、[中文文档][auth-zh]（授权段对照）、[dev.ozon.ru/news/505][news-505]（key 相关 403/404 官方枚举）、[dev.ozon.ru/start/300][start-300]（角色↔方法官方映射）、[dev.ozon.ru/start/454][start-454] 与 [news/649][news-649]（key 有效期新规）、[dev.ozon.ru/start/298][start-298]（IP 封锁）、[卖家帮助 Working with API][help-api]、官方频道 [728][tg-728]/[613][tg-613]/[685][tg-685]/[620][tg-620]（t.me 公开预览直读）。

**官方访问的失败与限制记录**：docs.ozon.ru 与 dev.ozon.ru 对无浏览器客户端返回 307 循环或 “Antibot Challenge Page”（403），内置 read 工具直连超时；最终经真实浏览器渲染取得全文，文本已存 `/tmp/ozres/apidocs_en.txt`、`apidocs_zh.txt`、`dev_300.txt`、`dev_454.txt`、`dev_649.txt`、`dev_297.txt`、`help_api_intro.txt`（临时文件，仅本次研究用）。官方渠道检索 `Api access disabled` / `code 7` 无结果——**这是“未找到”，不是“官方否认存在”**。

**本地证据（父端提供，均可复核）**：`config.py:5-17`、`ozon_client.py:17-23,64-101`、`git show c963245:ozon_client.py:25-33,44-54`、`listing_edit.py:71-86`、`review_server.py:996-1015`、`listing_form.py:295-338`、`listing_worker.py:493,503,517,520`、`data/gen/1074182789577/spec.json`、`data/gen/912710213650/spec.json`、`data/attr-cache/17039623_91617.json`（存在）、`data/attr-cache/17028912_91418.json`（不存在）、本地库 #1/#3/#12/#14/#15 状态、无网络回放实验（当日，零请求）。既有事件记录见 [ozon-product-import-field-spec.md](ozon-product-import-field-spec.md) 84-105 行。

**明确的责任与不确定性边界**：本地旧设计失误（无限期缓存、隐藏字段、丢失具体异常）解释了“为什么可能看不到同样错误”，不解释平台 403/7 的具体原因；换 key 发生在已观测到的故障之后。当前只证明项目旧、新两把 key 被拒，不把它升格为“整个账号永久封禁”。

[auth-en]: https://docs.ozon.ru/api/seller/en/
[auth-zh]: https://docs.ozon.ru/api/seller/zh/
[news-505]: https://dev.ozon.ru/news/505-Izmenenie-otdavaemykh-oshibok-sviazannykh-c-API-kliuchami-Seller-API
[start-298]: https://dev.ozon.ru/start/298-Seller-API-kak-izbezhat-blokirovok
[start-300]: https://dev.ozon.ru/start/300-Mapping-rolei-i-metodov-Seller-API
[start-454]: https://dev.ozon.ru/start/454-Novye-pravila-raboty-s-API-kliuchami-v-Seller-API
[news-649]: https://dev.ozon.ru/news/649-Obnovlenie-pravil-raboty-s-API-kliuchami-Vazhnye-izmeneniia-v-rabote-s-Ozon-Seller-API
[start-297]: https://dev.ozon.ru/start/297-Kak-rabotaet-Seller-API-avtorizatsiia-nastroika-i-pervye-shagi
[help-api]: https://global-help.ozon.com/en/api/intro
[roles-doc]: https://docs.ozon.ru/api/seller/en/#operation/RoleAPI_Roles
[tg-613]: https://t.me/OzonSellerAPI/613
[tg-620]: https://t.me/OzonSellerAPI/620
[tg-685]: https://t.me/OzonSellerAPI/685
[tg-728]: https://t.me/OzonSellerAPI/728
