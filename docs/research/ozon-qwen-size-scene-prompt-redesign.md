# Research: qwen 生图后端「尺寸图 + 场景图」提示词与流程重设计（ozon-pipeline）

> 研究日期：2026-11-16 · 只读研究：未改任何代码/提示词/测试，未调用生图 API，未 commit。
> 落点：`docs/research/ozon-qwen-size-scene-prompt-redesign.md`（researcher 只读产出，主会话自 runtime artifact 落盘，内容一致）。
> 触发：[user-decided] 因成本从 packy gpt-image-2（~$0.5/张）切回 qwen 组（IMAGE_BACKEND=qwen，QWEN_MODEL=qwen-image-3.0，~$0.033/张）；主图设计与主图提示词不动 [user-decided]。
> 证据标注：[direct]=本研究直接读取的原文/源码/图片；[agent-suggested]=本 agent 推断/设计建议；[user-decided]=用户已拍板。

---

## 1. 失败诊断：两个报障 → 代码缺陷 → pilot 图片证据

### 1.1 代码缺陷（一手源码，行号为近似值，函数名为准）

| # | 缺陷 | 位置 | 说明 |
|---|---|---|---|
| D1 | **slot2–9 共用一条极简模板**：`lock + "Vertical 3:4 photorealistic Russian e-commerce photo. Scene: …" + Internal direction + title/bullets + TEXT_RULES` | `image_worker.py` `build_direction_prompt()`（~L230-237） | 尺寸方向与场景方向没有各自的摄影/制图语法。尺寸图没有"标注线怎么画、画几条、数字从哪来"的契约；场景图没有光影一致性/接触阴影/物理交互的任何措辞 → 模型各自发挥 [direct] |
| D2 | **direction_cn（俄语）以 `Internal direction` 注入 prompt**，与 scene_en（英文）并存且可能语义冲突 | 同上 ~L234-235；`content_agent.py` `SYSTEM_PROMPT`（~L37-77 产出 direction_cn） | pilot slot3：direction_cn/scene_en 都要求 top-down flat lay，成图为正面立姿+侧向喷汽——模型无视视角指令（约 4.5k token 指令能力≠语义遵循，见 §4 官方证据）[direct] |
| D3 | **数字在图中"双轨失控"**：数字溯源闸只闸 spec 文本（`content_agent.py` `validate()` ~L131-215，数字必须出自 sources），图中标注数字无任何闸 | `content_agent.py` validate；`image_worker.py` 无对应机制 | slot3 spec 数字 220/120/90（可溯源），但成图把 120 mm 画了 3 遍、220/90 未出现在标注里、比例尺刻度扭曲 [direct 图片证据] |
| D4 | **无反"贴图感"措辞**：IDENTITY_LOCK（~L46-53）只锁外形/姿态，TEXT_RULES（~L60-66）只管文字/水印；全 prompt 无 contact shadow、光影一致、单一连续照片、遮挡关系等约束 | `image_worker.py` 常量区 | slot4 成图：产品身后一圈白色矩形光晕（贴图接缝）、蒸汽白色 overlay 直接画在衬衫之上、产品悬在衣服中段无手持无接触阴影 [direct 图片证据] |
| D5 | **参考图本身"脏"**：`data/gen/pilot-5980454127/source_cropped.jpg` 是特写（手柄截断）+ 蒸汽特效已画进图 + 复杂家居背景 | `slots-report.json` 记录 source_image | I2I 继承了"喷汽 overlay"风格（slot3 也侧向喷汽）；特写参考导致全身方向（slot3）幻觉出完整形状——生成出**三角头**挂烫机，而参考真品是**椭圆金板**机身（slot4 反而画对了）[direct 图片证据] |
| D6 | **负向提示词空置**：`_call_qwen` payload 仅 model/prompt/size/prompt_extend=False/image，无 negative_prompt | `image_worker.py` `_call_qwen()` ~L159-176（payload ~L164-167） | qwen-image-3.0 系列官方支持 negative_prompt（≤500 字符），是现成的画面限制阀，目前浪费 [direct 源码+官方文档] |
| D7 | **俄语直渲字母级错误**：slot3「ш**ирна**/ш**иреа**」（应 ширина）、slot4「гл**дильной**」（应 гладильной）+ 动词被改写（Сохраняет→Сохраняйте）；pilot 文档另录 slot1/2 共 4+ 处 | pilot 图片 + `docs/research/ozon-packy-vs-seedream-pilot.md` | 错误集中在**长词**；数字（220/120/90）全部渲染正确 [direct 图片证据]——少字化缓解有实证基础（§3.e） |

