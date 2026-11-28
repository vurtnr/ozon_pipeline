# Handoff：packy-v1 实现落地 + 三后端生图对决

> 不重复以下 artifact，按路径读：
> - 决策账（Q1–Q16 全 [user-decided]）：`docs/handoffs/2026-11-16-ozon-packy-image-pivot-grilling.md`
> - 架构决策：`docs/adr/0001-packy-gpt-image-2-direct-text.md`
> - 三后端对比数据与错误清单：`docs/research/ozon-packy-vs-seedream-pilot.md`
> - Ozon 官方主图规则（无白底硬性条款/禁词）：`docs/research/ozon-official-image-rules.md`
> - 术语：`GLOSSARY.md`（文字直渲/卖点分析/套图/姿态锁/打回）
> - 伞文档遗留（积分 280/500、8091 去留等）：`2026-11-16-ozon-manual-test-calm-pivot-umbrella.md`

## Current State（2026-11-16 ~21:00，易过期）

- **packy-v1 实现完成，pytest 272 green**：config（PACKY 键必填、SEEDREAM 键可选）、
  content_agent（分析链+机械填充+禁词/溯源闸）、image_worker（三后端客户端+主图模板渲染）、
  review_server（packy 九宫格/成本文案/退役尺寸套装模态框）、style_optimizer、sync_to_db。
  **imaging_queue 零改动**（契约兼容）。
- **三后端 pilot 各 9/9**（同 spec 同品 sku 5980454127 挂烫机）：
  packy 12.8min/$4.50 文字零错误；seedream 16.1min 2 字母错误；qwen 4.4min/$0.30 4+ 字母错误。
  产物：`data/gen/pilot-5980454127{,-seedream,-qwen}/`。
- **默认后端 packy**（`IMAGE_BACKEND` 缺省）；seedream/qwen 为关闭的开关。[user-decided]
- 全部改动**未 commit**（git dirty 含历史遗留）；**8080 需重启**才加载新模块。
- **packy pilot 验收开放**：用户未明确说"验收通过"。

## 决策账增量（grilling handoff 之外的新决定）

- [user-decided] 并发**保持串行**（"其实不变"）；提速/混合后端策略均未拍板，勿擅自做。
- [user-decided] seedream 质量不达标弃用；qwen 测试后不采用（直渲俄语不可用，双轨制已退役不回退）。
- [user-decided] 主图模板落盘 `prompts/main_cover_packy_v1.txt`（磁盘实时读），占位符由分析喂料填充。

## 稳定事实与坑

- `SEEDREAM_BASE_URL` 是**完整端点**（.../api/v3/images/generations），代码直接请求不拼路径。
- qwen 新逻辑**不带**旧轨禁文字 negative_prompt（与直渲俄语打架）；`prompt_extend=False` 保留。
- **bash 工具坑**：`A && B && nohup C &` 会把整链背景化、工具退出时杀进程组 →
  nohup 启动必须是**独立命令**（seedream 首次 launch 因此静默失败，重跑才成功）。
- **费用记录缺口**：seedream report `cost_usd=0` 是占位；packy $0.5/qwen $0.033 为标价/旧价；
  三后端真实扣费均待控制台核实。API 返回 usage 被客户端丢弃，本地无真实账单。
- `banned_in()`：топ 按词边界匹配（防误伤 Автоподача）；review_server 人工贴片闸复用同函数。
- 品类词=官方类目末级俄文名大写；长名（ОТПАРИВАТЕЛЬ ДЛЯ ОДЕЖДЫ）主图自动排两行，可读。
- 徽章数字机械取 seerfar（重量优先/尺寸其次），无数据省略——LLM 不产 badge。

## Next Steps

1. packy pilot 9 张验收 → 通过后删 `text_overlay.py`/`prompts/card*.txt`/`dimensions.py`
   （card*.txt 未 commit，**先 commit 再删**；commit 由用户发起、逐文件）。
2. 重启 8080 → 真实 run 端到端验收（选品→挑选→生图→审图）。
3. 核实三后端控制台扣费 + packy 令牌分组（须 image）。
4. **轮换方舟 API key**：用户曾在聊天示例中粘贴明文 key（值不录于此），建议作废重发。
5. 可选未拍板：无文字方向图走 qwen 的混合策略、产品内并发提速、扩大模型对比样本。

## Suggested Skills

- `verify` / `harden`：pytest 门禁 + 变更文件增量突变。
- `diagnosing-bugs`：报障先读 run 目录 error_detail + credit_log 时间戳。
- `ego-browser`：审图台 UI 验收截图、方舟/packy 控制台查账（需用户登录态）。
- `grilling`：混合策略/并发/删旧资产前拷问拍板。
- `obsidian-vault`：归档本 handoff。
- `research`：扩大模型样本或核官方单价。

## 敏感信息

无密钥写入本文档；方舟 key 聊天暴露事件仅记处置建议，值不落盘。
