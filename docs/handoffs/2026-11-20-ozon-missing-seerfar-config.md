# 2026-11-20 Ozon 选品「暂时未完成」报障：缺配置被吞进通用文案

> 同类前序：`2026-11-16-ozon-credit-fuse-and-actionable-errors.md`（可行动错误文案约定）。

## 报障
用户今天首次点选品按钮，接口秒报「选品暂时未完成，请稍后重新尝试」。

## 根因（两层，均已证实）
1. **配置**：`.env` 第 13 行 `SEERFAR_API_KEY` 被注释（`.env` 改于 11-19 06:08）。`config._load()` 跳过 `#` 行 → `config.SEERFAR_API_KEY=""` → `seerfar_client._request` 在联网前抛 `RuntimeError("未配置 SEERFAR_API_KEY…")`。8080 于 11-19 17:13 重启加载了这份空配置。今日 `run-20261120-093758-210356` 的 `error_detail` 逐字匹配。
2. **代码**：`selection_runner._failure_message` 把「缺配置」这一**可行动错误**吞进通用兜底「稍后重新尝试」，违反 11-16 约定「可行动错误必须给具体中文文案，通用兜底只留未知异常」。重试永远无效（永久性配置错误，非瞬态）。

## 修复
- 配置：取消 `.env` 中 `SEERFAR_API_KEY` 的注释（恢复用户原有真实密钥，非猜测/占位），重启 8080（旧 PID 83479 → 新 PID 69439；8091 旧实例未动）。
- 代码：`_failure_message` 增分支 `isinstance(exc, RuntimeError) and "未配置" in str(exc)` → 「选品服务未配置，请补齐 SEERFAR_API_KEY 并重启服务」。回归 `tests/test_selection_runner.py::test_missing_config_shows_actionable_message`（复用熔断/429 两条测试的同款编排接缝）。

## 验证（零选品积分）
- 回归红→绿：修前 `assert '未配置' in '选品暂时未完成…'` 失败；修后通过。
- `pytest tests/test_selection_runner.py tests/test_config_startup.py` → **15 全绿**。
- 免费 `SF.quota()`（0 积分、不记账）走与选品相同的 `_request` 缺配置闸：成功，`creditLimit=10000 / creditUsed=939` → 密钥有效、闸通过、额度充足。
- 重启后 `/select` HTTP 200。

## 稳定事实
- 缺配置属可行动错误，通用兜底只留未知异常；报障先查 run 目录 `selection-status.json` 的 `error_detail`（API 响应会剥掉它）。
- `.env` 键被注释 = 空配置（`config._load` 跳过 `#` 行，`os.environ.setdefault` 不覆盖）；`review_server` 不热重载，改配置/代码必须重启。
- 凭据行取消注释用 sed 原地完成（edit 工具会把 185 字符密钥写进可见输出）；密钥值全程未显示，临时备份已删。

## 状态
改动未 commit（与仓库当前大量未提交改动一致）。失败任务可在选品记录点「重新尝试」续跑（`retry_selection` 复用 `selection-input.json`，不重复付费）。

---

# 报障 2：选品成功后点「找货」秒报 failed（Ozon 图片 CDN 直连 DNS 失败）

## 报障
选品已成功，榜单里选 10 个商品点「找货」，接口秒回 `state=failed`、`message=选品暂时未完成，请稍后重新尝试`。`run-20261120-100635-364012/selection-status.json` 的 `error_detail=<urlopen error [Errno 8] nodename nor servname provided, or not known>`。

## 根因（已证实，非代码缺陷而是出网环境）
- 找货阶段 `sourcing_agent.localize()` 先把 Ozon 主图（`ir.ozone.ru` / `ir-20.ozone.ru`）下载到本地再喂 1688 图搜。本机 `socket.getaddrinfo("ir.ozone.ru")` 瞬间抛 `gaierror errno 8`（EAI_NONAME），`localize` 主域+ir-20 镜像双双解析失败 → 异常冒泡到 `_execute_sourcing` → 通用兜底文案。
- 对照：`api.seerfar.cn`、`www.baidu.com` 直连解析正常（所以选品成功）；仅 `ozone.ru` 境外 CDN 解析不到。
- 机制：企业网（DNS 10.32.140.171/10.40.2.240，search domain trinasolar.com）+ Clash Verge。`nslookup`（直发 UDP53，被 Clash 劫持）对 ir.ozone.ru 返回 fake-ip `198.18.0.63`；但 Python `getaddrinfo` 走 mDNSResponder→企业 DNS→NXDOMAIN。Clash `enable_system_proxy:false`、TUN 虽配置开启却未对 getaddrinfo 生效 → 应用必须显式走 Clash 代理。

## 修复（仅配置，零代码改动）
`.env` 末尾增 `HTTP_PROXY/HTTPS_PROXY=http://127.0.0.1:7897`（Clash Verge `mixed-port`）+ `NO_PROXY=127.0.0.1,localhost`。`config._load()` 把这三行注入 `os.environ`，`urllib.request.getproxies()` 自动经代理出网；国内 API（Seerfar/百炼/1688）由 Clash 规则直连。重启 8080（69439 → 72907；8091 未动）。

## 验证
- 复现 loop：`getaddrinfo ir.ozone.ru` 红（errno 8）；经 `127.0.0.1:7897` 代理 GET 同一张图 `21015136848.jpg` → 绿（9304 bytes，2.5s）。
- 真实代码路径：`import config`（加载 .env 代理）后 `SA.localize(该图)` 下载成功 9304 bytes；`urllib.getproxies()` 返回 `{http/https: 127.0.0.1:7897, no: 127.0.0.1,localhost}`。
- 不回归选品：`SF.quota()` 经代理 0.48s 仍 OK（`creditLimit=10000 / creditUsed=1039`，Clash 对国内域直连）。
- `pytest tests/test_selection_runner.py tests/test_config_startup.py tests/test_sourcing_run.py` → **33 全绿**；重启后 `/select` HTTP 200。

## 稳定事实
- 境外 CDN（ozone.ru 等）本机直连 DNS 失败，需经 Clash 代理出网；选品用的国内 API 不受影响。
- `urllib` 只读 env 代理（`HTTP(S)_PROXY`），不读 macOS 系统代理；故 Clash「系统代理」开关对 Python 无效，须设 env 或 TUN 真正生效。
- `ps eww` 只显示 exec 时环境；`config._load()` 运行时注入的代理不在其中，验证用 `urllib.getproxies()` 而非 ps。
- 依赖 Clash Verge 运行且 mixed-port=7897；若退出 Clash 或改端口，需同步 `.env`。