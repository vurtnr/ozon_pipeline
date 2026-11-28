# Research: qwen-image-3.0 生图「约束全丢」根因诊断 + seedream 对照评估（pilot 5980454127）

> 研究日期：2026-11-16 · 只读研究：未改任何代码/提示词/测试，未调用任何生图 API，未 commit。
> 产物落点（runtime 指定）：`~/.pi/agent/sessions/.../subagent-artifacts/outputs/2bce99b5-.../research.md`（内容即本文档，供主会话转存 `docs/research/ozon-qwen-constraint-loss-diagnosis.md`）。
> 证据标注：[direct]=本研究直接目验图片/读取源码/引用官方原文；[interpretation]=对证据的解读；[agent-suggested]=本 agent 推断建议；[secondary]=二手转述需核实。
> 目验清单：qwen-v2 全部 9 张 + 货源特写 + 竞品主图(wc1000) + 旧对照 qwen-v1/seedream 主图各 1 张（n=1 抽查，旧对照其余 8 张未逐张目验，采信既有研究文档描述并标注）。

---

## Summary

九张图不是「没走约束」，而是**约束已全部进入 payload（代码已验），但约束彼此矛盾 + 模型保真不足，导致模型被迫违反其中一部分**。根因权重：模型 I2I 保真/指令遵循固有局限 ≈50%（主因），prompt 约束自相矛盾/稀释 ≈40%（重要诱因，可修），参考图错锁 ≈10%（本 pilot 基本排除——竞品图与货源同族白金同款）。「变形」集中在几何重合成类方向（双视角/掌托/直立/剖视），且九张独立生成无一致性锚点，跨 slot 出现 5 种不同机型设计。

---

## 1. 逐 slot 失败分类表（全部 9 张逐一目验 [direct]）

参考图事实 [direct]：
- **货源特写** `source_cropped.jpg`：白机身+香槟金椭圆喷面板，斜置出蒸汽，手柄不可见（特写裁断）。
- **竞品主图**（Ozone 20490318319，wc1000）：**同族白金色手持挂烫机**，斜置出蒸汽，大理石台+毛巾场景；长直柄、柄上金色按钮、柄底金环。与货源特写高度同款（头部形状/配色/蒸汽构图几乎一致，疑同一套渲染素材）。
- 代码分派 [direct] `image_worker.py generate_slots()`：`ref = source_image if i == 1 else (comp or source_image)` → slot1 用货源特写，slot2–9 全部用竞品主图。

