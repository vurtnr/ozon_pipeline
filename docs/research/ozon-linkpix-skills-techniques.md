# Research: autoagc/linkpix-skills — Ozon 相关技术提取（供 ozon-pipeline 反馈）

> 研究日期：2026-11-16 · 触发：调研公开仓库 https://github.com/autoagc/linkpix-skills 中一切 Ozon 相关 + 可迁移的电商图/市场技法
> 证据等级声明：本文所有引文均来自本研究运行时**直接抓取的仓库原文**（GitHub API + raw.githubusercontent.com），标注 [direct]；对未逐一读取的文件仅登记存在性，推断一律标注 [inference]。
> 本任务为只读研究：未修改 ozon-pipeline 任何代码，未调用任何付费 API。

---

## 0. 任务第 4 项核验：仓库状态

**仓库公开、非空、Ozon 内容丰富 —— 不触发"私有/404/无 Ozon 内容即停止"条款。**

- GitHub API `GET /repos/autoagc/linkpix-skills` 返回 HTTP 200：`"private": false`、`"visibility": "public"`、`"license": {"key": "mit"}`、`"default_branch": "main"`、`created_at: 2026-08-20T08:07:22Z`、`pushed_at: 2026-11-06T02:31:21Z`、36 stars / 3 forks / 1 open issue。[direct]
- Git tree（recursive）列出根目录：`README.md`(74,484 B)、`LICENSE`(1,079 B)、`.gitignore`、`scripts/sync_catalog.mjs`、`skills/`（每技能 `SKILL.md` + `_meta.json`，另有 `_slugs.json`/`_slugs.txt` 索引）。[direct]
- Ozon 命中：29 个以 ozon 命名的技能目录（§1.3），另含 Wildberries/1688/跨境界邻技能。[direct]

---

## 1. 仓库清单

### 1.1 身份与活跃度
| 项 | 值 | 来源 |
|---|---|---|
| 归属 | org `autoagc`（LinkPix / 青虎AI，iqinghu.com；`_meta.json` `ownerId: "iqinghu.com"`）| [direct] API + `skills/linkpix-ozon-image/_meta.json` |
| 定位 | "322 个技能"，中文写就，面向中国跨境电商卖家 | [direct] README："共 **322 个技能**"、"**Skill content is written in Chinese** and targets China cross-border e-commerce sellers." |
| License | MIT（README 末尾 "[MIT](LICENSE) © 青虎AI"；API `license.spdx_id: "MIT"`）| [direct] |
| 创建 | 2026-08-20 | [direct] API |
| 最近推送 | 2026-11-06（本次研究日 2026-11-16 前 10 天）；`linkpix-ozon-image` `_meta.json` `publishedAt: 1788134400000`（≈2026-09-01，[inference] epoch 换算），版本 0.1.4 | [direct] |
| 内容新鲜度旁证 | 技能正文含实测日期："2026-08-18 实测"（401 行为）、"2026-10 快照"（1688 图搜基价）、qhkit 版本门禁 0.14.0+/0.15.0 | [direct] SKILL.md |
| 主语言 | JavaScript（仅 `scripts/sync_catalog.mjs`；技能本体全是 Markdown 提示词） | [direct] API + 脚本原文 |
| ⚠️ 小矛盾 | 仓库 description 写 "85 个电商 AI Agent Skills"，README 写 322 | [direct] 两者并列；判定：description 陈旧——`sync_catalog.mjs` 代码证明 README 计数由脚本按目录实时重算（`共 **${slugs.length} 个技能**`），description 无此机制 [inference] |

### 1.2 结构与依赖模型
- 格式：Agent Skills 规范，`skills/<slug>/SKILL.md`（必需）+ `_meta.json`（可选 references/scripts/assets）。[direct] README "技能格式"节
- 目录自动同步：`scripts/sync_catalog.mjs` 从目录重算 README 表格与 `_slugs.json/txt`，`--check` 模式不一致即抛错（CI 门）。[direct] 脚本原文
- 依赖（README 表，脚本自动统计）：`qhkit` CLI 150 个、青虎 MCP 29 个、`qhkit mcp`（数据工具）139 个、本地 ImageMagick/ffmpeg 8 个。**关键性质：数据与生图全部经由青虎云端收费服务（iqinghu.com API，积分计费），CLI 只是把本地图片上传换 URL 再轮询取结果。**[direct]

