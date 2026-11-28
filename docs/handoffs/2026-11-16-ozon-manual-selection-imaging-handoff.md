# 2026-11-16 Ozon 选品→生图会话交接（伞文档）

> 本文是会话级入口，**不重复决定细节**。三轮 grilling 的全部 user-decided 决定、覆盖关系、坑清单见
> `docs/handoffs/2026-11-16-ozon-manual-hot-selection-flow.md`（下称「决定文档」）。术语见 `GLOSSARY.md`。

## Current State（2026-11-16，易过期）

新流程已实现并门禁验收：表单（+毛利率/退货率下推）→ Seerfar 热销榜单 → `/selection/<run_id>` 独立页人工挑选（前端筛选）→ 确认找货（sim≥**0.70**+单件起订取最低价，全量图搜轨迹）→ **自动串行生图队列**（文案→套图→审图停）→ 审图页逐 slot 重生+自定义提示词。

- 门禁：pytest **244 全绿**；两轮定点突变 12/12 杀伤；两轮干净上下文审查发现全部修复（P1 状态机 CAS 等，见决定文档末节）。
- **全部改动未提交 git**（含更早会话的未提交改动混在工作区）。提交须按 git 纪律逐文件审 diff，禁止批量。
- 服务：8080 跑新代码（`python3 review_server.py 8080`，日志 data/review-server-8080.log）；**8091 是周六旧实例未停**，验证勿用。
- 真实数据：`data/runs/run-20261116-110059-344445`（2 品：吹风机 sourced 待生图、剃须刀 dead）；更早 run-20261116-103238 为 awaiting。DB 与旧备份本会话开头应用户要求清空过。

## Next Steps（按优先级）

1. **真实生图端到端**（待用户批准成本）：结果页点"生成素材"（≈$0.26/品+文案 LLM）→ 审图验收套图质量 → 试单图重生追加提示词 → dry-run 上架。CLI 序列见 `docs/research/no-source-specs-and-next-step-wiring.md` C 节（Web 编排已替代手工序列，仅排障参考）。
2. **mutmut 正式突变门禁**：未安装（ENV_MISSING），本会话以手动定点突变替代；安装需用户批准（harden skill 禁止自动装）。
3. 用户手动验证反馈循环：报障 → diagnosing-bugs → ego-browser 回路（已有 spaceId 31 可复用）。
4. [agent-suggested 未确认] 旧词级 CLI 的 search_vl/identity_gate/search_text 遗留代码清理；`docs/ozon-user-driven-selection-workflow-plan.md` 决定 11 过时文本修订；ego-browser 0.6.2.5 升级（用户未答复）。

## 关键文件地图

| 模块 | 职责 |
|---|---|
| `imaging_queue.py` | 生图队列（imagine_product/run_queue），CAS 状态推进+在途锁+PermanentError |
| `selection_runner.py` | 选品编排：awaiting_selection 暂停点、confirm_selection、队列接线 |
| `selection_view.py` | /select 表单 + /selection/<id> 榜单页（FORM_SCRIPT/HOT_SCRIPT 内嵌 JS） |
| `source_selection.py` | sim≥0.70+moq=1 最低价选源（SIM_MIN/SELECTION_RULE） |
| `sourcing_agent.py` | search_trace 纯图搜+轨迹落盘；旧词级 CLI 遗留未删 |
| `review_server.py` | 路由：stage/imagine/slot-regen/candidates/approve；regen_slot 单图重生 |
| `run_view.py` | 结果页：勾选品过滤+阶段徽章+轮询脚本 |
| `image_worker.py` | generate_slots：slot extra_prompt 追加、局部重生合并报告 |

测试：`tests/test_imaging_queue.py`、`test_image_worker_prompt.py`、`test_selection_runner.py`、`test_selection_web.py`、`test_run_view.py`、`test_sourcing_run.py`、`test_source_selection.py`。
门禁命令：`python3 -m pytest tests/ -q`（无 lint/type 配置；JS 用 `node --check` 提取脚本验证）。

## 会话级坑（决定文档已有更全清单，此处仅补入口）

- 内嵌 JS 的 Python 三引号转义、手动突变的 pyc 陷阱、推进链单事务回滚 → 见决定文档「坑」节。
- 浏览器验证用 ego-browser（skill 指引 `ego-browser skill`）；选择器须唯一（`tr:first-child`），歧义会抛 ElementResolutionError。
- 花 Seerfar 积分前确认缓存状态（同参数 24h 命中）；本会话已清过一次缓存。

## Suggested Skills

- `diagnosing-bugs`：用户报障时（本会话模式：截图+真实 run 数据→浏览器回路）。
- `ego-browser`：一切 UI 验证/冒烟（优先于其他浏览器工具）。
- `tdd`：新功能契约先行；`verify`：交付前门禁；`harden`：突变加固（先解决 mutmut 安装决定）。
- `grilling`：新需求边界拷问（本会话三轮模式有效）；`domain-modeling`：术语变动同步 GLOSSARY。
- `code-review` / `ponytail-review`：提交前干净上下文审查（编码审查隔离是宪法要求）。
- `obsidian-vault`：handoff 归档。

## 敏感信息

无密钥写入本文档；Seerfar/百炼/1688 凭证在 `config.py` 与环境，勿输出。
