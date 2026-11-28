# 切换 packy gpt-image-2 并退役文字双轨制

Status: accepted（2026-11-16，user-decided）

旧轨 qwen-image-3.0 I2I + 固定 9 卡模板 + PIL 贴俄语字，根因是 qwen 渲染西里尔有字母级错误。
决定：生图切 packy gpt-image-2（`/v1/images/edits`，1688 货源主图做参考，1536x2048 / quality=high / png），
俄语文案由模型直接渲染、图审做文字错误最终闸；出图主题改由卖点分析（定位→核心卖点→消费场景→表达方向）
动态驱动，slot 仅保留为容器（审图/单图重生/打回机制不动）。理由：gpt-image-2 文字渲染能力消除双轨制根因，
分析驱动比固定模板更贴合单品卖点。

## Consequences

- 成本约 $0.5/张（第三方公开标价，image 分组；实际扣费以控制台为准），约旧轨 15 倍；默认 9 张（1 信息图主图 + 8 方向套图）≈ $4.5/品 [user-decided 覆盖早期上限 6 方案]。
- 主图为信息图风格（用户给定模板），非白底；俄文品类词取 seerfar categoryInfo.category.title 官方名。
- gpt-image-2 无 `negative_prompt`/`prompt_extend`，禁传 `input_fidelity`，`n` 仅 1；约束全部写进 prompt。
- 高清单张 1–3 分钟，超时 600s；返回 url 与 b64_json 双形态都要兼容。
- 俄语文案受 Ozon 官方禁词约束（绝对化/价格/折扣/联系方式/销量），见 docs/research/ozon-official-image-rules.md。
- 旧模板文件与 text_overlay.py 保留到验收通过且用户 commit 后再删（card*.txt 未 commit，删不可恢复）。
- 姿态锁主图豁免：slot1 模板显式斜置/使用中（外形/颜色/结构/材质仍不变）；slot2–9 保留姿态锁。[user-decided]
- 打回 = 复用 spec 整套重跑（gpt-image-2 无 seed），不重新分析。[user-decided]