### 1.3 Ozon 相关技能全集（29 个 ozon 命名 + 邻接）
| 类别 | 技能 | 依赖 | 本研究读取深度 |
|---|---|---|---|
| Ozon 图 | `linkpix-ozon-image`（SKILL.md 13,652 B）| qhkit | **全文读取** |
| Ozon 选品场景 | `qinghu-ozon-hot-product`（爆款跟卖与选品）、`qinghu-ozon-bluesea-hunter`（蓝海赛道）、`qinghu-ozon-keyword-picker`（关键词选品）、`qinghu-ozon-shop-intercept`（竞店截流） | MCP / qhkit mcp | **4 篇全文读取** |
| Ozon 数据工具（每工具一技能） | `qinghu-ozon-brand-detail/-products/-rank`、`-category-l1/l2/l3/-rank/-sales/-trend`、`-china-zone-products`、`-keyword-detail/-products/-rank/-trend`、`-market-trend`、`-product-detail/-keywords/-rank/-tracker/-trend`、`-shop-detail/-products/-rank/-trend`（共 24 个） | qhkit mcp | 清单经 README + `_slugs.txt` 核实；正文未逐一读取（薄封装）[inference] |
| 总入口 | `qinghu-ecom-sourcing`（选品/分析/采集/上架路由，覆盖 Ozon） | MCP | **全文读取** |
| 邻接（俄语区/货源/跨平台） | `linkpix-wildberries-image`（WB 俄语区图）、`linkpix-1688-image`（1688 B2B 图）、`qinghu-1688-image-search`（1688 以图搜货）、`linkpix-gpt-image-2-6-crossborder-image`（含 Ozon 多平台）、`linkpix-main-image-set`（通用套图）、`linkpix-main-image-clone`（爆款主图复刻） | qhkit | **全文读取** |

---

## 2. 逐技法提取与反馈提案（按预期价值排序）

> 每条：仓库原文路径 + 引文 → 它做什么 → 映射到我们哪个模块的提案。引文为原文摘录（去除 Markdown 加粗记号）。

### T1（价值：高）Ozon 爆款选品作战手册：双榜对照 + 趋势验真 + 四档策略决策表
- **源**：`skills/qinghu-ozon-hot-product/SKILL.md`
- **引文**：「看榜 → 挑款 → 验趋势 → 定跟卖还是改良」；「重点用好「中国专区产品列表」——中国卖家在卖什么、卖得怎么样，是最贴近自己供应链的参照系。」；「总榜告诉你市场在买什么；中国专区榜告诉你中国卖家能打到什么位置。后者出现的款，供应链和物流方案通常是跑通的，跟卖风险更低。」；「关注价格带、销量、评分、上架时长——上架不久就冲上榜的款最值得看。」；「销量是持续爬坡还是单周异动；价格有没有一路下探（价格战信号）。必要时用 queryproductinfotracks 看它改过什么（改标题/改主图/改价往往对应一次起量）。」
- **决策表**（同文件）：「趋势稳、价格稳、卖家不多 → 直接同款跟卖」「趋势好但价格战激烈 → 差异化改良（配色、套装、赠品、规格）」「单周暴涨后回落 → 大概率一波流，放弃」「评分低但销量高 → 差评就是改良方向，机会最大」
- **它做什么**：用青虎 MCP 工具族（`queryhotproductrankings` / `querycnzoneproductrankings` / `queryproducttrendsnapshots` / `queryproductinfotracks` 等）跑候选款筛选与策略分档。
- **提案 → `selection_policy.py` + 热销品挑选人工确认点**：不引入其数据源也可直接搬**启发式本身**，作为 Seerfar 热销榜单的参考列（我们 GLOSSARY 规定机器评分仅作列表参考、不自动淘汰，四档策略表恰好是给人看的建议列，与其兼容）：①趋势形态分类（持续爬坡/单周异动=一波流）；②价格连续下探=价格战信号列；③"上架不久即上榜"加权提示列；④评分低×销量高=改良机会列；⑤若接入其 `querycnzoneproductrankings`，"中国专区同款已跑通"可作为货源可达性的强先验。见 §3-R4 的合规保留意见。