### 1.2 pilot 图片证据（本研究用 read 工具直接目验；n=1）

- **slot3（尺寸方向「Компактные габариты」，`data/gen/pilot-5980454127-qwen/slot3.png`）**：
  ① 产品同一性漂移——生成三角头+长柄挂烫机，参考图（source_cropped.jpg）实为椭圆金板机身（slot4 画对，证明是**跨 slot 不一致**而非参考如此）；
  ② **贴图层叠感**——产品身后有明显矩形色差接缝（cut-out halo），投影与产品脱节，坐标纸(graph paper)背景上是"贴上去的产品"；
  ③ 标注失控——宽度箭头标「120 mm」与产品视觉宽度不符，右侧独立画一把扭曲的**实体比例尺**（刻度数字变形不可读），三条俄语小字两条错拼（ширна/ширЕа）；
  ④ 视角违约——spec 要求 top-down flat lay，成图为正面立姿。
- **slot4（场景方向「Без гладильной доски」，`slot4.png`）**：
  ① 产品外形基本忠于参考（椭圆金板）——但**蒸汽从板面四周 360° 喷出且直接 overlay 在衬衫上**，无手、无接触阴影、设备"浮"在衣服中段（物理合理性崩坏，用户报障 ② 的直接证据）；
  ② 白色矩形光晕贴图接缝；
  ③ 西里尔错误：глдильной；标题被折成 3 行且「Без / доски」断行奇怪。
- 结论：报障①②均复现且形态可定位——漂移集中在**尺寸图/全身视角**（参考图特写诱发幻觉），贴图感集中在**全部 I2I 输出**（无反合成措辞）。

---

## 2. linkpix-skills 可借鉴技术清单（一手，repo commit `1f0b0a715c11d2a162c02db9aa68db5ce36cf315`，2026-11-06 main HEAD）

> 本次经 GitHub raw 逐文件读取原文；blob URL 均带 commit hash。clone 备选路径：`git clone --depth 1 https://github.com/autoagc/linkpix-skills /tmp/linkpix-skills`（本研究经 fetch 工具托管读取，等价一手）。

