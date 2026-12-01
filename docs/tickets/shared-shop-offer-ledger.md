# 同店共享发号工单

集成分支 `feat/shared-shop-offer-ledger`。以 `df7f12b81a` 的[业务规格和验收场景](../research/ozon-multi-device-offer-id-design.md)为准。本地工单在实现合并、验收通过后勾选关闭。所有工作树在本项目父目录下，命名为 `ozon-offer-<工单小写>`。

- [x] **STORE**（`91b3648`）事务分配、提交权、任务回执和回滚保护已合并。13 项隔离测试通过。
- [x] **AUTH**（`50a72c6`）验证店铺凭据、盘点新前缀。28 项隔离测试通过，覆盖跨店请求、密钥轮换、平台错误和归档分页。
- [x] **GATEWAY**（`6762d75`）已接入店铺鉴权、共享记录、提交权、回执和运维命令。5 项回环 HTTP 及运维测试通过。
- [x] **TASKVIEW**（`50f39ea`）空商品库可进入「同店上架记录」、按原任务查询并重新载入。合成店铺浏览器验证覆盖桌面、窄屏、文本转义和请求顺序。桌面数据端点由 DESKTOP 实现。
- [x] **RECONCILE**（`a6e7dd0`）20 项目标检查通过。已授权同店同事从另一台机器查询原平台任务，迟到回执不能回退状态；公开尝试标识不能伪造提交者的写权。
- [x] **DESKTOP**（`4605267`）配置、准备上架、单品/批量/CLI、跨机任务清单和原任务核对已接入。68 项目标检查通过。
- [x] **LEGACY**（`0eaa537`）旧流水停止发号。已核验导入的预留沿用原号，经共享提交权发布；未迁移和待确认的旧任务保留原号及证据。41 项合成隔离回归通过。
- [x] **IMPORT**（`5291660`）发布方从停写并核对过的旧账本、保护锚和商品库导出未提交预留，原号由服务端事务导入。11 项隔离回归通过，覆盖跨机交接、重放、旧快照、回滚和公网隔离。
- [x] **ACCEPT** 双客户端、旧号接续、密钥轮换、跨店隔离、离线恢复和原任务回执共 262 项隔离检查通过。Chromium 实际页面从空商品库查回同店任务和已导入商品资料。Tauri 发行模式编译检查通过。生产部署、真实店铺和原生 Windows 安装另行验收。
- [x] **REVIEW** 两路审查及修复已合入（`bfc446d`、`a350610`）。修正草稿身份、提交权和迟到回执、跨机接回、旧号归属及多店索引。最终集成回归通过。

## 工单接口

STORE 实现 `shared_offer_store.py`，提供 `OfferStore(db_path)`、显式 `initialize()`、`shop_prefix(shop)`（尚未登记为 None）、`activate(shop,prefix)`、`reserve(shop,draft_id)`、`get(shop,draft_id)`、`list_records(shop)`、`claim(shop,draft_id,attempt_id)`、`record(shop,draft_id,attempt_id,state,task_id=None,product_id=None,detail=None)`；冲突/不可用由 `OfferStoreError` 表示。`reserve/get/claim/record` 的字典含 `shop,draft_id,offer_id,state,attempt_id,task_id,product_id,detail`。只有 `claim` 的首个获权请求额外返回 `acquired=True`，所有重放均为 False。状态 `reserved,submitting,submitted,uncertain,imported,failed`。明确拒收与可能已发送分开；回执限定同次尝试、同任务。请求丢失未曾发起的预留可安全重读。数据文件消失时正常服务启动失败；需单独初始化，支持独立保护记录/备份，新旧时间点不一致停止发号。

补充接口：`claim(..., expected_failed_attempt_id=None)` 仅在用户确认重试且网关从原任务查得同货号的明确拒收后允许全新 attempt。重放和迟到请求均不得再次获权。客户端只能登记原任务及同任务的商品 ID 证据。`refresh` 核对原尝试、原任务与货号，才可写入 `failed` 或 `imported`。无任务号或未经核实的结果保持待核对。恢复依赖独立保留的保护记录，服务启动 `check()`，初始化、备份和恢复为单独运维动作。

AUTH 实现 `shared_offer_auth.py` 的 `authenticate(client_id,api_key)->str`、`verify_prefix(client_id,api_key,prefix)->None` 和 `OfferAuthError`。认证始终访问官方固定 HTTPS 地址，不泄露密钥。verify_prefix 分页核对所有普通及归档商品，检测游标、数量及业务错误。同店外部分配器须约定专用前缀。GATEWAY 提供服务端和客户端，客户端使用受信发行配置或运维环境 `OZON_SHARED_LEDGER_URL`，仅允许 HTTPS（回环开发例外），不跟随重定向，禁止把未经校验请求体中的店铺当作身份。服务端在无已登记前缀时才盘点、登记，读取也须鉴权。服务端允许管理员配置已独占前缀；备份、恢复与上线地址由实际部署者指定。

DESKTOP 复用 STORE/GATEWAY 状态语义，断开共享端不得回退到单机发号。图审成功保存跨机复用的草稿 UUID，准备上架再绑定目标店铺。远程导入之前先认领，提交后持久化 task_id 和匹配回执。无任务号时，只有读回仍为预留且本机从未提交，才允许重新确认。同店清单按显示的任务号核对原回执，空库新机可用已核实的本店商品 ID 读取 Ozon 商品资料。尚未同步的本地草稿内容仍保存在原电脑。LEGACY 在公共入口覆盖正式号、已预留、在途、历史归档，跨店不能认领。ACCEPT 以合成店铺、临时文件和真实 HTTP 双客户端覆盖验收，不触发真实运营调用。