| slot | 方向/参考 | 成图跟随判定（目验） | 失败分类（用户报障对应） |
|---|---|---|---|
| 1 | 主图/货源特写 | **跟随货源**：白金椭圆面板+蒸汽，外形高度一致 | ①**文字错误 4 处**：«без вохидания»(应 ожидания)、整行乱码«О ̄вый \| ёгкий Дучвил гей оттпариватель»(应 Самый лёгкий ручной отпариватель)、«шфоды»(应 шерсти)、«повра&щений»(应 повреждений)；②人手被白衬衫袖遮住（握持 junction 被前景衣物遮挡）【交互物理小崩】 |
| 2 | 场景/竞品 | **跟随竞品**但外形部分漂移：头部圆润化、握把弯曲收腰（竞品为方正头+直柄） | 身份漂移(中度)+手部衔接异常（持机手腕与袖口衔接生硬，疑似「多余手腕」）；卡题«Без утюжной доска» 疑似格变错（spec 为 доски，低置信）；主标题/场景文字正确 |
| 3 | 场景/竞品 | **跟随竞品**：白金配色、柄上金按钮均照搬竞品 | ①比例失真：头部过大、柄过短；②**文字错误**：标题«В ОПСЕ»（应 В ОФИСЕ） |
| 4 | 场景/竞品 | **跟随竞品**：头形/配色正确 | **凭空多一段把手**：握把中断开，下段多出带金色端盖的延伸段——竞品柄底金环被重复合成（结构幻觉）；文字正确 |
| 5 | 细节/竞品 | **未跟随任何参考**：整机变成灰蓝机身+深灰橡胶握把+蓝色按钮 | 身份漂移(严重)+细节硬凑：scene_en 虚构的"textured rubber grip"参考图上不存在；灰蓝+蓝疑为 spec 品牌色 #2C3E50/#3498DB 污染产品本体（见 §3.2-C1）；文字正确 |
| 6 | 多角度/竞品 | **跟随竞品配色**，几何重绘崩坏：双视角被重合成「球拍形」，头部占 2/3、柄细短 | 身份漂移(比例)+**文字错误**：«120 мм **ширна**»（应 ширина）+多余引号；按钮变蓝色 |
| 7 | 对比/竞品 | **跟随竞品配色**但结构崩坏：产品只剩「杯状头部」，**握把缺失**，柄部被塑料膜状物替代 | 身份漂移(结构)+文字错误（«Не требует дощц»、«Нет прюдн» 乱码）+**版式违约**：spec scene_en 写"Split visual"，模板禁分屏条款被违反（分屏照画） |
| 8 | 结构/竞品 | **跟随竞品外壳**：白金轮廓正确；内部水箱/蓝色水/金电热丝为虚构 | 细节硬凑（剖视内容必然虚构，与「不得添加参考图没有的部件」外形锁直接冲突）；文字全部正确 |
| 9 | 尺寸/竞品 | **既不像竞品也不像货源**：呈「汤勺状」直立形态，米色按钮 | 身份漂移(比例/结构)：模板要求「正面立姿」与姿态锁「不得立起」矛盾下的折中变形；尺寸数字 220/120/90 与标注线全部正确 |

跨轨对照 [direct]：
- **qwen-v1 slot1**（同模型、主图模板 v1/v2 一字未改、货源参考）：外形保持良好、手正常握柄；文字错 2 处（«шёды»、«полраждений»）、背景色调偏离模板深蓝。→ 主图路径失败与 v2 改动无关；v2 主图文字更烂属**抽样方差**（同 prompt 不同采样）。
- **seedream slot1**（旧提示词）：外形白金正确、手握柄自然、文字基本全对（仅 «Помещается» 中段轻微粘连）。→ seedream I2I 保真与文字直渲在历史对照中显著优于 qwen（与 `ozon-packy-vs-seedream-pilot.md` 结论一致；其余 8 张未逐张目验 [secondary]）。

---

## 2. 「参考图错锁」假设检验（用户关键假设）

**结论：本 pilot 不成立为主因**（权重 ~10%）。

- 支持检验的关键事实 [direct]：竞品主图与 1688 货源特写为**同族同款**白金挂烫机，不存在「竞品与货源外观不一致 → 锁错对象」的情形；slot1/3/4/8 的成图白金配色与头形确实跟随了参考。
- 残余风险（真实但次要）[interpretation]：竞品的**柄部细节**（柄上金按钮、柄底金环）被移植进 slot3/4/6/9，而货源特写看不到柄部 → 无法证明实售货源有/无这些细节；slot4「多一段把手」正是柄底金环被重复合成的形态。错锁的对象细节而非整机。
- ADR-0002 已预判此风险并设「图搜相似度闸+图审商品形变兜底」[direct，ADR 原文]。

## 3. 根因裁决：「为何没走约束」

**约束确实全部发出去了** [direct 源码]：`_call_qwen` payload 含 prompt（中文模板+外形锁 APPEARANCE_LOCK_CN+文字条款）、`negative_prompt=NEG_QWEN`（含「多余按钮/喷口/手柄/支架」）、单张参考图、`prompt_extend=False`。九张报废不是参数漏传，而是以下三层叠加：

