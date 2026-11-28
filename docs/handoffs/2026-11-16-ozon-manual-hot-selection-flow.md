# 2026-11-16 人工挑选热销品流程改造（选品→找货→审图）

## Current State（2026-11-16）

新流程已实现并验收：表单（+毛利率/退货率）→ Seerfar 热销榜单 → **人工挑选暂停点** → 纯图搜+全量轨迹 → sim≥0.80 比价选源 → 自动到审图停。pytest 215 全绿；手动定点突变 8/8 杀伤；干净上下文审查 1×P1+3×P2 已全部修复。**真实端到端 Run 未跑**（需 Seerfar 积分 + 1688 图搜成本批准）。

## 决定（本轮 grilling Q1–Q14，全部 [user-decided]）

1. 表单新增毛利率下限/退货率上限：可选、留空不限、0–100，API 原生下推（`grossMargin.min` / `returnCancellationRate.max`）。**毛利率是 Seerfar 官方估算**（样本有负值、口径未确认），仅竞品参考。
2. **类目不开放给用户**（推翻本轮早先 Q1 推荐）：仍走系统白名单（`enabled_leaf_ids`→categoryIds）+ 禁售黑名单（selection_policy）。
3. `candidate_count` 语义 = 榜单返回条数（1–50，默认 20）；拉取仍 PAGE_SIZE=100 后截断。
4. 榜单生成后 run 停 `awaiting_selection`；列表 8 列（主图/标题/价格/月销量/毛利率/退货率/参考评分）；评分仅参考不淘汰，政策硬过滤保留。
5. 勾选→确认找货→confirm 弹窗（确定=开始/取消=返回追加）→只入库勾选子集→自动执行到审图。**一次性执行**；补选=新任务（同参数 24h 缓存命中不扣费）。
6. 图搜：纯图搜，**VL 识别/同一性闸/文字搜降级全废**（run 路径）；全量原始响应落 `data/runs/<run>/image-search-trace/<ozonId>.json`；选择结果+理由在 source-selection.json（`selection_rule`）。
7. 选源：sim≥**0.80** 且起订量=1 中取最低价 offer（top1 起订不达标**顺延**），存 1688 主页 URL；详情照旧→最低价 SKU，失败降级列表级锚点。
8. 失败→dead：全 sim<0.80 死因"图搜相似度不足"；sim 达标但全起订>1 死因"无单件可拿货源"（派生边界，用户已确认）。不进审图队列；query_failed/need_confirm 保持 scored。
9. **变体接口删除**（product_variations/ozon_specs.py/审图弹窗规格参考展示）；规格纯人工填写。

## 覆盖的旧决定

- 旧"确认计划后自动执行到生图前、中途不停"（workflow-plan 决定 11）→ 改为两个人工停点：热销品挑选、审图。
- 旧选源"同一性检查 passed 后比价"（GLOSSARY 旧定义）→ sim 阈值+起订量机械规则。GLOSSARY 已同步更新（选品条件/候选/选源/闸门/图搜轨迹）。
- 2026-11-16 早先"Seerfar characteristics 只读参考展示"→ 随变体接口一并删除。

## 坑（稳定沉淀）

- **Python 三引号内嵌 JS**：`\"` 会被 Python 吃掉反斜杠、`\n` 变真换行 → JS 语法错误。HTML 属性用单引号、换行用 `\\n`；改完必须 `node --check` 提取脚本验证。
- **手动突变测试的 pyc 陷阱**：等长突变（min→max）恢复后 mtime+size 不变，Python 复用突变字节码 → 假失败。突变前后清 `__pycache__`。stale pyc 只产生假存活不产生假杀伤。
- `Path.write_text` 返回字符数（int）不是 None，`write_text(...) or {...}` mock 写法错误。
- 缓存判断：endpoint+body SHA256 全等且 24h 内（`CACHE_TTL="-1 day"`）；无强制刷新按钮（YAGNI，用户未要）。

## Next Steps

