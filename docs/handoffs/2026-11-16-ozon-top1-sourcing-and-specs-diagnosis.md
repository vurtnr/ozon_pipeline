# Handoff: top-1 货源收窄 + 展示隐藏 + 规格链根因诊断

> 日期：2026-11-16（状态截至 06:50）
> 项目：`/Users/jiaoyumin/rust_workspace/ozon-pipeline`
> 前序：`docs/handoffs/2026-11-15-ozon-specs-and-sourcing-performance.md`（handoff 05，其既定决策继续有效）
> 工作区：大量用户/前序未提交改动 + 本会话改动，**全部未 commit**。禁止 bulk commit/stash/覆盖；提交须按文件/hunk 区分归属。

## 0. 一句话现状

top-1 货源、被拒/淘汰品隐藏、选源判定顺序、规格失败留痕四项已落地（196 测试全绿，服务 8080 运行中）；规格链根因已诊断闭环（Seerfar 上游缺值 + 全等匹配强条件 + 两处代码缺陷已修）；下一步衔接入口与 offer_detail 抓取失败仍未动。

## 1. 本轮确认决策

- `[user-decided]` top-1 契约：每个 Ozon 商品只保留**过同一性闸者中相似度最高的 1 个**（按相似度降序查闸，首个通过即停）；不是"只查第 1 名不过闸就放弃"。
- `[user-decided]` 展示层隐藏被拒 1688 候选，新旧 Run 都生效；逻辑只影响新 Run（旧 sourcing.json 不重建）。
- `[user-decided]` run 页底部「未进入候选的商品」区块（Ozon 选品淘汰品）**整块隐藏**；candidates.json 的 rejected_candidates 数据保留不删。
- `[user-decided]` 修复选源判定顺序（无货源先报 no_source）+ 规格失败留痕（ozon-specs-report.json）；ru PoC 3 积分批准执行。
- `[user-decided]`（handoff 05 延续）规格只服务新 Run；旧快照不重建；未知属性/值不猜、不让 LLM 翻；规格预算 20 请求/Run。
- `[agent-suggested]` **未确认**：查 `/open-api/product/detail/search/ozon` 详情接口官方文档，评估作 variations 缺值品的补规格替代源。下次会话须重新确认。
- `[agent-suggested]` **未拍板**：匹配语义 A（维持全等+扩字典）/ B（子集匹配）/ C（LLM 辅助，违反现行决策需明确批准）。

## 2. 代码落点（详见 diff，不重复实现）

- `sourcing_agent.py`：identity_gate 相似度降序 top-1；删 IDENTITY_PASS_TARGET；num() 提升为模块级 _num。
- `run_view.py`：_sourcing 只渲染 passed；删「未进入候选」区块 + _rejected_card + 孤儿 CSS。
- `source_selection.py`：offers 校验 + identity-passed 检查移到规格检查之前。
- `ozon_specs.py`：每品尝试结果原子写 `ozon-specs-report.json`（ok/null_values/empty_specs/no_sku_match/call_failed/bad_response/budget_exhausted + error + requests）。
- 测试 192→196；两轮独立 reviewer 均 OK with notes（P2 已处置：normalize_specs 委托归属 handoff 05 既定设计；预算截断未尝试品无条目接受为已知限制）。
- 实现细节与逐品证据见两份研究笔记（§5），不在此重复。

## 3. 稳定事实 / 坑（一个月后仍值得读）

### 诊断结论
- "找货查询失败，请稍后重试"症状属 17:26/17:31 旧 Run：1688 网关 HTTP 400（不在可重试集 {500,502,503,504}，vendor/_http.py），search_vl 异常路径**不降级文字搜**。与本次改动无关（时间线 + 23:55 Run 20/20 成功证伪）。
- **规格 null 是 Seerfar 上游缺值**：zh-CN 与 ru-RU 双语言 PoC 同 SKU value 全 null。翻译/换语言救不了；need_confirm 对此类品是正确行为。PoC 单品成功是幸存者偏差。
- 一手约束：variations 接口 `clientLanguage` 必须匹配 `zh-cn|ru-ru|en-us`（网关 400 响应体原文）；裸 "ru" 被拒，代码 zh-CN 合法。
- 匹配是**全字典严格全等**（source_selection.py `== expected`）：跨平台属性词汇表不对齐是自动率天花板的设计杠杆，非语言问题。俄文键 fallback 保留原键（ozon_specs.py characteristics_to_specs），"成功提取"也可能无效。
- 同一性闸会拒高相似候选（本 Run 5 品 sim≥0.99 全拒）——可能 VL 误杀，需人工点开 1688 链接抽查；top-1 本次未少捞（审计证）。
- offer_checks 审计**只记录被对拍过的候选**（top-1 早停），不含全部搜索结果是预期行为。

### 机制坑
- review_server 不热重载：改代码必须重启，用户已两次看到旧页面。nohup 日志重启即丢，stderr 证据不持久。
- Seerfar 缓存 24h 在 pipeline.db `seerfar_cache`；`credit_log` 记账；HTTP 异常不记账不留痕（观测黑洞），业务失败照扣 1 积分。
- 1688/Seerfar 网关 400 均不自动重试；付费调用前必须用户确认。
- 品级 Run 商品不经过词级 sync()；trend/econ 闸仅文档规划；结果页只读、无确认/补规格入口（衔接缺口清单见研究笔记 C 节）。

## 4. 下一步（按优先级）

1. **确认**是否查详情接口文档（免费）→ 字段/积分价核实后再 PoC（需批准）。缺值品补规格的最可能突破口。
2. 诊断 `offer_detail_not_ready`（拿到规格的 3 品全卡此关，1688 详情抓取失败，独立问题）。
3. 真实新 Run 验证：top-1 no_source 率、ozon-specs-report.json 留痕、判定顺序文案。
4. A/B 匹配语义决策（需用户）；字典只从真实 bad case 扩。
5. 下一步衔接/确认入口：非平凡功能，先 grilling 定边界。
6. 提交纪律：本会话改动与前序改动混在工作区，按 hunk 归属分批 commit，message 说明原因。
7. 可选：对变更文件做增量突变加固（harden，本轮未做）。

## 5. 参考产物（不重复内容）

- `docs/research/sourcing-match-and-post-selection-flow.md`：匹配链路 + 选品后流程 + top-1 实现记录
- `docs/research/no-source-specs-and-next-step-wiring.md`：逐品 no_source 根因、规格四层根因、离线重放修正、ru PoC、衔接缺口与 CLI 命令序列
- `docs/handoffs/2026-11-15-ozon-specs-and-sourcing-performance.md`：前序决策与 Seerfar/1688 一手事实
- Obsidian：`Ozon Pipeline Handoffs Index`（vault 知识Thunk）

## 6. Suggested skills

- `diagnosing-bugs`：offer_detail_not_ready、新 Run 异常（先建离线重放回路再猜）
- `research`：详情接口官方文档核查（后台 Agent，写 docs/research/）
- `grilling`：衔接入口/补规格入口的功能边界拷问
- `tdd`：字典扩充、匹配语义变更、衔接切片
- `verify` / `code-review`：每次改动后全量 pytest + 干净上下文审查
- `harden`：测试全绿后对 ozon_specs/source_selection 增量突变
- `obsidian-vault`：归档本 handoff
- `/handoff`（手动）：下次会话结束继续归档