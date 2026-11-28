# Handoff: 找货性能优化 + Ozon 变体规格接入 + 货源图片修复

> 日期：2026-11-15
> 项目：`/Users/jiaoyumin/rust_workspace/ozon-pipeline`
> 状态：代码已完成，全量测试 **192 passed**；真实 Seerfar 单品 PoC 成功且仅扣 3 积分。尚未重启服务或启动整批新 Run。
> 工作区：有大量用户/前序未提交改动，禁止 bulk commit、stash 或覆盖。此次没有提交 commit。

## 0. 一句话现状

找货已从全串行改为 4 路并发并补全限流/图片缓存；新 Run 可在 1688 同一性通过后，按独立 60 积分上限补 Ozon 变体规格并进入确定性选源；1688 缩略图防盗链已修复。真实整批 SKU 匹配率仍待下一次新 Run 验证。

## 1. 已确认决策（本轮用户明确批准）

- `[user-decided]` 找货优化全部实施：商品级并发、图片复用、同一性闸提前终止；1688/VL QPS 调研同步完成。
- `[user-decided]` 规格切片只服务新 Run；旧 Run 的 `source-selection.json` 不重建，旧失败 Run 重试不得新增规格费用。
- `[user-decided]` 先执行 1 个 SKU、3 积分的真实 PoC，不直接跑 30 品。
- `[user-decided]` 只为已有 1688 同一性通过货源的候选查规格；规格查询独立上限 20 请求/Run，即最多 60 积分。
- `[user-decided]` 首版只做确定性中俄/单位归一化；未知属性或值继续 `need_confirm`，不让 LLM 猜。
- `[user-decided]` 货源图片丢失问题与规格链路一起修复。

## 2. 代码落点（详见 diff，不重复实现）

### 找货性能

- `sourcing_agent.py`：4 个商品 worker、每品独立临时目录、结果顺序保持；图片原子缓存；同一性闸最多检查 5 个、通过 3 个即停；1688 图搜/文字搜/混合直连共享进程内 1 QPS 起始限速。
- 历史 Run 静态重放：同一性 VL 对拍 132 → 106；实际墙钟提速未做整批实测。
- QPS 一手调研：`docs/research/1688-vl-qps-limits.md`。1688 实际 endpoint 的公开 QPS 未确认；限速仅进程内首次调用，手工并行 CLI 和 vendor 内部重试不共享槽位。

### Ozon 规格链

- `seerfar_client.py`：新增 `/open-api/product/detail/variations/search/ozon`，3 积分/次；规格与选品的 Run 预算双向隔离；24h 参数缓存继续生效。
- `ozon_specs.py`：仅处理同一性通过候选；分页后精确匹配 `records[].sku == ozonId`；失败/超额保留 `missing_ozon_specs`；原子写 `ozon-specs.json`。
- `spec_normalization.py`：常见中俄颜色、`ё/е`、尺寸符号与单位、PoC 数量字段及包装数量的确定性归一化；冲突返回失败，未知不猜。
- `source_selection.py`：Ozon 与 1688 两侧共用归一化，仍保持严格规格字典匹配，没有放宽为近似匹配。
- `selection_runner.py`：新 Run 写入 `specs_enabled=True`；仅该标记存在且 `source-selection.json` 不存在时补规格。旧 Run 无此标记，不会新增费用。
- `run_view.py`：1688 `<img>` 添加 `referrerpolicy="no-referrer"`，解决本地 Referer 导致 alicdn 403。

### 测试

- 最终门禁：`python3 -m pytest -q` → **192 passed in 3.93s**；`git diff --check` 通过。
- 独立 reviewer 已审查两轮；第二轮发现的预算耦合、旧 Run 重试付费、请求计数、分页终止、俄语颜色覆盖与测试盲区均已处理。

## 3. 真实外部事实 / 本次诊断沉淀

### Seerfar 缓存

- `run-20261115-181105-383577` 的 10 个热销榜单请求全部命中 24h 缓存，无真实 API 调用、无积分流水；真实数据来自 `run-20261115-172642-503398`。
- `candidates.json.fetched_at` 当前表示派生文件生成时间，不代表真实抓取时间；该可观测性误导尚未修。
- 页面候选数量默认 20，但该 Run 的 `selection-input.json` 实际提交 30；没有强制改回。

### 规格 PoC

- SKU `3373259252` 第 1 页命中，`totalPages=1`，实际特征：`sourceName=Единиц в одном товаре`、`name=单位一种商品`、`value=2`。
- 真实 worker 利用缓存生成 `{"3373259252":{"数量":"2"}}`。
- `credit_log.run_id='poc-20261115-variations-3373259252'` 仅 1 条、3 积分；后续缓存验证没有重复扣费。
- Seerfar 变体接口不能按变体 SKU 精确过滤，必须分页后客户端匹配；`pageSize` 官方未给上限，当前用 20。
- 官方文档：`http://doc.seerfar.cn/api-docs.config.json`；当前热销榜单响应只有重量/尺寸/变体关系，销售属性来自 variations 接口。

### 图片根因

- 同一 alicdn URL：无 Referer 或 1688 Referer → 200；本地 `127.0.0.1:8080` Referer → 403。
- 浏览器动态加 `no-referrer` 后同一图片恢复 800×800；随后已落地到 `run_view.py` 并加回归测试。

## 4. 下一步（需用户确认真实外部费用）

1. 重启 `review_server.py` 使新代码和图片修复生效；当前运行中的旧 Python 进程不会自动 reload。
2. 经用户确认后启动一个新 Run，观察实际找货耗时、规格费用、自动选源率与 `need_confirm` 原因。规格段硬上限 60 积分；Seerfar 热销榜单若参数不变仍可能全部缓存命中。
3. 只用真实 bad case 扩展规格映射；未知中俄值不要为了提升自动率而猜。严格匹配仍可能因 1688/Ozon 键集合不同而保留 `need_confirm`。
4. 后续独立切片可考虑：Seerfar 缓存命中/真实抓取时间展示、显式强制刷新入口。不要删除缓存来“刷新”。
5. 尚未做真实 1688 endpoint 配额压测；如需压测必须另行确认额度与 QPS 阶梯。

## 5. 注意 / 风险

- 没有启动整批新 Run，真实端到端 1688 SKU 匹配率、规格总费用和找货墙钟时间未验证。
- 旧 Run 文件未重建；`data/pipeline.db` 含本次 PoC 积分/缓存记录，且该库在会话前已有其他未提交修改。
- 本次没有修改 Seerfar 缓存 TTL、没有提供强制刷新按钮、没有处理旧 Run 结果。
- 工作区还有大量与本切片无关的用户改动，审查/提交时必须按文件和 hunk 区分。

## 6. Suggested skills

- `diagnosing-bugs`：新 Run 的图片、规格、缓存或性能异常。
- `tdd`：新增规格映射、强制刷新和缓存可观测性切片。
- `verify`：每次改动后的全量 pytest 与 diff 检查。
- `code-review`：新 Run 前审查最终 diff，尤其付费预算和旧 Run 隔离。
- `research`：1688 实际 endpoint 配额、Seerfar 分页/语言行为的进一步一手核查。
- `harden`：测试全绿后对 `ozon_specs.py`、`spec_normalization.py` 做定向突变加固。
- `/handoff`（手动）：下次会话结束继续归档。
