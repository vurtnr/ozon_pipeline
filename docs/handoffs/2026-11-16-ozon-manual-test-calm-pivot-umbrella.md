# Handoff：会话伞（手测重置 → 429 修复 → calm 转向 → 姿态锁）

> 子文档（不重复其内容，按路径读）：
> - `docs/handoffs/2026-11-16-ozon-manual-test-reset-cap500.md` — cap 500 [user-decided] + 全量数据重置
> - `docs/handoffs/2026-11-16-ozon-429-rate-limit-backoff.md` — 429 根因/pace/退避/可行动文案
> - `docs/handoffs/2026-11-16-ozon-style-optimizer-v1.md` — calm 转向 + seerfar 规格落卡4 + 姿态不变量（**最新技术状态以此为准**）
> - `docs/research/ozon-linkpix-skills-techniques.md` — linkpix 反哺清单 T1-T9 + 风险 R1-R8
> - `docs/research/ozon-qwen-vl-style-prompt-optimization.md` — qwen VL 契约（转向后不再用 VL 风格方向）
> - 伞的伞：`docs/handoffs/2026-11-16-ozon-manual-selection-imaging-handoff.md`（流程/模块全貌）

## Current State（2026-11-16 18:10，易过期）

- **8080（PID 28473）停在 429 修复版代码**：calm 模板磁盘实时读已生效，但 `image_worker` preamble 姿态锁、`content_agent --seerfar`、`imaging_queue` 传参是内存模块——**下次真实 run 前必须重启 8080**。8091（PID 2351）更旧，去留待用户。
- 积分账 **280/500**（调试 210 + pilot ≈70）；429 不记账；缓存 24h TTL 明日过期。
- 全部改动**未 commit**（git dirty 含历史会话遗留）；用户未要求 commit，禁批量提交。
- pilot 验收**开放**：calm+姿态版 slot1/4 已示用户（`data/gen/pilot-5980454127/`），用户最后指令是姿态修复（已完成），未明确说"验收通过"。
- 队列已自动带 seerfar 规格（`--seerfar`），无需 rollout 开关；VL 链路已删净。

## 决策账

- [user-decided] cap 500；全量清库手测；Q1-Q5（**已被 calm 转向取代**）；「产品就是产品/不追求复杂提示词/参考 linkpix/规格取自 seerfar」；「遵循原始主图不得篡改外形朝向」。
- [待拍板] ① 烟草类（гильзы/吸烟配件）过 check_record 的禁售缺口；② linkpix 零成本三小条（8% 文字安全区/禁绝对化/占位纪律）+ T1/T6 挑选参考列；③ 8091 去留；④ T8 青虎数据源（缓议，R3 出境+预算口）。
- [agent-suggested] 仅记录于子文档者（pace 2s、退避参数、mm 口径）下次会话须重新确认。

## 稳定事实（子文档未录）

- 服务重载语义：模板磁盘实时读；Python 模块内存驻留→改模块必重启。
- pilot 源图 /tmp 易失，配方：`https://ir.ozone.ru/s3/multimedia-1-v/wc1000/20490318319.jpg` 裁 `(0, 0.26h, 0.62w, h)`；认 **sku 5980454127** 不认 cache index（展平序号随缓存变）。
- 已知残留：卡1 左下留白区偶被画成米色块；I2I 姿态轻微漂移靠人工图审。

## Next Steps

1. 重启 8080 加载 calm/规格/姿态代码 → 用户 UI 重试验收（选品→挑选→生图）。
2. 拍板四项（见决策账）；commit 须用户发起、逐文件。
3. 明日缓存过期后手测真实扣积分，先查 spent_today 与 quota。

## Suggested Skills

- `diagnosing-bugs`：报障先读 run 目录 error_detail + credit_log 时间戳（429 会话沉淀法）。
- `verify` / `harden`：pytest 全量门禁 + 手动定点突变（mutmut 未装，repo 惯例）。
- `grilling`：预算/禁售/供应商类拍板前拷问。
- `research`：青虎口径核对、linkpix 跟进（后台 researcher）。
- `ego-browser`：UI 验收截图对比。
- `obsidian-vault`：归档本伞文档。

## 敏感信息

无密钥写入；workspace 域名已在 research 文档脱敏；积分数字属运营数据。