### T2（价值：高）9 图套图的逐卡职责表 + 反编造验收规范（对我们 9 卡规范的独立外部印证）
- **源**：`skills/linkpix-main-image-set/SKILL.md`
- **引文**：「首图负责识别商品和核心利益点，后续图依次解释场景、结构、尺寸、细节、使用方式和可信证据。不要做六张只有背景不同的重复图。」；示例表首图行：「杯体占画面约 65%，干净浅色背景；主标题"600mL 大容量随行杯"……容量需有资料依据」；细节行：「杯口、杯壁和提环三联细节；只写已确认材质……不臆造钢材等级、保温时长或检测认证」；收束行：「办公桌/健身两场景拼接，保留活动信息区……促销、价格和赠品未知时保持空白」；「统一视觉规范：1:1 方图、主体边缘完整、同一杯体与色号、统一光向和阴影、文字安全区不少于画面边缘 8%、每张只表达一个核心信息。」；「促销价、销量、排名、检测结论和平台认证未知时留空，改用中性占位符并列出待确认项。」；「不把「减少倾洒」夸大为绝对不漏」；「生成成功后逐张核对商品结构、颜色、Logo、文字、数量和链接可用性」；「部分失败时保留成功项，列出失败序号和可恢复信息，不重做整批。」；「imageCount 不传时默认 9 张」
- **它做什么**：平台无关的主图+轮播套图规划与生成规范（先出逐卡方案，人工确认费用后再生成）。
- **提案**：
  1. **印证**（不改动）：其卡序"首图 65% 白底/场景/结构特写/尺度参照/三联细节/双场景拼接+促销留白"与我们 9 卡新规范（`docs/research/ozon-image-9card-style-replacement.md` 附录 A 卡1–卡6）几乎逐卡同构，且该仓库与本团队无关联——这是对 9 卡漏斗设计的独立第三方印证，降低换规范风险。
  2. **可采纳 → `text_overlay.py`**：「文字安全区不少于画面边缘 8%」可作为贴字函数的硬边距常量（叠加我们已有的"左下角标区留空"规则）。
  3. **可采纳 → `content_agent.py` validate()**：「未知留空+中性占位符+待确认项清单」是把数字溯源闸前移到 spec 层的表述——数字缺失时产出占位符而非硬编；「不夸大为绝对」对应俄语文案禁绝对化承诺（Лучший/100% 类），可进 BANNED 词表。
  4. **印证**（不改动）：「部分失败保留成功项，不重做整批」= 我们"部分 slot 失败照常进审图"既有行为的外部同款做法。

### T3（价值：中高）积分预算纪律：同参数先估价、只认信封实扣、单轮调用上限、尾部成本行
- **源**：`skills/linkpix-ozon-image/SKILL.md`、`skills/qinghu-ozon-hot-product/SKILL.md`、`skills/qinghu-1688-image-search/SKILL.md`（各技能同款条款）
- **引文**：「提交前确认（硬规则）：generate 会创建任务、消耗积分，发起前必须把本次提交的关键参数一次性列给用户……以及 estimate 报出的预计扣除积分……等用户明确同意后才能执行提交」；「实扣多少看返回信封里的 pointCost……pointCost ÷ 10000 = 青虎积分」；「只认信封层的 pointCost，绝不去业务数据里翻积分字段——工具返回的业务文本里常带 charge_points / points_balance……照抄业务文本会把用户的账算错」；「同一轮回复内工具最多调 10 次」；「失败：转述 CLI 的 message……不要重试轰炸」；1688 图搜「单次基价参考约 1 青虎积分（2026-10 快照，会调整），报价前先跑 qhkit mcp estimate」
- **它做什么**：把"预算熔断"写成 Agent 操作协议：事前估价→人工授权→只信信封字段→调用配额→失败不轰炸→固定格式成本汇报。
- **提案 → 生图队列成本账 & Seerfar/百炼预算闸**：三条可搬的防御细节：①"报价必须用与 generate 完全相同的参数跑 estimate，参数变了要重新报价"——防旧价快照；②"成本数字只认信封层字段，业务文本里的积分字段是另一套口径"——我们汇报 `GATE_CN "$0.03×8"` 时同理只认百炼实返用量字段，不抄响应正文文案；③"同一会话首次调用前一次性列全工具+费用征一次授权"——可映射为我们热销品挑选确认点的一次性预算预算提示。与既有预算熔断同向，不新增不变量。

