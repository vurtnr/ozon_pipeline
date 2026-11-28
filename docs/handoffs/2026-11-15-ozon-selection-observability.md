# Handoff: Ozon 简单选品可用性、可观测性与 1688 授权恢复

> 日期：2026-11-15
> 项目：`/Users/jiaoyumin/rust_workspace/ozon-pipeline`
> 状态：本轮修复与本地验收完成；改动未提交，完整真实选品未在更新 AppKey 后重跑。

## Current State

- `[user-decided]` 默认选品页已删除类目选择，仅保留最低/最高期望售价、重量上限、候选数量；后端使用全部未停用叶子类目。当前产品事实见 `PRODUCT.md`，领域语言见 `GLOSSARY.md`。
- 汇率接口曾因 Cloudflare 1010 拦截默认 `Python-urllib` User-Agent 而失败；`selection_input.py` 已增加浏览器 User-Agent，真实请求和契约测试通过。
- `[user-decided]` 选品页增加真实阶段进度条（准备、分析、匹配货源、完成），不伪造阶段内百分比。
- `[user-decided]` 新增 `/runs` 选品记录与 `/runs/<run_id>/log` 用户日志；图审页可经选品记录返回历史结果。日志包含阶段时间线和候选失败明细，固定映射错误文案，不展示 `error_detail`、凭证或原始认证响应。
- `selection_runner.py` 状态写入已改为同目录临时文件原子替换；日志读取跳过不完整 JSONL 行。旧 Run 无日志文件时回退到公开状态。
- 两次真实 Run `run-20261115-172642-503398`、`run-20261115-173129-831712` 的 20 个候选均因同一找货错误失败。最小单候选回放确认实际响应为 HTTP 400 + `AppKeyExpired`，不是无货源。
- 用户已通过 `python3 vendor/1688-product-find/cli.py get_ak` 完成 1688 Ocean Gateway 授权。之后单候选真实回放成功，2 个货源通过一致性检查；未重跑整批。
- `vendor/1688-product-find/scripts/_http.py` 已把该真实 400 响应映射为可操作的 AuthError。此 `vendor/` 路径被 `.gitignore` 忽略，改动目前只在本地，普通 git diff/status 不显示。
- 验证：`170 passed`；相关文件 compileall、`git diff --check` 通过；ego-browser 验证两次历史记录入口、图审→记录→最近结果导航及进度条截图。项目无声明式统一 gate（`NO_GATE`）。
- 本地服务仍为 `http://127.0.0.1:8080/select`，PID `31082`；日志 `/tmp/ozon-review-server-8080.log`。

## Working Tree Cautions

- 本轮相关代码涉及 `selection_input.py`、`selection_runner.py`、`selection_view.py`、`review_server.py`、`run_view.py` 及对应测试；新增 `tests/test_selection_observability.py`。产品事实同步到 `PRODUCT.md`、`GLOSSARY.md`。
- 工作区还有白名单、数据库、`selection_policy.py` 等前序改动和真实 Run artifact。禁止批量暂存或提交；提交前逐文件检查 diff。
- 两次历史 Run 的结果与日志保持原样，不回写伪造修复后的结果。
- 未保存或记录任何 AppKey、Token、认证头；不要在后续 handoff 或日志摘录中加入这些值。

## Next Steps

1. 用户可手动发起一次新的真实选品验证整批流程；不要默认自动触发外部额度消耗。
2. 若需持久化 vendor 的 AppKeyExpired 映射，先让用户选择上游补丁或有针对性的版本控制方式；不要无差别 `git add -f`。
3. 提交时只暂存本轮相关文件，并在 commit/PR 中记录根因：汇率 UA 被 Cloudflare 拦截；1688 AppKey 过期且原客户端丢弃 400 响应细节。
4. 若再次出现找货失败，优先复用单个候选回放和现有 Run artifact，避免直接重跑 20 个候选。

## Suggested skills

- `diagnosing-bugs`：新的真实选品或找货异常，先建立单候选反馈回路。
- `verify`：后续修改后的完整 pytest、编译与 diff 检查。
- `code-review` + `ponytail-review`：提交前独立审查本轮 diff。
- `/implement`（用户手动触发）：新的选品工作流功能。
- `/handoff`（用户手动触发）+ `obsidian-vault`：后续会话保存与归档。
