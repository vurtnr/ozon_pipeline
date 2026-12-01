# 旧版 Ozon 运营助手多电脑同店发布与货号兼容设计研究

**建议让新机自动建本地记录，由程序托管的同店发号端统一预留货号。** 客户只需连接店铺、准备商品、确认上架。不同商品同时准备时各拿一号；同一份草稿在另一台机器继续时取回原号。这个选择把“货号唯一”当作程序对同店协作用户的严格承诺。若接受极低碰撞概率且只做各自的草稿，完整 UUIDv4 是免部署发号端的更轻方案。

## 平台依据与设计要点

**同一家店里的多台电脑、后台人工录入和其他 ERP 共用卖家的 `offer_id` 空间。** Ozon 的商品列表可以帮助查出已占用的号。两台电脑可以同时查到空结果，再分别向平台提交。因此，要保证不同商品拿到不同货号，必须说明保证来自哪一道分配约束；导入成功也需要按原任务核实。[Seller 商品货号](https://seller-edu.ozon.ru/libra/work-with-goods/trebovaniya-k-kartochkam-tovarov/product-information/articyl-tovara) · [Seller API 商品列表](https://docs.ozon.com/api/seller/#operation/ProductAPI_GetProductList) · [Seller API 商品导入](https://docs.ozon.com/api/seller/#operation/ProductAPI_ImportProductsV3)

| 设计所需事实 | 平台契约及影响 |
| --- | --- |
| 哪些号已经被占用 | Seller 知识库原文为“В одном личном кабинете у всех товаров, включая архивированные позиции, должны быть уникальные артикулы”。同一卖家后台内每个商品（含已归档商品）须有唯一货号，颜色、尺寸等可售变体也分别占号。重装后仍须承认店里旧卡的实际货号。[Seller 商品货号](https://seller-edu.ozon.ru/libra/work-with-goods/trebovaniya-k-kartochkam-tovarov/product-information/articyl-tovara) · [Global 货号要求](https://global-help.ozon.com/products/requirements/product-info/sku?region=CHN) |
| 新号的格式与旧号的比较 | 导入模型 `v3ImportProductsRequestItem` 将 `offer_id` 列为必填字符串，字段说明上限 50 字符。卖家说明允许字母、数字及部分符号，举例为下划线；官方 API 示例 `PROD-2023-001` 使用了连字符。导入模型未声明字符正则、大小写比较或 Unicode 规范化规则。新格式可以只用示例已覆盖的 ASCII 字符，保存和查询旧号时保留原文。[官方 OpenAPI](https://docs.ozon.com/api/seller/swagger.json) · [官方属性更新示例](https://docs.ozon.com/api/seller/#operation/ProductAPI_ProductUpdateAttributes) · [卖家货号说明](https://seller.ozon.ru/media/instructions/chto-takoe-artikuly-i-kak-rabotat-s-nimi-na-ozon) |
| 两件商品误用同号 | `POST /v3/product/import` 同时承担创建和更新，更新要求提交商品全部信息。导入项用卖家 `offer_id` 标识商品，未提供 Ozon `product_id` 或 `sku`。据此，同号提交存在更新旧卡的风险，不能期待平台一律以重复创建报错。`OFFER_ID_ALREADY_EXISTS` 在专用改号接口有明文规定；普通导入没有逐案规定归档同号、并发同号的最终结果或写入顺序。[商品导入](https://docs.ozon.com/api/seller/#operation/ProductAPI_ImportProductsV3) · [专用改号接口](https://docs.ozon.com/api/seller/#operation/ProductAPI_ProductUpdateOfferID) |
| 能否先向 Ozon 独占一个号 | 在本次取得的 OpenAPI 里，导入只声明 `Client-Id` 和 `Api-Key` 两个请求头，请求体只有 `items`。导入契约未声明调用方幂等键、仅当货号不存在才创建的条件，也未在公开操作中找到原子预留卖家货号的端点。`result.task_id` 在导入受理后由 Ozon 返回。先查再导入，两次调用之间仍容许其他客户端写入。[官方 OpenAPI](https://docs.ozon.com/api/seller/swagger.json) · [商品导入](https://docs.ozon.com/api/seller/#operation/ProductAPI_ImportProductsV3) |
| 重装后可以查回什么 | `POST /v3/product/list` 的 `filter.offer_id` 可一次查最多 1000 个已知货号，文档明确按标识查询时返回匹配商品，不受可见性限制。全店盘点需分别按 `ALL`（全部非归档）和 `ARCHIVED`（归档）分页，各自续传 `last_id`。响应含 `offer_id`、`product_id`、`archived`。空结果只代表本次未命中，不能重建尚未提交、本地已作废或结果待定的分配记录，也不能证明号码从未使用。[商品列表](https://docs.ozon.com/api/seller/#operation/ProductAPI_GetProductList) · [官方 OpenAPI](https://docs.ozon.com/api/seller/swagger.json) |
| 超时后怎样核实旧任务 | `POST /v1/product/import/info` 要求传原 `task_id`，逐项返回 `offer_id`、`product_id`、`status`、`errors`。`pending` 表示排队，`imported` 表示导入成功，`failed` 表示出错，`skipped` 可表示请求没有变化。应使用原店铺和原货号核对回执；响应丢失且没有任务号时，该接口无法凭货号反查任务。商品列表能查现状，但单凭同号命中不能确认是哪次请求写入。[导入结果](https://docs.ozon.com/api/seller/#operation/ProductAPI_GetImportProductsInfo) · [商品列表](https://docs.ozon.com/api/seller/#operation/ProductAPI_GetProductList) |

**核验范围（2026-12-01）。** 本次从 `docs.ozon.com` 实际取回俄文 OpenAPI 原始 JSON（HTTP 200，OpenAPI 3.0.0，`info.version=2.1`，497 个路径）。解压后正文为 4,399,284 字节，SHA-256 为 `d9889263701e7d8a2d3f66b7626963325af5ced58d5572005f387d5ad0846e31`。对照了上述三个端点的操作、请求头、请求与响应模型，并检查公开操作目录。Seller 知识库及卖家媒体本次直连返回 403，Global 货号页返回 HTTP 200，但静态页面仅有应用外壳；相关规则复核自 2026-11-28 留存的官方正文。全程只读取公开资料，未调用任何真实店铺接口。并发写入、读后可见时延和归档同号导入的实际结果均未实测。[官方俄文 JSON](https://docs.ozon.com/api/seller/swagger.json) · [此前核验的规则、来源与旧账本方案](ozon-offer-id-uniqueness-plan.md)

## 新电脑上的客户流程

首次打开时，程序自动创建本地商品库和发布记录缓存。客户保存店铺连接后，程序验证访问权限，在同一店铺空间内创建或接回发号登记。换电脑、换操作员、同一店轮换 API Key 都应回到原店铺空间。真正占号仍发生在「准备上架」，图审、查看商品和预览都不占号。这是建议行为，现行入口仍会因为扫描到本地无法认领的 `OZP1-` 而拒绝启用。[现有启用逻辑](../../offer_ledger.py#L267) · [现有准备上架入口](../../listing_worker.py#L136)

## 选择发号方式

需求有两个独立条件。同店的不同可售变体不能拿到同号，同一发布记录因双击、换人或重试必须能找回原号。商家没有要求货号连续，可以跳号。一个没有旧机数据的新客户端看不到同事刚刚预留、尚未提交的号码。

| 设计 | 同店多人发布 | 重装、重试及代价 |
| --- | --- | --- |
| 平台最大号加一或者每台电脑独立流水 | 两台电脑可同时读到相同状态，选中同号。扫描归档也无法消除这个竞争。 | 零服务，但不能兑现唯一承诺。 |
| 每个变体首次准备时生成完整 UUIDv4，事务保存后才上传 | 可独立工作。在独立均匀生成且保留 122 个随机位时，累计 100 万个号的碰撞概率约为 `9.4 × 10⁻²⁶`。 | 最轻的纯桌面设计。重试必须复用同一草稿的 UUID；只有本地存储时，其他电脑无法找回丢失的草稿。适合接受概率保证且无跨机接手要求的产品。[UUIDv4 规范](https://www.rfc-editor.org/rfc/rfc9562.html#section-5.4) |
| 按店铺共享事务发号，客户无需部署 | 写入同一个分配表，数据库唯一约束拒绝同店不同变体占用同号。 | 支持新机接入和跨机找回原发布记录。需要由产品方运行可持久化的写入端，并在准备上架时联网。建议采用。 |

实际验证用当前版本的 `activate()` 和 `reserve()`，在两个独立临时用户目录模拟同店。两台机器的 Ozon 列表均为空，各自准备不同商品，两个本地商品编号都为 1，双方都拿到 `OZP1-000000000001`。另用两个独立连接验证共享事务模型，不同草稿拿到 `1`、`2`，同一草稿的两个请求均拿到 `3`。强制把已占货号绑定给第三个草稿时，数据库拒绝写入。条件更新竞争提交权，两个连接分别更新 `1` 和 `0` 行。以上均为合成店铺与临时库，没有调用真实 Ozon 或 OSS；共享方案尚未集成桌面程序。[现有单机发号](../../offer_ledger.py#L311) · [SQLite 事务隔离](https://www.sqlite.org/isolation.html)

## 建议实现

1. **认店铺。** 以验证过的卖家账户标识划分店铺，服务端检验操作员对该店的授权。API Key 轮换不改变店铺身份。客户端自报的店铺编号、本地用户名、磁盘路径和 `products.id` 均不足以证明跨机归属。一个有备份的事务写端可以服务多家店。客户端通过接口访问；把 SQLite 文件放进同步盘会产生多个可写副本。[现有商品库和路径绑定](../../offer_ledger.py#L71) · [SQLite 部署方式](https://www.sqlite.org/whentouse.html)
2. **认发布记录。** 每个已决定销售的变体在首次准备之前拥有稳定的草稿标识。先把标识持久化，再请求货号；跨机接手必须从店内任务清单找回原标识。两份互不相识的独立草稿只能保证各自的货号唯一。要识别同款重复建卡，需要另有可靠的商品主档或共同变体标识，不能靠标题或本地行号合并。
3. **一次提交分配。** `reserve(shop, variant_draft_id)` 在同一事务内查找已有绑定，没有才取下一流水、生成货号并写入。约束包括 `UNIQUE(shop, variant_draft_id)` 和 `UNIQUE(shop, offer_id)`。响应丢失时，客户端用原标识取回同号；已作废的号保留占用。初始可用一个服务进程和本机事务数据库，无需为每位客户安装数据库。网断时可以继续做本地草稿，准备上架等待同一写端恢复。[唯一约束](https://www.sqlite.org/lang_createtable.html#unique_constraints) · [现有准备流程](../../listing_worker.py#L136)
4. **控制谁提交。** 单品、批量、命令行共用一条路径。在发起 Ozon 导入前，先以条件更新在共享记录写入提交状态，只有取得提交权的一端可发送。把店铺、原货号、尝试标识、任务号和回执持久化。有任务号就查原回执；请求可能已发送但未拿到任务号时，进入「待核对」，用原店铺和货号查证，保留证据，不自动换号、接管重发或认领陌生商品。服务端提交记录和远端 Ozon 无法合为一个数据库事务，不能承诺端到端恰好一次。权属冲突、过期客户端和迟到回执不能覆盖已有确认结果。[现有导入与异常处理](../../listing_worker.py#L941) · [原任务回执处理](../../listing_worker.py#L835)
5. **保住历史。** 共享端保留持久备份与已分配记录；不得将旧快照直接恢复成可发号的新主库。若无法证明已恢复到最新占用记录，则停发受影响前缀，启用经确认独占的新前缀。恢复成本由产品方承担，安装程序不携带某个客户的真实账本。[原恢复规则](ozon-offer-id-uniqueness-plan.md#31-发号与绑定)

## 旧店切换与保证边界

- 给新分配使用与 `OZP1-` 和早期 `ozp-` 不重叠的专用前缀，例如 `OZP2-`。示例前缀必须先核实可用。仅在店铺首次启用该前缀时盘点普通和归档商品，并与店内其他发号方确认专属使用。随后加入的电脑直接使用已登记的店铺。每次发布前仍定向检查候选号；ERP、表格与手工后台须避开该前缀或共用同一发号入口。平台查询与导入之间仍可能有外部写入，应用内的唯一约束只覆盖遵守此约定的发号方。
- 升级后所有新草稿采用新规则。旧程序停止为新草稿发号。已发布商品继续沿用原货号和本店商品 ID，已预留、在途和状态未知的旧任务保留原号与回执；证据不足的历史任务单独标记「待核对」。无旧账本的全新设备仍可准备确认为新商品的草稿；扫描平台能恢复已知平台商品，不能凭空恢复旧机上尚未上传的草稿、图片或预留号。[旧货号处理](ozon-offer-id-uniqueness-plan.md#4-旧货号切换)

## 发布验收

| 场景 | 应观察到的结果 |
| --- | --- |
| 旧店已有 `OZP1-` 及归档商品，一台空白 Mac 和一台 Windows 同时接入 | 两端进入同一店铺空间；历史商品保持原号，两端不同的新变体得到不同号，即便本地 `pid` 相同。 |
| 两台电脑同时准备同一共享变体、再同时确认提交 | 两边显示同号，只有一端取得提交权。 |
| 分配事务已提交但回复丢失；客户端重装后接回原任务 | 返回同号；已持久化的分配总数不变。 |
| Ozon 导入后回复丢失，或已知任务仍在排队 | 有任务号查原回执；无任务号显示待核对。换机器也不能盲目再次提交。 |
| 旧账本丢失、外部系统占用候选号、托管写端临时离线 | 全新商品走专用新前缀；有争议的旧任务单独核对。已占号停在导入前。断线草稿保留，不启用另一套流水。 |
| 同一店轮换密钥、另一店尝试访问原店记录 | 前者找回原绑定；后者无权读取、预留或提交原店记录。 |

本研究未改变发出的安装包、现行货号、真实店铺或客户数据。