### T4（价值：中）爆款主图风格复刻：双参考图 + 品牌/文字排除约束
- **源**：`skills/linkpix-main-image-clone/SKILL.md`
- **引文**（完整提示词模板）：「分析图1的构图版式、配色方案、光影氛围与视觉风格，将图2的商品按照相同的风格重新生成一张主图；只借鉴风格与版式，不要出现图1中的商品、品牌名、logo 或水印」；「关键约束「不要出现图1中的商品/品牌名/logo/水印」必须保留——只复刻风格，不抄袭品牌元素。」；「参考图里有文案版式时，让用户提供自己的替换文案写进提示词。」；「这是生成式重绘，不是像素级修图——主体细节可能有轻微差异，出图后应引导用户核对关键细节（文字、logo、商品结构）。」；「直接照搬他人图片素材（不换商品）不属于本技能，涉及侵权风险应提醒用户。」
- **它做什么**：图1（竞品爆款图）只提取版式/配色/光影风格，图2（自家商品）为内容主体，显式排除图1 的商品/品牌/logo/水印，文案由用户提供。
- **提案 → `style_optimizer.py`**：我们曾因 style_ref 模版图自带文字被 I2I 一并迁移而整体停用 STYLE_REFS（`docs/research/ozon-image-set-hot-logic.md` §5）。该技能给出一条**更安全的重新启用路径**：把竞品图当"风格提取源"而非"版式源"，提示词显式排除其商品/品牌/文字，且需要贴字的版式一律交还 PIL。若未来要做"对标头部 listing 的 vivid 风格"，按此模板先小样本试验，仍需 VL 闸兜底（见 §3-R6）。

### T5（价值：中）无数据时的降级纪律：候选=研究假设、指标口径分离、成本表只留公式
- **源**：`skills/qinghu-ozon-keyword-picker/SKILL.md`
- **引文**：「没有实时数据时，交付明确标注的选词假设和验证计划，禁止编造搜索量、排名、竞争度或利润。」；「区分搜索指数、搜索量、曝光、订单金额、转化率与供需比……不能把指数当绝对搜索次数，不能凭供需比一个指标就称为蓝海。」；「为每个方向准备成本表：到岸成本、平台佣金/履约费、推广成本与退货预留；费用未知时不计算或虚构利润。没有供应商报价时，只给待填项和计算公式。」；「至少用需求、趋势、竞争商品三个角度支持做款判断；数据不足就标「待验证」，列出缺哪项证据。」；「无密钥、无网络、用户未授权付费时，完成下面的候选词与验证计划，不只回复「请提供 APIKey」。」
- **它做什么**：关键词选品的证据纪律——离线也能交付（假设+验证计划），绝不编数。
- **提案**：①与我们的数字溯源/need_confirm 语义完全同向，可作为 `content_agent.py` 提示词措辞参考（"未找到来源的数字→留空/占位+待验证清单"，而非让 LLM 自行填数）；②其"指数≠搜索量、单一供需比≠蓝海"的口径警告适用于我们评估任何选品数据源（含 Seerfar）的指标解读；③成本表"费用未知→只留公式不填数"可直接被 `pricing.py` 的毛利预估逻辑引用（佣金档已有本地 `data/ozon-commission.json`，履约/退货未知项按其做法显式留白）。

### T6（价值：中）竞店截流分析框架：相似规模优先 + 出单矩阵 + 切入时机
- **源**：`skills/qinghu-ozon-shop-intercept/SKILL.md`
- **引文**：「优先选规模相近、增速快的店——照抄行业老大通常抄不动。」；「整体在涨的店才有参考价值，在掉的店抄了是接盘。」；「主力款：销量集中在哪几个品（通常 20% 的品贡献 80% 的量）；品类结构：是深耕一个细分还是横向铺货；价格阶梯：引流款 / 利润款 / 形象款分别在什么价位。」；「在它评论还少、排名还没稳的时候切进去，才叫截流；等它成了爆款再跟就是接盘。」
- **它做什么**：对标店铺拆解（涨势过滤→出单矩阵→新品监控→复刻建议）。
- **提案 → `selection_policy.py` 参考列**：「引流款/利润款/形象款」价格阶梯与"20% 品贡献 80% 量"是给人工热销品挑选步骤的好参考视角；"评论少+排名未稳=切入窗口"可作为候选的时间窗提示列。均为参考信息，不自动淘汰（守我们闸门语义）。

