# Handoff：9 卡 vivid 套图系统替换 + 零积分全流程重跑

> 日期：2026-11-16（会话至 ~15:15 CST）
> 范围：生图提示词系统 8-slot → 9card-v1 替换、独立审查闭环、删生图数据后从缓存重跑全流程
> 前置阅读：`docs/research/ozon-image-9card-style-replacement.md`（Ozon 官方图片规范一手核实 + 代码差距分析 + **用户 9 卡规范全文附录 A**）；机制背景见 `2026-11-16-ozon-credit-fuse-and-actionable-errors.md`

## Current State（易过期，2026-11-16 15:15 快照）

- Seerfar 日积分 **330/330 耗尽**（`date('now')` UTC 自然日重置）；今日所有新参数组合都会熔断，同参数 24h 内缓存命中免费
- DB `products` 仅 **pid 6**（不锈钢锅 ozon 5108009381 → 1688 offer 1084979620976，sim 0.747）：`review_pending`、`need_confirm=True`、6/9 图（卡4/8/9 条件闸跳过留痕）
- 参考 Run：`data/runs/run-20261116-151014-587248`（9card-v1 端到端）；旧测试商品 1-5 与 `data/gen/` 已按用户要求删除；runs 原始数据、seerfar_cache、credit_log 保留
- 服务：**8080 = 当前代码**；**8091 = 周六旧代码进程（勿用于测试）**
- 门禁：pytest 265 全绿；PIL selftest 过；独立 reviewer 闭环（1×P1+6×P2 已修）

## 决定（带来源）

1. `[user-decided]` 每品只生成 9 张、卡1=主图；**卡1 改按 Ozon 官方封面推荐**（产品主体+1-2 特性、顶部25%/左中带/底部15%含左下留白）叠加旧封面钩子模板优化，高对比强冲击——**推翻原规范的纯白无字卡1**
2. `[user-decided]` 整套单侧 **vivid**（calm 侧未实现，用户未要求）
3. `[agent-suggested，下次须重新确认]` 卡4 数字 PIL 贴字；卡8 无≥2真实色号参考图即跳过（禁 AI 猜色）；卡9 需 `kit_confirmed`；旧 8-slot 品按 `_meta.prompt_version` 版本分支兼容；卡4/8/9 无数据跳过留痕+审图页输入模态框重生
4. `[user-decided]` 删除生图数据后从缓存热销数据重跑全流程（本次已执行）

## 本会话确立的事实

- **Seerfar 热销榜慢变**：同参数同日重复=100% 重复（24h 缓存拦截）；不同参数同日重叠实测 **20.3%**（33 响应/3300 条/2629 唯一 SKU，528 对仅 36 对有交集）；`searchDate` 默认滚动 30 天窗口 → 每日刷同参数无意义，追趋势应以周粒度或历史对比
- **Ozon 官方**（一手 seller-edu，详见研究文档）：3:4 竖版是官方规范（Fresh 除外）、推荐 900×1200（现 928×1232 合规）、1 主图+≤49 副图；**纯白无字封面不是官方要求**（官方反而推荐封面 1-2 特性）——我们的卡1 是更严自主选择
- 1688 图搜相似度字段名是 **`similarity`**（不是 similarity_score）

## 坑（操作级，一个月后仍值得读）

- **零积分重跑选品不能走表单**：`start_selection` 实时 fetch 汇率（拒>2h），汇率漂移→filters 变→body hash 变→缓存 miss→熔断。正确路径：冻结旧 Run 的 `selection-input.json` criteria 直调 `SFP.run(leaf_ids, run_id, filters=..., candidate_limit=...)`（见 run-20261116-151014 的发起方式）
- **credit_log 是计费台账，绝不可删**（删了日熔断 accounting 就坏）；删测试数据只动 products/events/reviews 与 data/gen
- `review_server.do_POST` 无 Content-Length 头即崩（既有未修）——curl POST 必须带 `--data ""`
- 双服务进程并存（8080 新/8091 旧），改代码后只重启 8080；旧进程曾导致"选品完成但生图队列从未执行"的假象
- edit 工具对含 `{""` 模式的精确文本两次失配（Python 验证唯一且相等）——fallback：带 `count==1` 断言的脚本替换
- LLM 语义级编造机械闸抓不住：数字有源但单位错（"TURBO 160"→"160 км/ч"）、超口径声明（"Для всех плит" vs 标题仅燃气）→ 靠 need_confirm+人工审图兜底

## 未决 / 下一步

1. **pid 6 人工审图**：need_confirm 因场景重复闸（卡2=卡1 场景、卡6 a=b，LLM 偷懒被抓）；修路=审图页重生加 extra_prompt，或根因修 `[agent-suggested]`：content_agent 机械分配不同场景（免 LLM 重试，一行级）
2. **独立 P1 待办：1688 找货假阳性**——温度计图搜 10 结果全不相关，尿湿报警器 sim 0.706 擦线过 0.70 闸被选源；需语义闸/阈值任务（本次未动）
3. 卡7 双视角产品一致性无机械闸（首版右视图像配件，加强模板后通过）；研究建议首批 20 品全检
4. 卡8 多色数据通道缺口（找货快照单图）；calm 侧未实现
5. 变更文件增量突变测试（harden）未跑

## Suggested skills

- `verify`：任何续作改动后跑门禁（pytest/selftest）
- `harden`：对 content_agent/image_worker/text_overlay/review_server 变更做增量突变
- `diagnosing-bugs`：找货假阳性任务（sim 闸语义失效）
- `tdd`：场景机械分配根因修、找货语义闸（先红灯）
- `ponytail-review` 或 `code-review`：下一轮 diff 的干净上下文审查
- `grilling`：若启动卡8 数据通道/calm 侧等新功能边界澄清
- 会话默认 ponytail full 模式生效

##  artifacts 索引（不重复内容）

- 规范+官方核实+差距分析：`docs/research/ozon-image-9card-style-replacement.md`
- 实现：`prompts/card1..card9_*.txt`、`content_agent.py`（schema+validate 分支）、`image_worker.py`（generate_9card）、`text_overlay.py`（vivid+overlay_spec_rows）、`review_server.py`（CARD_NAMES/_slots/gen_slot7 分支/gen_slot9/kit9）、`imaging_queue.py`
- 测试：`tests/test_9card.py`、`tests/test_image_worker_prompt.py::test_full_run_returns_records_for_queue`
- 审查报告：pi-subagents artifact `2e6ecb5f-ef2a-4764-837c-fcba46f7d2df_reviewer_output.md`（会话 artifacts 目录）
- 真图样例：`data/gen/1084979620976/`（pid 6，6 张）