### 3.1 模型 I2I 保真/指令遵循固有局限（权重 ~50%，主因）
- 参考图质量合格（竞品全身图清晰、在官方建议 384–2048px 区间内 [direct,官方 API 文档]），仍出现：比例崩（slot3/6/9）、结构增删（slot4 多段柄、slot7 无柄）、整机换脸（slot5）。**排除「参考差→输出差」的单因解释**。
- 失败集中于**几何重合成**方向（双视角/掌托/直立尺寸图/剖视）：目标姿态与参考姿态（斜置出蒸汽）偏差越大，崩坏越重；主图（姿态≈参考）外形保持最好。→ qwen-3.0 的「绝对锁」条款在需要重构几何时无法执行 [interpretation，基于 9 张目验模式]。
- 官方对语义遵循/文字渲染的**增强表述只写在 qwen-image-3.0-pro 上**（"enhanced text rendering, realistic textures, semantic adherence"）[direct,官方模型简介]；管线用的是标准版 `qwen-image-3.0`（image_worker.py L29 [direct]）。
- 西里尔乱码（slot1×4、slot3、slot6、slot7 共 7+ 处）与 v1 一脉相承：官方文档强调的中英文文字渲染能力不含俄语承诺 [direct:官方仅宣传中英文渲染] → 俄语直渲是官方未承诺区。

### 3.2 Prompt 约束自相矛盾/稀释（权重 ~40%，重要且可修的诱因）
以下冲突均为模板/代码原文比对 [direct]：

- **C1 配色锁 vs 外形锁（最致命）**：三个 qwen-v2 模板均含「整体配色严格限制在{{MAIN_COLOR}}+{{ACCENT_COLOR}}两色系」，即 #2C3E50+#3498DB；而产品本体是白金色。两条「严格」条款互斥，模型在 slot5 选择服从配色牺牲外形（整机灰蓝+蓝按钮），slot6/9 按钮变蓝/米色。
- **C2 尺寸模板 vs 姿态锁**：slot_size_qwen_v1.txt 要求「正面立姿居中」，同段注入的 POSE_LOCK_CN 却是「不得旋转/立起/放倒/重摆」→ slot9 直立变形。
- **C3 spec vs 模板**：slot7 scene_en="Split visual" 与模板「禁止拼贴/分屏」冲突 → 分屏照画。
- **C4 方向任务 vs 外形锁**：slot8 要求剖视内部结构，APPEARANCE_LOCK_CN 却「不得添加参考图没有的部件」→ 硬凑虚构内部。
- **C5 scene_en 细节虚构**：slot5 的"textured rubber grip"无参考依据，模型被迫编造。
- **C6 约束堆叠**：外形锁混在场景/光影/文字/版式 ~600–700 汉字的条款堆中后段；官方编辑示例语法是「先声明保留、再描述改动」（保留句在首）[direct,官方示例]，我们的保留句位置偏后。
- **C7 negative_prompt 效力边界**：官方仅表述为「可以对画面进行限制」[direct,API 文档]，无强度承诺；千问平台文档标注 ≤500 字符超出自动截断 [secondary→官方平台文档]。NEG_QWEN 已含「多余手柄」仍未防住 slot4 → 负向词非硬约束，实证成立。

### 3.3 架构因素（权重计入 3.1）
九张独立调用、无跨图一致性机制 → 同一产品在 9 张里出现 5 种机型（slot1 方正头/slot2 圆头/slot6 球拍/slot7 杯状/slot9 勺状）。任何单图约束都无法解决跨图一致性问题。

---

## 4. seedream 对照预期差异（供主会话解读测试，勿直接下结论）

官方能力对照 [direct，方舟文档]：

| 维度 | qwen-image-3.0（百炼） | doubao-seedream-5.0-pro（方舟） |
|---|---|---|
| 参考图张数 | I2I 1–3 张 | 最多 10 张（lite/4.5/4.0 为 14 张） |
| 主体一致性官方表述 | 编辑指南有 "Subject consistency" 示例章节；3.0-**pro** 才宣传 "semantic adherence" | 多图融合官方明示「主体（人物、产品、logo）保持稳定」 |
| 成套一致图（组图） | 无组图模式文档 | 官方支持「角色连贯、风格统一的图像序列」（5.0 lite/4.5/4.0；5.5 增强多轮编辑一致性） |
| prompt 长度建议 | 推荐 ≤4500 Token（无「过长忽略」警示） | **「中文不超过 300 字…字数过多信息容易分散，模型可能因此忽略细节，只关注重点，造成图片缺失部分元素」**（API 文档原文） |
| 负向提示词 | 3.0 系列支持（≤500 字符，平台文档） | 官方 API 无 negative_prompt 字段 |
| 参考图生图方法论 | 「完美保留输入图片中…特征」+改动描述（示例语法） | 「指明参考对象（要保留什么）+描述生成画面」；「简洁精确的提示通常优于重复堆叠华丽复杂的词汇」 |