### T7（价值：中低，但零成本）俄区审美偏好佐证：「沉稳、实用性」
- **源**：`skills/linkpix-ozon-image/SKILL.md`
- **引文**：「适配俄罗斯消费者的审美偏好（注重沉稳、实用性），提升俄罗斯本土市场的转化率」；「平台适配要点：俄罗斯实用风：白底合规、卖点俄文、沉稳不花哨。」
- **它做什么**：Ozon 图技能把"沉稳实用"定为俄区默认风格取向（描述 + 配方两处）。
- **提案 → `image_worker.py` / 9 卡 vivid/calm 分派决策**：第三方服务商与我们内部判断（calm=俄区主流审美假设）独立同向，可作为 vivid/calm 拍板时的一个行业观察数据点。注意其无数据支撑，属观察性佐证 [interpretation]。

### T8（价值：决策项）24 个 Ozon 数据工具 + 1688 图搜工具：潜在 Seerfar 补位/备份
- **源**：`README.md` 清单 + `skills/qinghu-ozon-hot-product/SKILL.md` 工具表 + `skills/qinghu-1688-image-search/SKILL.md`
- **引文**：`querycnzoneproductrankings`（中国专区产品榜——"Ozon 中国专区（跨境卖家）商品销售数据"）、`queryproductinfotracks`（"按商品 ID 追踪价格变化、评论数、评分、竞品跟卖和变体（默认 30 天，最多 90 天）"）、`queryproducttraffickeywords`（自然/主题/广告流量词）；1688 图搜 `1688goods_image_search_global` 排序「可选 `复购率排序` / `价格降序` / `价格升序`」。
- **提案 → 选源/选品数据层（需用户拍板，非研究结论）**：若 Seerfar 热销榜出现缺口（如跨境卖家视角榜单、单品 90 天追踪、流量词反查），该工具族是现成补位选项；1688 图搜可作我们图搜链路的灾备。**前提**：接受第二家付费数据供应商 + 供应商图片上传到青虎云（§3-R3）。`qinghu-ecom-sourcing` 自述「数据来源是青虎收录的第三方数据，与平台后台可能有口径差异，重要决策提醒用户以后台为准」——口径风险需实测校验后再信。

### T9（价值：低）类目蓝海闸：大盘基准先行 + 饱和度双指标 + 限量输出
- **源**：`skills/qinghu-ozon-bluesea-hunter/SKILL.md`
- **引文**：「判断标准很朴素：增速快 + 头部还没垄断 + 中国卖家能打 = 值得进。」；「先拿大盘基准：querymarkettrendsnapshots 不知道全站在涨多少，就无法判断某个类目的增速算快还是算慢。这一步不能省。」；「热销榜 Top 商品的销量集中度高＝头部通吃；品牌 Top 榜里都是本土大牌＝品牌壁垒高。两者都低的类目，新卖家才有空间。」；「给 2~3 个推荐赛道……不要一次给十个，选择过多等于没选。」；「劝退名单：看着热闹但已经饱和的类目，以及劝退理由。」
- **提案 → 类目黑白名单维护流程**：我们类目范围由系统黑白名单决定、不对用户开放；该技能的"增速必须相对大盘归一化"+"销量集中度×品牌集中度双饱和指标"+"输出限 2–3 条+劝退名单"可作为我们今后调黑白名单时的分析清单。价值低仅因频次低（名单非日更）。

---

## 3. 冲突与风险（对照我们的用户既定不变量 + Ozon 平台规则；只标记，不盲推）

