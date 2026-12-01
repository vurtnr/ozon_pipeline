# Ozon 商家货号规则与防重方案

**状态：已被[同店共享发号设计](ozon-multi-device-offer-id-design.md)取代，旧 `OZP1-` 账本停止发号。** 新货号由共享端以 `OZP2-` 前缀分配；旧号保留原值，经发布方核验导入的共享绑定后以原号走共享提交，已提交或结果待确认的商品沿用原货号，证据不足的旧任务挂起。

## 1. Ozon 官方规则

核验日期为 **2026-11-28**。证据来自 Ozon Seller 知识库、Ozon Global 卖家帮助中心，以及从 Ozon 官方站点读取的 Seller API OpenAPI 文档。API 字段与限制以具体端点的规范为准。本节结论基于公开文档核验，运行行为未经卖家后台验证。[官方俄文 OpenAPI](https://docs.ozon.com/api/seller/swagger.json) · [官方英文 OpenAPI](https://docs.ozon.com/api/seller/en/swagger.json) · [官方中文 OpenAPI](https://docs.ozon.com/api/seller/zh/swagger.json)

### 1.1 商品货号、`product_id` 与 SKU

| 名称 | 谁分配、何时可用 | 官方依据 |
| --- | --- | --- |
| 商品货号（Артикул，Article code），API 字段 `offer_id` | 卖家在自己的商品体系中指定，创建商品时必填。Seller 后台商品列表的「Артикул」列可查看，API 导入、商品列表及详情使用 `offer_id`。 | [Seller 商品货号](https://seller-edu.ozon.ru/libra/work-with-goods/trebovaniya-k-kartochkam-tovarov/product-information/articyl-tovara) · [Seller API 商品导入](https://docs.ozon.com/api/seller/zh/#operation/ProductAPI_ImportProductsV3) |
| Ozon Product ID，API 字段 `product_id` | Ozon 在商品上传到系统时生成的数值标识。商品列表和导入结果使用 `product_id`，商品详情响应使用 `items[].id` 表示同一字段。 | [Global 货号与 Ozon ID](https://global-help.ozon.com/products/requirements/product-info/identifiers?region=CHN) · [Seller API 导入结果](https://docs.ozon.com/api/seller/zh/#operation/ProductAPI_GetImportProductsInfo) · [Seller API 商品详情](https://docs.ozon.com/api/seller/zh/#operation/ProductAPI_GetProductInfoList) |
| Ozon SKU，API 字段 `sku` | Ozon 分配的商品标识，可在前台商品页和报表查看。Global 帮助写作「创建商品卡时分配」，Seller 知识库把分配时点明确为「通过审核后」。API 也记载了导入出错、归档时尚无 SKU 的商品。买家页可将 SKU 标为「Артикул」，该页面标签对应 Ozon SKU。 | [Global 货号与 Ozon ID](https://global-help.ozon.com/products/requirements/product-info/identifiers?region=CHN) · [Seller 如何查找 SKU](https://seller-edu.ozon.ru/libra/work-with-goods/zagruzka-tovarov/created-goods/uznat-sku-tovarov) · [Seller API 商品操作流程](https://docs.ozon.com/api/seller/#tag/Process) |

Ozon 卖家媒体把通过审核后可供买家搜索的数字码也称作「Ozon Product ID」。Global 标识帮助与 Seller API 将 `product_id` 和 `sku` 分列。页面字段映射采用 API 中的具体字段，买家页面的商品代码按 Seller 的 SKU 指南识别。[Ozon 卖家媒体货号说明](https://seller.ozon.ru/media/instructions/chto-takoe-artikuly-i-kak-rabotat-s-nimi-na-ozon) · [Global 货号与 Ozon ID](https://global-help.ozon.com/products/requirements/product-info/identifiers?region=CHN) · [Seller API 商品列表](https://docs.ozon.com/api/seller/#operation/ProductAPI_GetProductList) · [Seller 如何查找 SKU](https://seller-edu.ozon.ru/libra/work-with-goods/zagruzka-tovarov/created-goods/uznat-sku-tovarov)

### 1.2 唯一性、变体及格式

- **唯一性范围是同一个卖家后台，包含已归档商品。** Seller 知识库原文为「В одном личном кабинете у всех товаров, включая архивированные позиции, должны быть уникальные артикулы」。面向跨境卖家的 Global 货号页同样将唯一性限定在一个后台。Seller 的商品上传指南还规定，跨后台创建相同商品卡也会受重复商品审核限制。该指南描述的是商品卡内容的审核。公开货号规则未给出同一法人拥有多个后台时的全部重用条件。[Seller 商品货号](https://seller-edu.ozon.ru/libra/work-with-goods/trebovaniya-k-kartochkam-tovarov/product-information/articyl-tovara) · [Global 货号要求](https://global-help.ozon.com/products/requirements/product-info/sku?region=CHN) · [Seller 商品上传与编辑指南](https://seller-edu.ozon.ru/libra/work-with-goods/zagruzka-tovarov/creating-goods/zagruzka-tovarov)
- **每个颜色、尺寸等可售变体独立分配货号。** Global 合并商品卡指南要求先把每个变体作为独立商品录入并分配唯一货号，再用同一个型号或合并字段将它们放进同一张前台商品卡。API 导入也要求每个商品分别占用一个 `items` 元素，合并卡片使用属性 `9048`。[Global 商品型号与变体](https://global-help.ozon.com/en/products/upload/merging-products/intro?region=CHN) · [Seller API 商品导入](https://docs.ozon.com/api/seller/zh/#operation/ProductAPI_ImportProductsV3)
- **经济装有专门的同号辨识规则。** 俄文 API 价格端点说明，普通商品的 `offer_id` 与经济装的 `quant_id` 相同时，用 `quant_size=1` 指普通商品，用对应包装数量指经济装。库存端点也记载 `SIZE_REQUIRED_FOR_NOT_UNIQUE_OFFER_ID`。该条款适用于这些专门的价格、库存定位场景。普通商品创建和颜色、尺寸变体仍按上面的帮助规则处理。[Seller API 更新价格](https://docs.ozon.com/api/seller/#operation/ProductAPI_ImportProductsPrices) · [Seller API 错误文档](https://docs.ozon.com/api/seller/#tag/Errors)
- **商品货号最多 50 字符，导入时为必填字符串。** Ozon 卖家说明将货号上限写为 50 字符。俄文 OpenAPI 的 `v3ImportProductsRequestItem` 将 `offer_id` 列为必填，字段说明明确「Максимальная длина строки — 50 символов」。改号接口的旧值和新值均有 `maxLength: 50`。[Ozon 卖家媒体货号说明](https://seller.ozon.ru/media/instructions/chto-takoe-artikuly-i-kak-rabotat-s-nimi-na-ozon) · [Seller API 商品导入](https://docs.ozon.com/api/seller/zh/#operation/ProductAPI_ImportProductsV3) · [Seller API 改号](https://docs.ozon.com/api/seller/zh/#operation/ProductAPI_ProductUpdateOfferID) · [官方俄文 OpenAPI](https://docs.ozon.com/api/seller/swagger.json)
- **已证实的字符包括字母、数字及部分符号。** Ozon 卖家说明列出字母、数字和部分特殊符号，并以下划线为例。商品属性更新 API 的 `offer_id` 示例 `PROD-2023-001` 覆盖 ASCII 大写字母、数字及连字符。Global 帮助示例 `13789530_чёрный` 使用西里尔字母。导入和改号的字段模型未给出完整字符表、字符正则或 Unicode 计数语义。公开规范未证实货号比较能否依靠大小写、空白或 Unicode 规范化区分。Seller XLS 指南的大小写示例描述的是颜色等**商品属性**如何参与判重。[Ozon 卖家媒体货号说明](https://seller.ozon.ru/media/instructions/chto-takoe-artikuly-i-kak-rabotat-s-nimi-na-ozon) · [Seller API 商品属性更新](https://docs.ozon.com/api/seller/#operation/ProductAPI_ProductUpdateAttributes) · [Global 货号要求](https://global-help.ozon.com/products/requirements/product-info/sku?region=CHN) · [Seller XLS 上传指南](https://seller-edu.ozon.ru/libra/work-with-goods/zagruzka-tovarov/creating-goods/cherez-xls-shablon) · [官方俄文 OpenAPI](https://docs.ozon.com/api/seller/swagger.json)

### 1.3 同号导入、改号、归档与删除

| 操作 | 官方行为与证据边界 | 官方依据 |
| --- | --- | --- |
| `POST /v3/product/import` 重传相同 `offer_id` | 该端点创建或更新商品，`items[].offer_id` 是导入项的卖家商品标识，导入项没有 `product_id` 或 `sku`。由这一接口结构可判断，重传指向已有商品的货号会进入更新路径，且更新需要提交商品的全量信息。碰撞可能改写原商品。公开规范未逐案定义归档商品同号、同批重复项或并发同号的结果。 | [Seller API 商品导入](https://docs.ozon.com/api/seller/zh/#operation/ProductAPI_ImportProductsV3) · [官方俄文 OpenAPI](https://docs.ozon.com/api/seller/swagger.json) |
| 导入结果 | 导入为异步任务。用 `result.task_id` 调 `POST /v1/product/import/info`，核对每项的 `offer_id`、`product_id`、`status`、`errors`。`pending` 为排队中，`imported` 表示成功导入，`failed` 表示失败，`skipped` 可表示没有变更。接口接收了任务时，商品结果仍需通过该端点核对。 | [Seller API 商品导入](https://docs.ozon.com/api/seller/zh/#operation/ProductAPI_ImportProductsV3) · [Seller API 导入结果](https://docs.ozon.com/api/seller/zh/#operation/ProductAPI_GetImportProductsInfo) |
| 修改已存在商品的货号 | Seller 后台允许在编辑商品卡或专用「更新货号」功能里改号。普通 XLS 商品导入改填新值会按新商品卡处理。API 专用端点 `POST /v1/product/update/offer-id` 接收 `update_offer_id` 中最多 25 组 `offer_id` 与 `new_offer_id`，目标已被其他商品使用时返回 `OFFER_ID_ALREADY_EXISTS`。帮助页提供改号历史入口，公开文档未承诺旧号的重新分配时点或条件。 | [Seller 商品货号](https://seller-edu.ozon.ru/libra/work-with-goods/trebovaniya-k-kartochkam-tovarov/product-information/articyl-tovara) · [Global 货号要求](https://global-help.ozon.com/products/requirements/product-info/sku?region=CHN) · [Seller API 改号](https://docs.ozon.com/api/seller/zh/#operation/ProductAPI_ProductUpdateOfferID) |
| 商品归档与恢复 | 归档保留商品，已归档位置仍占用货号。API 使用 `POST /v1/product/archive` 和 `POST /v1/product/unarchive`。归档请求只返回请求状态，可用商品详情核实实际状态。官方还区分手动、自动及季节性自动归档，恢复受相应的条件和限额约束。 | [Seller 商品货号](https://seller-edu.ozon.ru/libra/work-with-goods/trebovaniya-k-kartochkam-tovarov/product-information/articyl-tovara) · [Global 商品归档](https://global-help.ozon.com/en/products/upload/created-pdp/archive?region=CHN) · [Seller API 归档](https://docs.ozon.com/api/seller/#operation/ProductAPI_ProductArchive) · [Seller API 恢复](https://docs.ozon.com/api/seller/#operation/ProductAPI_ProductUnarchive) · [Seller API 商品列表](https://docs.ozon.com/api/seller/#operation/ProductAPI_GetProductList) |
| 永久删除与号码重用 | Seller 和 Global 帮助只允许删除未通过审核的归档商品。API `POST /v2/products/delete` 的对象是归档且无 SKU 的商品，用 `products[].offer_id` 指定，每次最多 500 项。通过审核且取得 SKU 的商品留在归档库。删除后不可恢复，公开帮助与 API 未写明获准删除的商品货号是否释放、何时释放或可否重用于另一商品。 | [Seller 删除商品](https://seller-edu.ozon.ru/libra/work-with-goods/zagruzka-tovarov/created-goods/udalit-tovary) · [Global 商品归档](https://global-help.ozon.com/en/products/upload/created-pdp/archive?region=CHN) · [Seller API 删除](https://docs.ozon.com/api/seller/zh/#operation/ProductAPI_DeleteProducts) · [Seller API 商品操作流程](https://docs.ozon.com/api/seller/#tag/Process) |

### 1.4 查询现有及归档货号

| 用途 | 官方端点与规则 | 官方依据 |
| --- | --- | --- |
| 为指定卖家后台盘点货号 | `POST /v3/product/list` 需要 `Client-Id` 和 `Api-Key`。分别用 `filter.visibility=ALL` 和 `filter.visibility=ARCHIVED` 遍历。`ALL` 的定义是「所有非归档商品」，包含不可见的非归档商品。`ARCHIVED` 查询归档，另有 `AUTO_ARCHIVED`、`MANUAL_ARCHIVED`、`SEASONAL_AUTO_ARCHIVED` 可用于细查。列表项含 `offer_id`、`product_id`、`sku`、`archived`。 | [Seller API 商品列表](https://docs.ozon.com/api/seller/#operation/ProductAPI_GetProductList) · [官方俄文 OpenAPI](https://docs.ozon.com/api/seller/swagger.json) |
| 分页 | 每个可见性筛选使用自己的游标。首请求的 `last_id` 留空，俄文和英文文档规定 `limit` 为 1–1000。后续请求传上一页 `result.last_id` 并继续读取 `result.items`。数量字段为 `result.total_items`。官方已公告 `result.total` 将于 2026-12-07 停用。响应示例在仅有一项时仍展示非空 `last_id`，该字段本身不表示一定还有下一页。公开规范未定义全量遍历的快照一致性。 | [Seller API 商品列表](https://docs.ozon.com/api/seller/en/#operation/ProductAPI_GetProductList) · [官方英文 OpenAPI](https://docs.ozon.com/api/seller/en/swagger.json) |
| 核查已知货号 | 同一列表接口可传 `filter.offer_id`，也可改用 `filter.product_id`。文档规定一次只用一组标识符，最多 1000 项，命中的商品不受可见性限制。可直接核对这组货号当前返回的商品与归档标志。 | [Seller API 商品列表](https://docs.ozon.com/api/seller/zh/#operation/ProductAPI_GetProductList) |
| 按标识复核状态 | `POST /v3/product/info/list` 按一类标识 `offer_id`、`product_id` 或 `sku` 批量读详情，单次最多 1000 项。详情含 `is_archived` 和 `is_autoarchived`，分别表示手动与自动归档。 | [Seller API 商品详情](https://docs.ozon.com/api/seller/#operation/ProductAPI_GetProductInfoList) · [官方俄文 OpenAPI](https://docs.ozon.com/api/seller/swagger.json) |

以上接口能查到当前商品和仍保留在档案中的商品。公开规范未提供一个可证明号码从未使用或已可重新分配的历史查询，列表无匹配项仅表明这次查询没有命中。[Seller API 商品列表](https://docs.ozon.com/api/seller/#operation/ProductAPI_GetProductList) · [Seller API 商品详情](https://docs.ozon.com/api/seller/#operation/ProductAPI_GetProductInfoList) · [Seller 删除商品](https://seller-edu.ozon.ru/libra/work-with-goods/zagruzka-tovarov/created-goods/udalit-tovary)

## 2. 变更前为何会撞号

- `products.id` 是当前 SQLite 商品表的自增主键。上架组包直接写 `offer_id = f"ozp-{pid}"`，回执又按同一拼接值匹配。图审、工作台查询、详情和批量确认也各自按本地 ID 拼接货号。开发版使用仓库数据目录，正式版使用应用数据目录。清库重建、恢复旧备份或两个独立库连接同一家店时，本地 ID 的唯一性覆盖不到其他数据库和平台旧卡。 [商品表](../../pipeline.py#L45) · [运行目录](../../desktop/src-tauri/src/main.rs#L21) · [图审](../../listing_form.py#L41) · [工作台](../../listing_view.py#L49) · [组包](../../listing_worker.py#L360) · [回执](../../listing_worker.py#L440) · [SQLite 自增语义](https://www.sqlite.org/autoinc.html)
- 本轮用两个独立的 SQLite 内存库执行真实商品表建表和 `listing_worker.build_item()`，第一库为收纳盒，第二库为温度计。两库都产生 `(1, 'ozp-1')`，货号不同的断言失败。仓库还记录过真实的 `ozp-2` 冲突，平台旧卡是餐具收纳盒，本地待发商品是鼓风机。该历史记录没有证明这次用户看到的重复具体来自哪次重建或哪份库。 [组包测试样例](../../tests/test_listing_worker.py#L12) · [历史事件](ozon-product-import-field-spec.md#2026-11-193-件成功误报平台列表仅见-2-件)
- 当前系统在上传前查同号，发现占用则拒绝，本地认领会拦截同一记录的并发发布。旧号无法自动重新分配，两个独立数据库之间也没有共享的发号约束。 [发布认领](../../listing_worker.py#L82) · [发布前查重](../../listing_worker.py#L508) · [冲突后发布资格](../../listing_worker.py#L45)

## 3. 建议采用的货号规则

本方案适用于当前普通商品及其可售变体。

**新货号格式为 `OZP1-000000000001`。** `OZP1-` 是给本系统保留的前缀，后接 12 位十进制流水，左侧补零，全长 17 个 ASCII 字符。取值从 `000000000001` 到 `999999999999`，耗尽停发。所有受本系统管理的店铺、开发和正式程序只从同一本权威账本取号。每个可单独售卖的规格分配自己的号，同款的颜色或尺寸作为独立变体时也分别分配。商品标题、类目、价格、供应商、竞品 ID、1688 货源编号和本地 `pid` 都不参与编码。

### 3.1 发号与绑定

1. **一本账本。** 发号账本与 `pipeline.db` 分开持久化。单机部署可用一个独立 SQLite 文件，由所有允许为真实店铺发号的程序访问同一份原件。跨主机时也须接入同一个权威写端，接入前其他机器不具备发号资格。账本记录流水、完整货号、目标店铺、分配时间和可审计的绑定状态。分配在一次写事务内递增流水并写入永久占用记录，流水和货号都有唯一约束。记录一经提交永不删除或回收，作废保留，允许跳号。SQLite 写事务能串行化同一数据库的并发写入。 [SQLite 事务](https://www.sqlite.org/lang_transaction.html)
2. **准备时预留，成功时写入商品。** 首次准备上架确认时，先在账本占用货号，再在发布记录保存预留号和目标店铺。只有收到匹配原任务货号、带有效本店商品 ID 且没有阻断错误的成功回执，才写入商品的正式货号和店铺。失败或结果不明时，预留号保留在发号账本及发布记录中。浏览、保存图审和 dry-run 都不发号。
3. **一个入口读绑定。** 图审、工作台搜索、批次确认、CLI、导入请求和回执查询都读持久化的货号。提交前固定店铺、货号，批次确认和历史明细保留当时的货号，实际提交前核对绑定仍与确认清单一致。收到任务号后记录在同一次发布记录中。刷新原任务时，使用记录中的店铺和货号精确匹配回执。明确未提交的普通失败重试沿用已绑定货号。更换同一店铺的 API Key 可继续查询。切换到其他店铺时，原绑定不得随当前连接配置漂移。 [当前凭据读取](../../ozon_client.py#L36) · [当前发布记录](../../listing_worker.py#L411) · [当前批次快照](../../listing_worker.py#L206)
4. **先查店铺，再导入。** 启用前，在暂停真实发布的窗口用 `/v3/product/list` 分别分页盘点每家店铺的 `ALL` 和 `ARCHIVED`，查验保留前缀是否已有占用，并与历史台账核对。分页未完成或前缀权属未确认时暂停切换。人工后台、XLS 和 ERP 为自建商品使用独立前缀。每次导入前用同一接口的 `filter.offer_id` 按具体货号查店铺占用，覆盖归档。命中、权限异常、超时或响应结构异常时停在上传前。其中若有明确记录证明该号从未提交，允许人工确认作废和重配。已发送或结果待确认时保留原号，先按原任务和店铺商品对账，禁止靠换号继续导入。
5. **恢复时先保住流水。** 清空选品、图片、商品数据时保留账本。恢复 `pipeline.db` 前停止真实发布，将旧备份、账本和平台回执对账，防止恢复后的同一商品被当成新商品再分号。开发、测试或备份副本默认不发起真实发布。发行实例必须由部署明确指定。从备份恢复的实例默认只读，普通启动和商品库重建都不得自动初始化账本。账本损坏、缺失、落后或出现分叉时停止发号。只有拿到未回滚的权威记录证明已恢复到最新提交点，才在原前缀下恢复。如果无法证明，原前缀永久停发并保留其历史占用，再经审核启用一个可证明从未使用的新前缀。平台商品列表的最大值只能做核对，不能代替已提交的账本，因为作废号、删除项和结果未知项可能不在列表里。

**保证如何成立。** 同一前缀中的不同货号只相差流水。所有提交过的流水由同一个事务账本唯一分配并永久占用，因而两个有效分配无法得到相同货号。恢复要么保留这份记录，要么停发或使用经确认的新前缀。店铺内同时使用后台、XLS 或 ERP 时，“发布前查询”和“导入”是两次调用，查询无法锁住外部写入。跨渠道保证依赖共同遵守前缀所有权，或让相关写入方统一通过账本。若所有权威记录一并被静默回滚，旧快照无法自行检测，因此恢复必须由部署流程隔离，证据不足就停发。货号唯一针对系统分配的编码，同款重复建卡另由商品身份核对负责。

## 4. 旧货号切换

| 现有记录 | 审核后的处理 |
|---|---|
| 已确认导入，能匹配本店商品与旧货号 | 固化实际旧货号、店铺标识和本店 `product_id`，保留映射。不批量调用改货号接口。 |
| 有导入任务号、已开始提交或结果不明 | 冻结原货号。优先查原任务，必要时查本店商品并人工核对。即使查询暂时没有商品，也不能直接分新号。 |
| 明确从未提交，或确认上一次未建卡、未改卡且没有待处理任务 | 下次准备发布时从账本取新号。如果旧号已出现在对接文件或其他渠道，先保留旧号的占用和关联记录。 |
| 旧货号为别的商品占用 | 保留旧卡。查清本地商品未提交或确认导入未生效后，再给本地商品分新号。仅凭同号、历史错误回执中的 `product_id` 或本地 `pid` 均不能认领旧卡。 |

迁移先对照既有成功回执、待确认任务和店铺商品，保留无法核实的原记录。正式切换后由网页单品、批量和 CLI 共用发号及校验入口。旧发布程序停止向同一家店新建商品，避免重新生成 `ozp-{pid}`。独立数据库同时发布真实商品前还需隔离共享 OSS 路径，目前图片对象键也包含本地 `pid`。 [历史回执问题](ozon-product-import-field-spec.md#2026-11-193-件成功误报平台列表仅见-2-件) · [OSS 对象键](../../listing_worker.py#L391)

## 5. 验收场景

| 验收场景 | 通过条件 |
|---|---|
| 两个库都生成商品 #1，或多个请求同时发号 | 不同商品拿到不同货号。同一商品反复准备发布只展示一个已绑定的号。 |
| 清库、归档、删除、作废或重启 | 已发号不回收。重启从权威账本继续，恢复商品库不会退回发号流水。 |
| 尝试用旧快照恢复账本，或用备份副本发号 | 新实例保持只读，恢复流程阻止发号和真实发布，直到确认权威状态或审核换前缀。 |
| 在售、归档或人工商品占用候选号，或占用查询失败 | 停止上传和导入，显示冲突或查询失败，保留相关记录。 |
| 准备上架、平台拒绝或结果未定 | 商品的正式货号和店铺字段为空。明确可重试的失败沿用原号，匹配成功回执后原号才写入商品。 |
| 提交成功但响应丢失、轮询超时或换店铺 | 不换号、不重提。只用原店铺、原货号和已存任务号对账。 |
| 已发布历史商品和未发出的旧草稿并存 | 旧卡和旧任务能用原号查询。确认未提交的本地草稿准备发布时获得新号。 |

首次启用、账本位置和备份恢复操作见 [运行说明](../../README.md#首次启用商家货号)。

隔离回归覆盖跨库发号、并发准备、账本回退、店铺绑定、已归档货号占用、旧号回执和明确失败后的同号重试。浏览器验证了批量确认、归档占用拦截、作废留痕和按新货号查找商品。开发版已用真实店铺完成只读盘点并启用本地账本。验收没有向真实店铺导入商品。

