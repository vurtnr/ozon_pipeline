# Handoff：qwen-v2 生图提示词重设计落地 + 单品试点

> 关联：ADR `docs/adr/0002-qwen-v2-dynamic-set-competitor-reference.md`、研究 `docs/research/ozon-qwen-size-scene-prompt-redesign.md`、GLOSSARY（套图/卖点分析/姿态锁/场景图/尺寸图/功能溯源/视觉模型描述）。
> 上游决策账：`2026-11-16-ozon-packy-image-pivot-grilling.md`、`2026-11-16-ozon-packy-v1-implementation-and-model-bakeoff.md`（伞文档遗留仍有效）。

## 决策账（grilling Q1–Q13 全 [user-decided]，2026-11-16）

1. 成本切回 qwen-image-3.0；主图模板与主图路径（含英文常量）一字不动。
2. 套图总数固定 9：主图 1 + 尺寸图 1（条件位）+ 其余动态分配场景/细节/多角度/对比/结构；场景≥3；规格退役。
3. 场景图 = 俄语叙事大标题 + ≤2 图标卡；不重复品类词/无徽章；反图层叠加物理条款。
4. 尺寸图 = 两色系 + 绑定标注线，图上仅数字 + мм；禁实体比例尺；数字 seerfar→1688 营销图 OCR 降级→跳过。
5. 外形绝对锁 + 功能不虚构三件套（内容硬规则/生图常量/图审「功能虚构」死因，pipeline.KILL_REASONS 已加）。
6. 非主图位参考图 = seerfar 竞品主图（wc300→wc1000 变体），缺回退 1688；主图保留 1688。
7. 场景推理输入 = 视觉模型描述（vl_description，找货落盘）+ 竞品标题 + seerfar 规格 + 1688 标题；**vl_description 数字不得入文案/溯源出处**（ADR）。
8. 新模板中文书写；旧 spec（无 direction_type）单图重生走旧英文通用模板兼容。
9. _call_qwen 启用 negative_prompt（3.0 系列 ≤500 字符）。
10. 试点 sku 5980454127，用户授权付费测试。

## Current State（2026-11-16 深夜，易过期）

- 实现完成，**pytest 297 green**（含新契约 tests/test_qwen_v2.py 25 例）。
- 改动面：content_agent（动态方向/parse_dims/尺寸机械位/validate 场景≥3/CLI 新参）、image_worker（中文常量/三模板分派/negative_prompt/竞品参考/_large_ozon）、imaging_queue（传 intro/竞品标题/竞品图/源图）、pipeline（死因+功能虚构）、prompts/+3 中文模板、GLOSSARY、ADR 0002。
- 试点产物 `data/gen/pilot-5980454127-qwen-v2/`（19 张次生成：9+8+2，**总成本 ¥3.42**，官方 ¥0.18/张；记账 $0.63 旧价）。
- 试点 spec 经人工核对修正（need_confirm 路径）：删 LLM 借自 vl_description 的 30/60/3 数字、语义误用 120 мл、词数超限。
- **全部改动未 commit**（git dirty 含历史遗留）；8080 需重启加载新模块。

## 试点验收目验（n=1，对照旧 qwen 九张）

- 尺寸图：✅ 轴绑定正确（220 高/120 宽/90 深）、零文字错误、接触阴影、无比例尺/坐标纸、外形忠实。
- 场景图：✅ 物理合理（正确握柄/蒸汽只从真实出口/前景遮挡/光影一致）、外形忠实、无贴图光晕；⚠️ 卡片小字概率性西里尔错误（утрюжной/доска 级）仍在，«» 曾直渲（模板已去引号，待下次重生验证）。
- 对比图：⚠️ qwen 坚持分屏双联 + 小字错（доцμ/прюді 级）；标题正确、外形忠实、熨斗无品牌。**待用户拍板**：(a) 接受+审图重生兜底；(b) compare 改走场景模板（同场景并置叙事）；(c) 退役对比方向。
- 主图：未动，沿用旧路径。

## 稳定事实与坑

- qwen-plus 不自觉遵守「intro 数字不入文案」——机械闸兜底有效（need_confirm），人工核对是必经路径。
- EXACT_BLOCK 独立文案清单会诱发重复渲染/乱码装饰行——精确文案只内嵌布局指令句（v2 模板已改）。
- 尺寸数字与线不绑定会挂错轴——DIMS_BLOCK 逐线绑定（v2 已改）。
- 模板内 «» 引号会被直渲——CARDS/BULLETS_BLOCK 已去引号（v3，未付费验证）。
- 竞品图 wc300 缩略→wc1000 变体实测可下载（19 张次无失败）。
- 旧 spec 兼容：无 direction_type 走旧英文模板，单图重生不破坏。

## Next Steps

1. 用户验收试点九张 → 拍板对比方向三选一 → 逐文件 commit（用户发起）。
2. 重启 8080 → 真实 run 端到端（队列新接线未跑过真实 run，仅 CLI 试点）。
3. 验收后按上游账删旧资产（card*.txt/text_overlay.py 等，先 commit 再删）。
4. 可选：compare 走场景模板的零成本试验（单图重生 ¥0.18）。

## 敏感信息

无密钥落盘；成本为官方标价×张数，实际扣费待控制台核实。