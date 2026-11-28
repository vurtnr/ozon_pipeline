# Handoff：选品 429 限流根因与退避/pace 修复

> 伞文档：`docs/handoffs/2026-11-16-ozon-manual-selection-imaging-handoff.md`。前序：`...-manual-test-reset-cap500.md`（cap 500 [user-decided] + 全量数据重置）。

## Current State（2026-11-16 16:00，易过期）

- 用户报障：50 候选/毛利 5/退货 15 启动选品 → 通用文案「选品暂时未完成」。`error_detail`=HTTP 429（run-20261116-153625-429608）。
- **根因**：Seerfar 秒级限流（实测容忍≈3 并发/短窗）；`SFP.run` 串行批调无 pace，响应快时下一调用落同秒 → 429；旧 `_post_with_retry` 立即重试同窗必败 → 整 Run failed → 通用文案。
- **已修** [agent-suggested]：`seerfar_client` 付费调用 `_pace()` ≥2s 间隔（锁串行化并发）；429 退避 3s→跨分钟、有界 3 试（POST 与 quota 共用）；`selection_runner._failure_message` 429 → 「选品接口限流（请求过密），请稍后重新尝试」。回归 5 条（mock urlopen，零积分）。pytest **270 全绿**；8080 已重启。
- 验证：4 并发 productReport 探针修复前 RED(3ok+1×429) → 修复后 GREEN；quota 同秒双发修复前 429 → 修复后 GREEN。
- 积分账：调试共耗 210/500（含用户失败 run 30）。用户原 run 前 3 批已缓存，UI「重新尝试」预计 ≤70 积分、~20-30s（pace 后 10 调用≈20s+）。

## 稳定事实（一个月后仍值得读）

- **Seerfar 限流实测契约（2026-11-16，doc.seerfar.cn 不可达，无一手文档）**：2 并发 ok；4 并发 1×429；同秒 quota 双发 429；1s 间隔串行偶发 429（响应快时同秒）；2s 间隔串行安全。阈值按端点可能不同，pace+退避为保守覆盖。
- 429 不记积分账（HTTP 非 200 退预扣）；限流探针成本=成功前缀×单价。
- 诊断法沉淀：秒级时间戳台账对比 + 零成本 quota 探针 + 并发探针分级逼出限流形状；单点 429 勿先猜 QPS/分钟窗（本次三个假设均被探针 falsify）。
- 选品 Run 时长因 pace 从 ~10s 变 ~20-30s（10 调用上限），后台任务+状态页可接受 [agent-suggested]。

## Next Steps

1. 用户 UI 对失败 run 点「重新尝试」验收（awaiting_selection 出现=修复生效）。
2. 若仍 429：退避已兜底；再失败查 error_detail，考虑把 MIN_CALL_INTERVAL 上调或按端点配额。
3. 8091 旧实例去留仍待用户拍板（现仍跑无退避旧代码）。