| # | 风险 | 证据 | 与我们哪条不变量冲突 | 处置建议 |
|---|---|---|---|---|
| R1 | **AI 在图上直接渲染俄语文字**。WB 技能「并能直接生成带俄文排版的高清图」；Ozon 技能「活动图/卖点图可用批量译图把中文主图翻成俄语」（`linkpix-wildberries-image/SKILL.md`、`linkpix-ozon-image/SKILL.md`）[direct] | 违反**文字双轨制/AI-zero-text**（官方证据：qwen-image 只保证中英文，西里尔有字母级错误；我们已因此建立 VL 成品文字闸） | **不采纳**这两条路径。我们的 PIL 贴字轨是被官方文档+乱码事故双重支撑的架构，不因第三方图省事回退 |
| R2 | **促销文案示例违规**。Ozon/1688/WB 图技能配方示例均写 `"customCopy":"限时5折"` [direct] | Ozon 禁封面促销词（скидка/折扣类）；我们 `content_agent` BANNED 词表（скидка/цена/% 等）会直接毙掉此类文案 | 该仓库不能当 Ozon 合规规则源；其示例若照抄会过不了我们自己的内容闸 |
| R3 | **供应商/商品图片出境到第三方云**。qhkit「CLI 自动上传换取 URL」、生图与全部选品数据走 iqingsu.com（iqinghu.com）收费云 [direct] | 数据流新增出境面；叠加第二家付费供应商（与 Seerfar 并存），预算熔断需覆盖新口径（青虎积分 ≠ Seerfar 积分 ≠ 百炼 token） | 若启用 T8 需用户先拍板数据流与预算口；生图建议继续走百炼直连，不换 qhkit |
| R4 | **跟卖/IP 风险被显式外推给用户**。「趋势稳、价格稳、卖家不多 → 直接同款跟卖」但其边界节写「跟卖前的品牌授权、专利与合规风险要用户自行核查」[direct] | 我们毙品死因含「侵权风险」、热销品挑选是人工确认点（闸门只杀不放；机器建议仅供参考） | T1 决策表只可作为人工挑选界面的建议列；不得让"直接跟卖"档自动放行候选。品牌风险列建议补进人工核对清单 |
| R5 | **AI 图内数字绕过数字溯源**。套图模式把 customCopy 文案烧进生成图（返回成品图，无文本层）[direct: 调用契约只返回图片 URL] | 我们的数字溯源闸校验 LLM 文本产出的数字来源；像素里的数字无法机审 | 凡走第三方整图生成，都会丢失文字层的可追溯性——这是维持自建 I2I+PIL 管线的最强理由之一（记录为架构论据） |
| R6 | **风格复刻的盗图邻接风险**。Ozon 盗图罚分；`linkpix-main-image-clone` 自身也承认「直接照搬他人图片素材……涉及侵权风险」[direct] | 其防线只是提示词级排除；无机器校验。我们 style_ref 已有文字迁移前科 | T4 若试点：仅提风格不提版式文字，出图过 VL 文字闸 + 人工图审；头部竞品图相似度高的构图慎用 |
| R7 | **仓库无 Ozon 官方规范数字**。`linkpix-ozon-image` 只说「Ozon平台规定的白底图」等定性描述，无 3:4/900×1200/角标安全区/俄语条款等任何硬数字 [direct] | 若把该仓库当规则源会引入空洞规范 | Ozon 硬规则以我们 `docs/research/ozon-image-9card-style-replacement.md` §1（seller-edu 一手）为准，仓库仅作生产技法参考 |
| R8 | **"免费"文案不可信之自查教训**（正向风险提示）。青虎技能自曝：「有的工具描述写着「免费」实际照样扣积分（1688 那几个就是）」以及「HTTP 状态码永远是 200，isError 也可能骗人」「缺必填参数时返回的是 isError: false 但内层 code:500」[direct] | 不冲突，反而是我们集成任何外部 API（含 Seerfar/百炼）时值得写进健壮性检查单的模式：成功判定三层核 + 信封字段计费 + 间歇性 401 先原样重试一次 | 采纳为集成检查单条目，不涉及不变量变更 |

---

