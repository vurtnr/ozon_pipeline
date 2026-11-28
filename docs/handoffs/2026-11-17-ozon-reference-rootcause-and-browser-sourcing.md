# Handoff：qwen-v2 试点验收失败 → 参考物体根因 → 浏览器选源可行性裁决

> 不重复以下 artifact，按路径读：
> - 决策账（qwen-v2 Q1–Q13 全 [user-decided]）：`docs/adr/0002-qwen-v2-dynamic-set-competitor-reference.md` + `docs/handoffs/2026-11-16-ozon-qwen-v2-prompts-implementation.md`
> - 提示词重设计研究：`docs/research/ozon-qwen-size-scene-prompt-redesign.md`
> - 约束丢失根因诊断（逐 slot 分类 + 权重 + C1–C7 矛盾清单）：`docs/research/ozon-qwen-constraint-loss-diagnosis.md`
> - 浏览器选源可行性（Lightpanda 一手事实表 + 逐环节裁决 + 未登录详情实测）：`docs/research/ozon-1688-browser-sourcing-feasibility.md`
> - 术语：`GLOSSARY.md`（套图/场景图/尺寸图/功能溯源/视觉模型描述/姿态锁/选源）
> - 上游伞文档遗留（8080 重启/积分/未 commit）：`2026-11-16-ozon-manual-test-calm-pivot-umbrella.md`

## 决策账增量（2026-11-16 夜 – 11-17）

- [user-decided] steamer 5980454127 qwen-v2 九张验收**全废**（「约束全丢」）；授权 seedream 对照测试 + 换品 5722887191（涡轮吹风机）复测。
- [user-decided] 「图搜完全不对」裁决：**参考物体正确性 = 第一可修杠杆**，模型保真退居第二。
- [user-decided 沿用] 成本优先 qwen 组；主图模板与主图路径不动；PIL 贴字不回退。
- 零成本修复已落地（**pytest 300 green**）：C1 配色条款限版面（产品本体保参考图原色）、icon_en 入数字溯源闸、数字闸改边界匹配（堵 30 借 300 子串漏洞）、DIMS/CARDS/BULLETS 去 «»、`ensure_intro`（image 模式找货快照无 vl_description 时补一次 VL 描述）。
- [agent-suggested 待拍板] 清单见 Current State。

## 稳定事实与坑

- **图搜病根 = SKU 粒度 + 价格升序 + 纯图搜模式无主体闸**：trace 原始 top10 中「单独皮盒子」SKU ¥10 sim 0.8896 中标，正确产品 offer ¥23.8 sim 0.8859 在顺延位；`search_trace` 价格升序且纯图搜无 VL 闸（旧 user-decided 摘除）。
- 1688 offer 主图可能 = 配件/包装/变体（本品 = 碳纤维收纳包）；竞品主图 = 多物体营销合成图（含赠品包 + 印刷数字 230/5/120 = **一手来源文本**；现行溯源闸 sources 不含竞品图 OCR → 人工核对时误删真实规格）。
- seerfar **无颜色字段、无介绍字段**；variants 仅计数；主图仅一张 imageUrl。slot5/6 蓝色污染来自 LLM 版面两色系（C1 矛盾），**非 seerfar 数据**。
- vl_description 仅 vl+image 模式落盘；image 模式靠 `ensure_intro` 补（已修，含测试）。
- **参考物体实证**：qwen 与 seedream 都忠实锁错对象（seedream 甚至给收纳包加 LED+气流 = 错物体上的功能虚构）；qwen 换竞品参考后主图立刻正确（仅 1 错字）→ 换后端不治参考错锁。
- seedream 概率幻觉仍在（steamer slot2 凭空电源线）；西里尔字母错误两后端都有；图审「文案错误/商品形变/功能虚构」闸是最终兜底。
- Lightpanda 1.0.4 / commit `88fb36db`：CDP 上传（setFileInputFiles）/trusted 事件齐，但**无图形渲染、截图占位、captcha not-planned** → 不作主路；DOM 级详情抓取省资源备选需同页实测验收。
- **未登录 1688 详情页实测可访问**（moli fetch 真渲染）：画廊多图 URL/参数表/SKU 表/物流重量表可解析，无强制登录墙；商家「外观尺寸 13×7.5×4.6cm」与 seerfar「154×125×64mm」**口径冲突**（本体 vs 包装？）待仲裁。
- 模板坑（已修或登记）：EXACT_BLOCK 独立文案清单诱发重复渲染/乱码装饰行；«» 引号直渲；尺寸数字须逐线绑定否则挂错轴；两色系条款须排除产品本体；长模板约束稀释（seedream 官方中文 ≤300 字警示）。

## Current State（2026-11-17，易过期）

- pytest 300 green；**全部改动未 commit**（git dirty 含历史遗留）；8080 需重启加载新模块。
- 产物：`data/gen/pilot-5980454127-{qwen-v2,seedream-v2}/`、`data/gen/pilot-5722887191-{qwen-v2,seedream-v2,qwen-maincomp}/`；详情实测快照 `/tmp/1688_detail.md`（易失）。
- 成本：steamer qwen 19 张次 ¥3.42 + seedream 9 张实扣待核；blower qwen 10 张 ¥1.8 + seedream 9 张实扣待核；VL 描述 2 次（ negligible）。
- **挂起决策清单**：Q-A 生图参考统一竞品主图（含主图位）；Q-B 主体级选源闸；Q-C seedream 主图换竞品参考对照 1 张；C2–C6 模板矛盾批量修（尺寸位姿态豁免/禁 Split visual/结构=外部组装微距/scene_en 禁虚构细节/外形锁前置）；竞品图 OCR 入溯源 sources；hero 归一化；浏览器详情抓取立项 + 载体三选一（moli-cdp/Playwright 推荐已实测 / Lightpanda 备选需实测 / ego-browser 登录态须显式决策）；恢复纯图搜模式主体闸（**覆盖旧 user-decided**）；尺寸口径仲裁规则。

## Next Steps

1. 用户拍板挂起清单；浏览器切片立项前按 grilling 拷问边界（风控/封号/时延/回退/登录态维护）。
2. 零成本先行项（若点头）：C2–C6 批量修 + Q-C 对照张。
3. 实现顺序：参考策略 → 主体闸 → 确定性详情抓取 worker（LLM 仅异常路由）→ 试点 → 验收 → 逐文件 commit → 重启 8080 真实 run（队列新接线仅 CLI 试点验证过）。
4. 验收通过后按上游账删旧资产（card*.txt/text_overlay.py 等，先 commit 再删）。

## Suggested Skills

- `grilling`：浏览器切片立项边界、恢复主体闸覆盖旧决定、参考策略与载体拍板。
- `research`：Lightpanda 同页实测、1688 批量详情风控阈值、竞品图 OCR 采信规则。
- `moli-webfetch` / `moli-cdp-server`：详情抓取载体实测与 worker 原型（已实测未登录可访问）。
- `ego-browser`：仅用户显式授权登录态路线时使用（封号/隐私风险）。
- `verify` / `harden`：确定性门禁 + 变更文件增量突变。
- `code-review`：干净上下文子 Agent 清洗本次 diff。
- `obsidian-vault`：归档本 handoff。

## 敏感信息

无密钥落盘；成本为官方标价×张数，实际扣费待控制台核实；供应商水印公司名属公开页面信息，不录。