| # | 技术 | 一手引用 | 治我们哪个病 | 适配 qwen 的改法 |
|---|---|---|---|---|
| T1 | **逐卡职责表 + 统一视觉规范**：首图识别商品、后续依次解释场景/结构/尺寸/细节/使用；「同一杯体与色号、统一光向和阴影、文字安全区≥8%、每张只表达一个核心信息」；尺度过参照物要「克制」且数字「需有资料依据」 | [skills/linkpix-main-image-set/SKILL.md](https://github.com/autoagc/linkpix-skills/blob/1f0b0a715c11d2a162c02db9aa68db5ce36cf315/skills/linkpix-main-image-set/SKILL.md) | D1/D3：尺寸图该画什么、参照物纪律 | 尺寸模板内固化"单一核心信息=一组尺寸"，标注线取代实体参照物；数字由模板占位符机械填充 [agent-suggested] |
| T2 | **场景写得越具体越稳**：「材质、光源方向、氛围」三要素，官方场景模板 `图片中的产品是：【产品名】，生成【…场景展示图：…清晨侧逆光，真实商业摄影质感】` | [skills/linkpix-background-swap/SKILL.md](https://github.com/autoagc/linkpix-skills/blob/1f0b0a715c11d2a162c02db9aa68db5ce36cf315/skills/linkpix-background-swap/SKILL.md) · [skills/linkpix-scene-image/SKILL.md](https://github.com/autoagc/linkpix-skills/blob/1f0b0a715c11d2a162c02db9aa68db5ce36cf315/skills/linkpix-scene-image/SKILL.md) | D1/D4：场景漂移、光影随意 | scene_en 喂料 schema 增加 light/material 固定槽位，模板给出"唯一主光源+全场景影子同向"句式（§3.b）[agent-suggested] |
| T3 | **I2I 编辑指令语法：先声明保留、再说改动**：「保持商品主体不变，置于清晨森林晨雾场景，电影感光影」 | [skills/linkpix-image-generate/SKILL.md](https://github.com/autoagc/linkpix-skills/blob/1f0b0a715c11d2a162c02db9aa68db5ce36cf315/skills/linkpix-image-generate/SKILL.md) · [skills/linkpix-seedream-5-pro/SKILL.md](https://github.com/autoagc/linkpix-skills/blob/1f0b0a715c11d2a162c02db9aa68db5ce36cf315/skills/linkpix-seedream-5-pro/SKILL.md) | D4/漂移：qwen I2I 同构场景 | qwen 官方 I2I 示例同语法（"完美保留输入图片中…特征"），IDENETITY_LOCK 前置已符合；补"改动清单仅限场景"的显式句 [agent-suggested] |
| T4 | **生成式重绘≠像素修图的自知条款**：「主体细节可能有轻微差异，出图后应核对关键细节（文字、logo、商品结构）」——多技能重复同款警告 | [skills/linkpix-background-swap/SKILL.md](https://github.com/autoagc/linkpix-skills/blob/1f0b0a715c11d2a162c02db9aa68db5ce36cf315/skills/linkpix-background-swap/SKILL.md)（scene-image/clothing-recolor 同文） | 证明漂移是 I2I 生成式重绘固有属性 | prompt 只能压概率；消除靠审图闸+单图重生重掷（已有机制）——把"商品结构"列入审图打回项 [agent-suggested] |
| T5 | **对版式/风格源图的排除约束**：「只借鉴风格与版式，不要出现图1中的商品、品牌名、logo 或水印」+ 双参考图（图1 风格 / 图2 商品） | [skills/linkpix-main-image-clone/SKILL.md](https://github.com/autoagc/linkpix-skills/blob/1f0b0a715c11d2a162c02db9aa68db5ce36cf315/skills/linkpix-main-image-clone/SKILL.md) | 备用：qwen-image-3.0 支持 1–3 张输入图（官方 API），未来可"参考图1=产品图 + 图2=已审好图保持一致" | 现阶段不用（成本/复杂度），登记为升级路径 [agent-suggested] |
| T6 | **prompt 预检/润色前置**（qhkit image polish：生成前把提示词润色并读给用户确认） | [skills/linkpix-seedream-5-pro/SKILL.md](https://github.com/autoagc/linkpix-skills/blob/1f0b0a715c11d2a162c02db9aa68db5ce36cf315/skills/linkpix-seedream-5-pro/SKILL.md) | 提示词质量上游闸 | 我们已有 content_agent 分析链承担该职能，**不新增**（避免重复造轮子）[agent-suggested] |

**与既有研究的冲突（须明确）**：
- 既有 `docs/research/ozon-linkpix-skills-techniques.md` §3-R1/R5 已裁定：不采纳 linkpix「AI 直渲俄语/整图生成烧文案」路径（丢文字层可溯源性 + 西里尔不可靠）。**维持该裁定**——本设计只在 qwen 直渲既成事实 [user-decided] 下**减少**俄语暴露面，不恢复整图第三方生成。
- 既有 `docs/research/ozon-packy-vs-seedream-pilot.md` 结论「qwen 直渲俄语不可用」与 [user-decided] 切回 qwen（成本优先）矛盾——按用户拍板覆盖：重设计目标 = 在成本约束内把尺寸/场景两类卡的可用性做起来，残余风险走审图闸。
- `docs/research/ozon-image-9card-style-replacement.md` 的旧轨 slot7_size_v3（蓝图标注线语法）与 slot5_scene_v3（禁 collage/禁文字措辞）是**可回收的内部一手经验**（`prompts/slot7_size_v3.txt`、`prompts/slot5_scene_v3.txt`、`prompts/slot4_usage_v3.txt`，含已验证失败模式注记），新模板吸收其语法但不复活旧轨（旧轨已退役 [user-decided]）。

---

## 3. 重设计方案

### 3.a 尺寸图专用模板（direction_type=size）[agent-suggested]

设计依据：D1/D2/D3/D5 + pilot slot3 失败形态。数字必须继续走数字溯源闸——数字只进 prompt 一次（模板占位符机械取自 spec 已溯源字段），图中不得出现第二处数字来源。禁实体比例尺（pilot 画崩实证）；禁坐标纸背景（廉价感+贴图底）。俄语元素最小化（§3.e）。

```
{{IDENTITY_LOCK 原常量，逐字复用，不改}}

Single continuous studio photograph on a plain seamless warm-white background —
not a collage, not a grid, not a technical blueprint, no graph-paper texture, no props, no ruler.
The exact product from the reference photo, perfectly upright, front view,
centered, occupying about 60% of the frame height. 100% identical to the
reference: same silhouette, same button/vent placement, same finish.
One soft studio light from the upper left; the product casts one soft contact
shadow that touches its base and matches the light direction — no detached
shadow, no white cut-out halo around the product edges, the product must look
physically resting on the ground.
Draw exactly {{DIM_COUNT}} thin measurement lines in dark gray, uniform stroke,
with short perpendicular end ticks (not arrows): {{DIMS_GEOMETRY}}.
Each line is parallel to and slightly offset from the edge it measures.
Next to each line render letter-perfect, in a small dark-gray sans-serif,
only these exact labels, each exactly once:
{{DIM_LABELS_RU}}
No other numbers, digits, text, letters, icons, logos or watermarks anywhere
in the image; erase any text visible on the product surface in the reference.

{{TEXT_RULES 原常量，逐字复用，不改}}
```

- `{{DIMS_GEOMETRY}}` 例（占位符在 image_worker 侧机械填充，同 `_fill()` 约定）："one horizontal line above the product for width, one vertical line to the right for height"；`{{DIM_LABELS_RU}}` 例：`«Ширина 120 мм» «Высота 220 мм» «Глубина 90 мм»`。
- **数字唯一来源**：label 文案 = content_agent 已过溯源闸的 bullets_ru/规格字段，image_worker 不做任何数字变形；图中额外数字 = 图审「文案错误」毙（现有契约）+ negative_prompt 压制（下）。
- 是否允许**零文字纯标注**（数字+单位、无俄语词）→ 开放问题 Q2。
- 姿态锁不豁免（尺寸图视角变化属于 pose_override 语义外——模板固定 front view，把视角锁死，规避 pilot 的视角违约）。

### 3.b 场景图专用模板（direction_type=scene）[agent-suggested]

设计依据：D4 + pilot slot4 失败形态 + T2/T3。反图层叠加给到具体物理措辞（接触阴影/遮挡/受光/重力），这是目前 prompt 完全缺失的部分。

```
{{IDENTITY_LOCK 原常量，逐字复用，不改}}

One single candid commercial photograph, vertical 3:4 — one frame, one scene,
no collage, no split-screen, no poster or infographic layout, no added panels.
Scene: {{SCENE_EN}}.
The product is a physical object inside this scene, never a pasted sticker:
- it rests where gravity puts it, and a contact shadow under it matches the
  scene's main light direction;
- soft surfaces deform slightly under its weight; hard surfaces reflect it;
- foreground objects partially occlude it where the camera angle implies it;
- its edges pick up a subtle reflected color from the environment.
Light physics: exactly one dominant light source ({{LIGHT_EN}}); every shadow
in the frame shares its direction and softness; the product's exposure, white
balance and color temperature match the background exactly — it must not look
brighter, cleaner or separately lit.
Interaction physics: {{INTERACTION_EN}}. If steam, spray or liquid appears, it
starts only at the product's actual outlet and follows gravity; it never forms
a symmetric halo around the product. If a hand appears, it is one natural
adult hand gripping the handle exactly as a hand grips this product (five
fingers, natural skin); otherwise show the product resting, no floating.
Camera: eye-level, 35mm look, product sharply in focus at about 50% of the
frame, background in natural shallow depth of field, 8% clean margin on all
edges.
Top-left on clean space, render letter-perfect in a bold condensed sans-serif:
large Russian headline «{{TITLE_RU}}» and at most two small Russian captions
«{{BULLET_RU_1}}» «{{BULLET_RU_2}}», each exactly once.

{{TEXT_RULES 原常量，逐字复用，不改}}
```

- `{{SCENE_EN}}` 沿用现有 scene_en；`{{LIGHT_EN}}`/`{{INTERACTION_EN}}` 为新增可选喂料（content_agent schema 加两槽位；缺省时模板退化为通用句 "soft natural directional light" / "the product performs its real function in place"）。
- bullets 3→2 [agent-suggested]：与现行 ≤3 契约冲突，需拍板（Q3）——pilot 错误集中在小字长词，字数=错误面。
- 旧轨 `prompts/slot4_usage_v3.txt` 的失败模式注记（手部畸形→改无手悬浮方案）已吸收进 "otherwise show the product resting"。

### 3.c 其余方向最小加固 [agent-suggested]

- **细节/微距方向**：不加新模板。在现有通用模板追加一句（成本≈0）："Single continuous macro photograph; the part shown belongs to the same product as the reference; soft contact shadow, no white cut-out halo."
- **多角度/pose_override 方向**：风险最高。措辞从"摆姿势"改为编辑视角语义（qwen 官方 edit 指南演示了正/背/左/右视角转换同类任务）："Same product as the reference photo, only the viewpoint changes to {{VIEW}}; every visible detail stays identical." 引用：[千问-图像编辑指南·视角转换](https://help.aliyun.com/zh/model-studio/qwen-image-edit-guide)。不豁免 IDENTITY_LOCK 的外形条款（现逻辑仅换 POSE_FREE，维持）。
- **对比类方向**（如 slot7 与熨斗同框）：补一句 "the second object is a generic unbranded household iron"（防竞品 logo/外观乱入，TEXT_RULES 已禁 logo，此句降触发率）。

### 3.d 流程改动最小方案（按改动成本升序；主图不动 [user-decided]）

| 序 | 改动 | 影响面 | 成本/收益 |
|---|---|---|---|
| 1 | `_call_qwen` payload 增加 `negative_prompt` 常量（如 "graph paper background, ruler, warped scale digits, extra digits, collage, split screen, white cut-out halo, pasted sticker look, gibberish letters, watermark, logo"） | image_worker.py 一处 + tests 1 例 | 最低。qwen-image-3.0 系列官方支持（≤500 字符）；2.1 系列不支持——若换 2.1 需回退此参 |
| 2 | `prompts/` 新增 `slot_size_qwen_v1.txt`、`slot_scene_qwen_v1.txt`；`build_direction_prompt` 按 `s.get("direction_type")` 分派（缺省走现有通用模板） | image_worker.py（分派 ~5 行）、prompts/+2 文件、content_agent.py SYSTEM_PROMPT 产出 direction_type + validate 松校验、tests +2 例；review_server/imaging_queue **不动**（spec 字段透传，单图重生走同一分派） | 低。核心收益项；旧 spec 无该字段自动兼容通用模板 |
| 3 | scene 方向 schema 增 `light_en`/`interaction_en` 可选槽位（模板占位符缺省退化） | content_agent.py + tests；validate 不加硬闸（可选字段） | 低-中。与 #2 同批做 |
| 4 | 图审打回项显式补「商品结构/外形不符参考」「标注数字与规格不符」（规则已在图审契约内，UI 提示语补充） | review_server.py 文案 | 低。T4 的闸侧落地 |
| 5 | **参考图归一化**：每品先用 1 次调用把 1688 原图转成"纯白底全身正面 hero 图"，之后 9 张全部以 hero 为参考 | image_worker.py（+1 调用与缓存）+ config | 中。直击 D5：特写参考诱发全身幻觉 + 脏背景风格继承。成本 +¥0.2/品（≈$0.03，占整套 ~1.7%），但 hero 图自身若有形变会全链传播——需 pilot 验证（Q5 附带） |
| 6 | 组内换 `qwen-image-3.0-pro`（仅尺寸/场景两类卡或全套） | image_worker.py QWEN_MODEL 常量 + PRICE_PER_IMAGE + review_server 成本文案 | 中。官方定位文字渲染/语义遵循更强；北京区 2K 输出 ¥0.50/张（现 1536×2048 属 2K 档 ≈ $0.07，仍 ≈ packy 的 1/7），但 RPM 5（标准版 20），9 张串行时延显著上升；无 pilot 样本（n=0）→ 开放问题 Q1 |

### 3.e 俄语字母错误风险缓解（不回退 PIL [user-decided]）[agent-suggested]

1. **少字化**（有实证：pilot 数字全部正确、错误集中在长词）：尺寸卡俄语 = 1 大标题 + N 个轴标签（длина/ширина/высота 单词 + 数字），≤6 个文本元素；场景卡 = 1 标题（≤4 词，契约不变）+ ≤2 小字。数字保留 ASCII 阿拉伯数字与 мм 单位。
2. **each string exactly once**：模板已写明每个引号串只渲染一次（pilot slot3 出现重复数字行）。
3. **长词规避**：content_agent 方向产出时优先同义短词（如 повреждений→без дефектов 类替换由既有禁词/文风规则自然引导；不设机械闸，避免误伤）。
4. **审图闸兜底不变**：图审「文案错误」为最终闸 + 单图重生死循环出口（既有机制）；模板改动只降低触发概率。
5. 语言支持事实：官方上线宣传称 12 国语言含俄语（[千问官方知乎发布文](https://zhuanlan.zhihu.com/p/2068284890467014567)），但 help.aliyun.com 模型页只写「12 国语言」不列语言清单（[qwen-image-3.0](https://help.aliyun.com/zh/model-studio/qwen-image-3-0)）；第三方评测明言「俄语在官方支持列表中未被直接点名」（[ai-ping.ru, 2026-10-06, 二手](https://ai-ping.ru/article/qwen-image-3-v-rossii)）。**按"概率性不可靠"对待**。

---

## 4. 官方文档核实（阿里云百炼，一手）

- **现存型号**：`qwen-image-3.0-pro` / `qwen-image-3.0` / `qwen-image-2.1-pro` / `qwen-image-2.1-turbo`（3.0 与 2.1 均为"生成+编辑"一体模型，传 `image` 即 I2I；2.1 系 I2I 支持 1–10 张参考图，3.0 系 1–3 张）。来源：[千问图像生成与编辑 API 参考](https://help.aliyun.com/zh/model-studio/qwen-image-generation-and-editing-api-reference)。注：独立"qwen-image-edit / qwen-image-plus"已并入该统一 API 视图；本组无独立编辑特化模型需换轨——**当前 qwen-image-3.0 本身就是编辑特化同族**，治漂移靠 prompt+闸，不是换"edit 型号"（3.0-pro 是组内唯一升级档）。
- **negative_prompt**：仅 qwen-image-3.0 系列支持，≤500 字符，超出截断；2.1 系列不支持（需在正向提示词中描述）。同上来源 + [图像编辑指南](https://help.aliyun.com/zh/model-studio/qwen-image-edit-guide)。
- **prompt_extend**：默认 true（官方建议简洁 prompt 开启；**详细 prompt 或延迟敏感建议关闭**——现行 `prompt_extend=False` 与官方指引一致，维持）；`prompt_extend_mode=agent` 仅 T2I。`enable_thinking` 默认 true 但仅在 prompt_extend=true 时生效（现配置不受影响）。来源：[API 参考](https://help.aliyun.com/zh/model-studio/qwen-image-generation-and-editing-api-reference)。
- **size 契约**：OpenAI 兼容模式 `宽x高`（字母 x），I2I 像素面积 512×512–2048×2048、宽高比 1:8–8:1 → 现 SIZE="1536x2048" 合规。图像输入建议 384–2048px、≤10MB、长短边比 ≤10:1。
- **单价（华北2 北京，原价）**：qwen-image-3.0 输入 ¥0.02/张、输出 1K/2K 均 ¥0.18/张（≈$0.025，现记账 0.033 偏保守、方向正确）；qwen-image-3.0-pro 输出 1K ¥0.25、**2K ¥0.50**（≈$0.07）——我们的 1536×2048（3.1M px）按输出像素面积 >2.25M 归 2K 档。限流：3.0 标准版 RPM 20，pro RPM 5。来源：[qwen-image-3.0](https://help.aliyun.com/zh/model-studio/qwen-image-3-0) · [qwen-image-3.0-pro](https://help.aliyun.com/zh/model-studio/qwen-image-3-0-pro)。
- **提示词方法论**（景别/视角/镜头/风格/光线五要素词典，万相文生图页但措辞通用于同族）：[文生图提示词指南](https://help.aliyun.com/zh/model-studio/text-to-image-prompt)——§3.b 的 light/camera 句式取词于此。
- **linkpix 顺藤摸瓜**：其技能引用的外部一手规范仅阿里/平台文档级链接与 qhkit 私有 API 契约，无独立可追溯的 Ozon 规范原文；Ozon 硬规范仍以既有 `docs/research/ozon-image-9card-style-replacement.md` §1（seller-edu 一手）为准，不重复引。

---

## 5. 开放问题（需用户拍板）

| # | 问题 | 选项与代价 |
|---|---|---|
| Q1 | 是否组内换 `qwen-image-3.0-pro`（全套或仅尺寸/场景卡）？ | 官方称文字/语义更强；2K ¥0.50/张（~2.8×现价，仍 ≈packy 1/7）；RPM 5 时延↑；无 pilot 数据，需 1 次付费试点 |
| Q2 | 尺寸图是否允许**无文字纯标注**（数字+мм 单位，无俄语单词，零字母错误面）？ | 信息密度↓、西里尔风险→0；与现有 TEXT_RULES 兼容（不渲染≠违规） |
| Q3 | 场景卡小字 3→2 条（降错误面 vs 信息密度）？ | 改 content_agent 契约与 validate 上限 |
| Q4 | 尺寸图是否禁实体比例尺道具、只保留标注线（pilot 画崩证据）？ | 本方案默认禁；若坚持保留比例尺需接受刻度失真风险 |
| Q5 | 是否采纳参考图归一化（每品 +1 次调用产白底 hero 作为统一参考）？ | +≈$0.03/品；hero 形变会全链传播，需 1 次试点验证 |

---

## 6. 矛盾记录

1. pilot 文档「qwen 直渲俄语不可用」 vs [user-decided] 切回 qwen——按拍板覆盖，重设计在 qwen 约束内进行。
2. 官方宣传「12 国语言含俄语」 vs help.aliyun 未列清单 + 第三方称未被点名 + pilot 4+ 处错误——并存记录，按概率性不可靠处理（§3.e.5）。
3. pilot 文档只记「slot2 产品外形轻微漂移」；本研究目验发现 slot3（尺寸卡）漂移严重得多（三角头 vs 椭圆金板）且 slot4 忠于参考——漂移强度与**方向类型/视角需求**强相关，非均匀背景噪声 [direct 图片证据]。

## 7. 缺失证据

- qwen-image-3.0-pro 的西里尔/同一性实测：n=0（本研究禁止跑 API [边界]）。
- negative_prompt 对"贴图感"的实际抑制效果：无公开一手测试，效果未知。
- 「12 国语言」官方完整清单：阿里文档未枚举。
- 新模板的失败率变化：设计级方案，未经生图验证。

## 8. 来源

**保留（一手）**
- 仓库源码：`image_worker.py`（IDENTITY_LOCK/POSE_FREE/TEXT_RULES ~L46-66、`_call_qwen` ~L159-176、`build_main_prompt` ~L196-227、`build_direction_prompt` ~L230-237）；`content_agent.py`（SYSTEM_PROMPT ~L37-77、validate ~L131-215）；`prompts/main_cover_packy_v1.txt`、`prompts/slot4_usage_v3.txt`、`prompts/slot5_scene_v3.txt`、`prompts/slot7_size_v3.txt`、`prompts/slot8_scenarios_v3.txt`（旧轨历史思路）
- pilot 产物：`data/gen/pilot-5980454127-qwen/`（spec.json、slots-report.json、slot3.png、slot4.png 目验）、`data/gen/pilot-5980454127/source_cropped.jpg`
- linkpix-skills @ `1f0b0a715c11d2a162c02db9aa68db5ce36cf315`：main-image-set / background-swap / scene-image / image-generate / main-image-clone / seedream-5-pro / ozon-image 各 SKILL.md（URL 见 §2 表）
- 阿里云：API 参考、qwen-image-3-0、qwen-image-3-0-pro、qwen-image-edit-guide、text-to-image-prompt（URL 见 §4）
- 内部研究：ozon-packy-vs-seedream-pilot.md、ozon-linkpix-skills-techniques.md、ozon-image-9card-style-replacement.md、docs/handoffs/2026-11-16-ozon-packy-image-pivot-grilling.md（决策账 8/12 号契约沿用）

**降权/拒绝**
- zhihu/ai-ping/wcode 等语言支持与价格转述——仅作语言清单旁证，价格一律以 help.aliyun.com 为准
- linkpix 各技能的环境自举/Windows 防乱码/qhkit 报价章节——与本任务无关
- flaqai/awesome-qwen-image-3 等第三方 prompt 仓库——未验证，未采