解读注意 [agent-suggested]：
1. **本地旧对照基线**：seedream 旧 pilot（同 spec 同模板+1688 参考）产品同一性/姿态保持、摄影质感好，但西里尔字母错误概率仍存（«Эрггономичная» 案例）→ 换 seedream **可预期改善**外形/比例/握持类死因，**不可预期消除**文案错误死因（图审文字闸仍是最终闸）。
2. **prompt 长度陷阱**：现有 qwen-v2 中文模板 ~600–700 汉字，超出 seedream 300 字建议 2 倍+。若对照测试直接投喂现有 prompt，失败会被「官方明示的超长稀释」污染归因——测试解读时须区分「模型保真差」与「prompt 超限」两个变量。
3. 变量控制：旧 seedream 对照=旧提示词+1688 参考；若新对照用 v2 模板+竞品参考，与 qwen-v2 才是同变量对照，但与旧 pilot 不可直接比。

---

## 5. 最小修复建议排序 [agent-suggested]（全部为建议，本研究未改任何文件）

| 序 | 建议 | 治什么 | 影响面 | 成本 |
|---|---|---|---|---|
| 1 | **修配色条款**：三模板「整体配色严格限制在两色系」→「产品本体保持参考图原色不变；版面/文字/图标配色限两色系」 | C1 冲突，slot5 换脸+蓝按钮 | 3 个模板各一行 | 零 |
| 2 | **保留句前置+语法对齐官方**：外形锁移到 prompt 首句，改写为官方「完美保留参考图中的产品全部特征，仅更改：场景/光线/文字」句式 | 3.1 遵循力+C6 | 常量区+模板顺序 | 零 |
| 3 | **消除方向-锁矛盾**：size 模板显式声明「本方向豁免姿态锁，正面立姿」；structure/detail 的外形锁加「剖视/微距所示必要结构除外」；content_agent 产出 scene_en 时禁"Split visual"类与模板冲突词 | C2/C3/C4/C5 | 2 模板+1 校验规则 | 低 |
| 4 | **参考图回退/双参考**：qwen-3.0 支持传 1–3 张图——竞品仅作「全身结构」参考时，同时传货源图并声明「以图一货源为准、图二仅补全身轮廓」；或竞品相似度闸不过时回退 1688 | 柄部细节错锁残余风险 | `_call_qwen` image 传数组+prompt 声明 | 低（接口已支持，需改 ref 逻辑） |
| 5 | **升 qwen-image-3.0-pro 单独试点**：官方宣传位正是两类死因（text rendering+semantic adherence）；价格高于标准版需控制台核价后决策 | 3.1 主因 | 1 个模型 ID 常量 | 中（单价待核） |
| 6 | **seedream 对照（主会话执行）**：按 §4.2 精简 prompt（≤300 汉字）分组测试，避免超长稀释污染归因 | 模型选型裁决 | 无代码 | 对照测试本身 |
| 7 | 兜底不变：图审「商品形变/功能虚构/文案错误」死因+`--only slotN` 单图重掷机制已是现有契约，无需新代码 | 残余概率风险 | 无 | 零 |

不推荐：恢复旧文字双轨制（PIL 贴字，已退役 user-decided）；为一致性引入组图工作流（seedream 组图是 lite 能力、与现有 9-slot 独立生成架构冲突，留作观察）。

---

## 6. 来源清单