1. [待用户批准] 真实端到端：新 Run（10 积分/次榜单）→ 人工挑选 → 图搜（1688 计费）→ 审图验收弹窗纯人工规格 → dry-run → 上架测试品。
2. [待用户决定] 正式突变门禁：mutmut 未安装（ENV_MISSING），本轮以 8 个手动定点突变替代；装 mutmut 需批准。
3. [agent-suggested，未确认] 旧词级 CLI 仍保留 search_vl/identity_gate/search_text（vendor 混合模式）；run 流程已不用，可择机删除。
4. [agent-suggested，未确认] workflow-plan.md 决定 11 文本未改（以本 handoff 覆盖记录为准）。

## 追加：手动验证反馈修复（2026-11-16 同日）

- [user-decided] 交互重构：点开始选品 → 跳转独立榜单页 `/selection/<run_id>`；筛选为**前端过滤**（关键词/类目/价格/销量/毛利率/退货率，零积分）；换条件重拉 = 回表单开新任务。`/select` 仅表单；running 任务访问 /select 303 跳榜单页；awaiting 不跳（可开新任务），选品记录页给"继续挑选"链接。价格列保持 ₽ 原样。
- [user-decided] 榜单补类目列；主图点击放大（lightbox，Esc/点击关闭）；勾选状态跨筛选保持（Set 存 ozonId）。
- 坑：CSS `display:grid` 会覆盖 `hidden` 属性的 UA `display:none` → 表单"隐藏"失效、loading 按钮死锁。全局 `[hidden]{display:none !important}` 修复。凡用 hidden 属性控制显隐的组件必须检查 author display 样式。
- 验证：ego-browser 真实浏览器回路（spaceId 31）断言表单状态/类目列/筛选 20→8/lightbox/勾选保持；pytest 220 全绿。

## 追加：生图自动队列 + 单图重生（2026-11-16 第三轮）

- [user-decided] **阈值 0.80→0.70**（推翻 Q9）：sim≥0.70 且单件起订取最低价；证据串 sim>=0.70,moq=1,min_price。
- [user-decided] **找货后自动串行生图队列**（推翻 Q2 手动主路径）：sourced→checked→profitable→imaging（留痕闸未实现）→content_agent→generate_slots→review_pending；确认找货弹窗含生图成本（≈$0.26/品 + 文案 LLM）。整品失败停 imaging+imaging_error；部分 slot 失败照常进审图；need_confirm 进 metrics.content_need_confirm。
- [user-decided] **单图重生 + 自定义追加提示词**：仅 review_pending；提示词≤500 字写 spec slot extra_prompt（可复现）；局部重生合并 slots-report；不改状态不落 eval。image_worker.generate_slots 读 slot extra_prompt 追加；slot2 有 extra_prompt 时走 AI 路径。
- [user-decided] 结果页只渲染勾选品（sourcing.json 成员过滤）；阶段徽章 + 3s 轮询 /api/products/<pid>/stage；sourced（旧 Run 遗留）或 imaging+error 出生图/重试按钮（成本弹窗）；review_pending 出审图链接。
- 新模块 imaging_queue.py（imagine_product/run_queue）；端点 POST /api/products/<pid>/imagine、POST /api/slot-regen、GET stage。
- 坑：generate_slots 原先不建输出目录（调用方隐式契约）→ 已补 mkdir；失败 advance 必须先于业务校验，保证失败统一落 imaging。
- 验证：pytest 238 全绿；定点突变 7/7 杀伤（含 0.70 边界）；浏览器冒烟结果页 2 卡片/徽章/审图页重生函数。真实生图端到端未跑（待用户批准成本）。

## 追加：第二轮审查修复（同日）

- P1 状态机 CAS：_advance 改 `WHERE id AND state=frm`，rowcount=0 拒绝；终态推进前重读 state；在途锁 _IN_FLIGHT 防同品双提交。防已上架品被慢线程拽回重审。
- P2 regen_slot：终写重读 metrics 只合并 images（防陈旧快照抹掉并发写入）；spec/assets 路径 resolve 后必须在 ROOT 下。
- P2 类目缺失 = PermanentError → dead + 死因（重试无意义的数据性失败，区别于 transient 停 imaging）[agent-suggested 已实现]。
- P2 run_queue 单条损坏 metrics 跳过不中断整 Run；run_view DB 降级改 stderr 日志。
- 坑：推进链是单事务，异常整体回滚——模拟并发改状态必须在独立连接/独立调用，同事务内的“外部修改”会被回滚（测试设计陷阱）。
- 验证：pytest 244 全绿；修复点突变 5/5 杀伤。
