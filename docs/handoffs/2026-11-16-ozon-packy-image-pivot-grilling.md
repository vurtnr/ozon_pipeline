# Handoff：packy gpt-image-2 生图转向（grilling 决策账）

> 关联：`docs/adr/0001-packy-gpt-image-2-direct-text.md`、`docs/research/ozon-official-image-rules.md`、GLOSSARY（文字直渲/卖点分析/套图/姿态锁/打回）。
> 伞文档遗留（8080 重启、积分 280/500、未 commit）仍有效，见 `2026-11-16-ozon-manual-test-calm-pivot-umbrella.md`。

## 决策账（全部 [user-decided]，2026-11-16 三轮 grilling）

1. 保留 slot 容器与审图/单图重生/打回机制；废固定模板，主题由卖点分析驱动。
2. content_agent 一次 qwen-plus 调用产结构化 JSON：定位→核心卖点→消费场景→8 个表达方向 + main_color/accent_color（hex）。中文分析、俄语文案元素。保留 ozon_title/description_ru。
3. 输入 = 1688 标题 + seerfar 规格 + 类目路径；数字继承数字溯源闸。
4. gpt-image-2，1536x2048（精确 3:4）+ quality=high + png；全部走 /v1/images/edits + 1688 主图参考。
5. 俄语模型直渲，退役 PIL 贴字（text_overlay）；图审「文案错误」兜底。
6. 默认 9 张：slot1 信息图主图（用户给定模板）+ slot2–9 八方向。白底图整体退役，VL 中文检测分支删。
7. 主图模板喂料：品类词 = seerfar categoryInfo.category.title 官方俄文名大写；用途短句/卖点卡片(2–4)/场景背景/两色 = 分析产出；徽章数字条件生成（仅可溯源，质保无来源不画）；底部 icon 条可选。
8. 姿态锁：主图豁免姿态项（斜置/使用中），外形颜色结构材质不变；slot2–9 保留姿态锁（方向显式要求其他视角除外）。
9. 队列语义不变；超时 600s；transient 重试 1 次；打回 = 复用 spec 整套重跑（无 seed）。
10. 旧轨代码全删（含 legacy 8-slot 兼容，库已清）；card*.txt 与 text_overlay.py 留到验收+commit 后删。
11. 审图台最小适配：新版本号 packy-v1、成本 ~$0.5/张、时延 1–3 分钟；退役尺寸/套装模态框；单图重生保留（方向+追加提示词存 spec）。
12. 俄语文案禁词契约（Ozon 官方）：绝对化(хит/лучший/№1/топ)/价格/折扣/联系方式/销量。
13. 验收：RED→GREEN 新契约测试 → pytest 全绿 → pilot 雨伞 sku 5980454127（付费前再确认）。

## 稳定事实

- PACKY_BASE_URL=https://cf.api.fan（.env 已配）；config.py 尚未加载 PACKY 键。
- gpt-image-2：n 仅 1；无 negative_prompt/prompt_extend；禁传 input_fidelity；返回 url 或 b64_json 双形态；高清单张 1–3 分钟（代理 60s 掐断风险）。
- 成本 ~$0.5/张（第三方公开标价 image 分组）≈ $4.5/品；实际扣费与令牌分组（须 image）待控制台核实。
- Ozon Global 官方主图无白底硬性条款，允许信息图；3:4 全类目；服装 ≥900×1200。
- seerfar categoryInfo 含俄文品类名 title/titlePath；content_agent 已有 lookup_category + STYLE_GUIDE 可扩展。

## Next Steps

1. 用户确认最终共识 → 按序实现：config → content_agent 分析链（先测试）→ image_worker edits 客户端 → imaging_queue 接线 → review_server 最小适配 → pytest → pilot 确认 → 真实生图。
2. pilot 后：验收通过且用户 commit → 删 card*.txt/text_overlay.py/旧测试残留。
3. 核实 packy 控制台实际扣费与令牌分组。

## 敏感信息

无密钥写入；成本为第三方标价非实际账单。