一手官方（web）：
- 百炼 qwen-image 生成+编辑 API 参考：https://help.aliyun.com/zh/model-studio/qwen-image-generation-and-editing-api-reference ——prompt ≤4500 Token、I2I 1–3 张图（2.1 系 1–10 张）、参考图建议 384–2048px、negative_prompt 仅 3.0 系列「可以对画面进行限制」、prompt_extend 默认 true、prompt_extend_mode（agent 仅 T2I）。
- 百炼 qwen-image-edit 指南（英文镜像）：https://www.alibabacloud.com/help/en/model-studio/qwen-image-edit-guide ——Subject consistency 章节、「保留+改动」示例语法、详细提示词可关 prompt_extend。
- 千问平台 API（negative_prompt ≤500 字符自动截断）：https://platform.qianwenai.com/docs/api-reference/image-generation/qwen-text-to-image-30-async
- 方舟图片生成 API（.md 原文）：https://ark.volcengine.com/region:cn-beijing/docs/image-generation-api.md ——prompt「中文≤300 字…字数过多…忽略细节…缺失元素」原文、参考图 10/14 张、单图 ≤30MB。
- 方舟 Seedream 提示词指南：https://ark.volcengine.com/region:cn-beijing/docs/seedream-4-0-5-0-prompt-guide ——参考图生图「指明参考对象+描述生成画面」、组图生成、简洁优于堆叠。
- 方舟图片生成教程/模型表：https://ark.volcengine.com/region:cn-beijing/docs/image-generation-tutorial ——多图融合「主体保持稳定」、doubao-seedream-5-0-pro-260628 Model ID。

一手本地：
- `data/gen/pilot-5980454127-qwen-v2/`（9 张+spec.json+slots-report.json，全部目验）；`data/gen/pilot-5980454127/source_cropped.jpg`；竞品主图 https://ir.ozone.ru/s3/multimedia-1-v/wc1000/20490318319.jpg（目验）。
- `image_worker.py`（IDENTITY_LOCK/POSE_LOCK_CN/APPEARANCE_LOCK_CN/NEG_QWEN/_call_qwen/build_direction_prompt/generate_slots 参考分派）；`prompts/main_cover_packy_v1.txt`、`slot_scene_qwen_v1.txt`、`slot_other_qwen_v1.txt`、`slot_size_qwen_v1.txt`。
- 旧对照：`data/gen/pilot-5980454127-qwen/slot1.png`、`data/gen/pilot-5980454127-seedream/slot1.png`（目验）；`docs/research/ozon-qwen-size-scene-prompt-redesign.md`、`ozon-packy-vs-seedream-pilot.md`、`docs/adr/0002-qwen-v2-dynamic-set-competitor-reference.md`（核实一致，未失实）。

拒绝/降权的二手源：aiping.cn、docs.modellix.ai、apimodels.app、toolin.ai、modelsite、金山云（第三方转述，均已被方舟 .md 原文/百炼原文替代）；docs.volcengine.com JS 渲染页（无法提取正文）；华为云 MaaS qwen-image 页（旧版模型，与本管线无关）。

## 7. 缺失证据与矛盾

- **缺失**：qwen-image-3.0 标准版 vs pro 的官方逐项能力差异表（仅营销级表述）；negative_prompt 实际效力无定量官方说明；西里尔文字渲染官方未置评（「官方强调中英文」是能力边界推断非直接禁令）；实售货源柄部按钮/金环有无（特写不可见，无法判定 slot3/4 移植细节是否属实）；seedream 新对照结果（本任务禁止跑，主会话执行）。
- **矛盾**：既有研究 `ozon-packy-vs-seedream-pilot.md` 结论「qwen 直渲俄语不可用」与 ADR-0002 成本优先切回 qwen 的 user-decided 决定并存——本研究不翻案，仅在 §3.1 给出其技术代价的量化形态（本 pilot 7+ 处西里尔错误）。seedream「300 字」建议在方舟 API 文档为「不超过」，而部分转述写「建议」——以方舟 .md 原文为准。
- 样本量：全部目验结论基于 n=1 pilot（9 张），抽样方差已实证存在（v1/v2 主图对比），单 slot 结论不可过度外推。