## 4. 矛盾记录
1. **技能总数**：仓库 description "85 个" vs README/sync 脚本 "322 个" —— 判定 description 陈旧（README 计数由 `sync_catalog.mjs` 按目录自动重算，脚本原文可证）。两说并存记录于此。[direct + inference]
2. 未发现 Ozon 技法层面与我们文档的实质矛盾：其「套图缺省 9 张」「首图 65% 占比」「未知留空」等与我们 9 卡规范同构；其「1:1 方图」出现在通用（抖音向）示例中，非 Ozon 场景，与 Ozon 3:4 不构成矛盾（Ozon 专属配方未给尺寸，留空交由 options）[direct + interpretation]。

## 5. 缺失证据 / 未验证
1. **qhkit 云端「套图模式」成图是否内嵌 AI 文字**：未运行（需青虎密钥+积分），不可验证；R1/R5 按"无法保证零文字"保守处理。
2. 24 个 `qinghu-ozon-*` 数据工具的逐一入参/计费未读（薄封装，存在性经 `_slugs.txt` + README 双重核实）；`_meta.json` 仅读了 ozon-image 一个样本。
3. `_slugs.txt` 未逐行数数验证 322（README 数字由其脚本自动生成，置信度高但非独立复核）。
4. 青虎 Ozon 数据对 Ozon Global realFBS（我们的店铺形态）覆盖口径未知——`qinghu-ecom-sourcing` 自承与平台后台有口径差异。
5. `linkpix-ozon-image` 等图技能的实际出图质量/西里尔渲染水平：无实测样本，全部效果性描述（"提升转化率"）均未验证。

## 6. 来源
**保留（一手=本研究直接抓取的仓库原文）**
- GitHub API repo metadata: https://api.github.com/repos/autoagc/linkpix-skills — 公开性/MIT/日期/星标
- Git tree recursive: https://api.github.com/repos/autoagc/linkpix-skills/git/trees/main?recursive=1 — 目录清单与文件尺寸
- README.md: https://raw.githubusercontent.com/autoagc/linkpix-skills/main/README.md — 322 技能清单、依赖统计、MIT
- skills/linkpix-ozon-image/SKILL.md、skills/linkpix-ozon-image/_meta.json — Ozon 图技能全文/归属版本
- skills/qinghu-ozon-hot-product/SKILL.md、skills/qinghu-ozon-bluesea-hunter/SKILL.md、skills/qinghu-ozon-keyword-picker/SKILL.md、skills/qinghu-ozon-shop-intercept/SKILL.md — 四篇 Ozon 选品场景技能全文
- skills/qinghu-ecom-sourcing/SKILL.md — 总入口全文
- skills/linkpix-main-image-set/SKILL.md、skills/linkpix-main-image-clone/SKILL.md、skills/linkpix-1688-image/SKILL.md、skills/linkpix-wildberries-image/SKILL.md、skills/qinghu-1688-image-search/SKILL.md — 可迁移技法全文
- skills/_slugs.txt、scripts/sync_catalog.mjs — 目录索引与自动同步机制
- 我方不变量：ozon-pipeline `GLOSSARY.md`、`docs/research/ozon-image-set-hot-logic.md`、`docs/research/ozon-image-9card-style-replacement.md`（本地读取，2026-11-16）

**降权/未采**
- 腾讯 SkillHub / AlphaClaw / ClawHub 等分发渠道（README 提及）——镜像站，非一手
- 各 `_meta.json`（除 ozon-image 外）——仅存在性，未读内容
- 博客转述本仓库的任何第三方文章——本研究全程未使用（任务要求以仓库本身为源）

## 7. 下一步（最有用的跟进）
1. **用户拍板项**：是否引入青虎数据源补 Seerfar 缺口（中国专区榜/单品 90 天追踪/流量词反查）——先申请测试密钥跑 3–5 次免费/低价调用核对口径，再谈集成（涉及 R3 预算口与数据出境）。
2. **零成本采纳项**：把 T1 决策表启发式 + T6 价格阶梯/切入窗口作为热销品挑选界面的参考列文案（不改淘汰逻辑）；T2 的「8% 边缘安全区」「未知→占位+待确认」「禁绝对化」三小条落到 text_overlay/content_agent 的下次迭代清单。
3. **试验项（需预算授权）**：按 T4 模板做 5 张对标 vivid 风格试验图（百炼直连、不入 qhkit），验证"风格提取源+品牌排除"能否绕开 style_ref 文字迁移前科，全程过 VL 闸。
