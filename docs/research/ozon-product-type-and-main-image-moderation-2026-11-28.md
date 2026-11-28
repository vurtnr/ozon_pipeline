# Ozon 商品类型与主图审核调查

两件商品都收到「商品照片与其类型不符」。Seller API 和实际六图对照证实，003 把机械温控器、电子温度计类型和窗式温度计附图放在同一张卡里。002 的图集也混用了两个款式，所选规格是否配无线外置探头尚待核实。建议先确定买家实际收到的实物，再统一类型、标题和整套图。本文只做只读取证和方案研究。 [Ozon Global 类目与类型][global-category] · [Ozon Global 卡片常见错误][global-errors]

## 两张截图提供的证据

| 货号 | 截图中的标题 | 严重错误 |
|---|---|---|
| `OZP1-000000000003` | Умный термостат для теплого пола и радиаторов с выносным датчиком температуры, ручной/автоматический режим | 主图没有展示商品，或商品照片与名称不符。另报商品照片与其类型不符。 |
| `OZP1-000000000002` | Электронный термометр уличный с выносным датчиком, двухэкранный, измерение температуры и влажности, беспроводной гигрометр | 商品照片与其类型不符。 |

表中顺序与用户提供的两张截图一致。003 的第一条报错本身就包含两种情形。两张截图都缺少实际类型 ID、平台主图字段、送审整套图与该采购变体的原图对照，因此**仅凭截图无法断定类型选错，也无法断定模型画错商品**。002 的报错对象是商品照片，应同时核对主图与附图。 [Ozon Global 卡片常见错误][global-errors]

### 如何核实每张卡

在原店铺按 `offer_id` 取得 `product_id`、发布任务和平台类型、标题、图片顺序及审核结果，对照提交时保存的 spec 和 slot 图，再对照选中采购 offer 的变体照片、铭牌、说明书及配件。这样可以分别判断分类是否合适、图是否画对实际货源、最终图片和文案是否指向同一件商品。竞品原图单独用于核对原选品意图。 [Seller API OpenAPI][openapi] · [生图队列的货源与类目输入][imaging-input] · [发布任务按货号对账][receipt-code]

## Ozon 官方规则

### 商品类型来自类目树中成对的 ID

- `POST /v1/description-category/tree` 返回层级树。类目节点有 `description_category_id`、`category_name`，末级类型节点有 `type_id`、`type_name`。应按有效父类目和其下有效类型一起选，检查 `disabled`；卖家后台类目与买家站点的展示类目可以不同。 [官方类目树接口][api-tree] · [Ozon Global 类目与类型][global-category]
- `POST /v3/product/import` 的 `items[]` 把 `description_category_id`、`type_id` 列为顶层必填字段。OpenAPI 明写传 `type_id` 时可省略 `attributes[]` 中的 `id:8229`，并优先使用 `type_id`。依赖属性接口也把 `parent_attribute_id=8229` 指向商品类型。系统应从同一对官方 ID 组包，错误详情出现 `attribute_id=8229` 时用它定位「类型」问题。 [官方导入接口][api-import] · [官方依赖属性接口][api-dependent] · [OpenAPI][openapi]
- 该类目对决定商品特征。以这对 ID 调 `/v1/description-category/attribute` 查 `is_required`、`dictionary_id` 等定义，有字典时用 `/v1/description-category/attribute/values` 查合法值。接口返回一对可用的 ID 只证明这个类目组合存在，实际商品是否适合仍需功能和实物证据。官方建议按真实商品选择，类目错误可导致审核拒绝。 [官方类目属性接口][api-attr] · [官方属性字典接口][api-values] · [Ozon Global 类目与类型][global-category]

### `images[0]` 与 `primary_image`

- `/v3/product/import` 的 `items[].images` 是有序公开链接列表，`items[].primary_image` 是可选的主图 URL 字符串。`primary_image` 缺失或空时用 `images[0]` 作主图。`/v2/product/pictures/import` 的请求项同样支持显式主图，否则首图作主图。该更新方法按**完整图集**替换，应一次提供所有要保留的图片。两个接口的图片使用公网 JPG/PNG 直链。 [官方导入接口][api-import] · [官方图片更新接口][api-picture-import] · [OpenAPI][openapi]
- 读回的字段类型随接口变化。`/v3/product/info/list` 的 `items[].primary_image` 是数组，明确记录了空或未指定时 `images` 首项是主图。`/v4/product/info/attributes` 的 `result[].primary_image` 是字符串，`result[].images` 保持卡片图片顺序。因此 `primary_image` 为空时，还要读 `images[0]` 并打开卖家后台预览确认。 [官方商品信息接口][api-product] · [官方商品特征读回接口][api-product-attrs] · [OpenAPI][openapi]

### 主图验收看可辨认的真实商品

- Ozon Global 要求主图只有一张，与商品名称和描述一致，彩色、清晰、对焦、无水印，完整显示所售商品，让买家理解其外观及用法。正面展示是官方建议。官方错误示例还要求展示整个商品或整套商品，而非只有包装、配件或部件。附图也应展示同一件商品，与名称和描述一致。 [Ozon Global 图片要求][global-images] · [Ozon Global 卡片常见错误][global-errors]
- 主图和附图均可用信息图。中国区 Global 页面要求竖版 `3:4`，也说明比例不符时平台可能裁切或加边。该页禁止不能展示所售商品的图片、类似 3D 模型的商品草图、未经许可的他人商品照片，以及价格、折扣、联系方式等文字。项目可选干净背景并保留足够边距，便于裁切后看清整件商品。 [Ozon Global 图片要求][global-images]
- Ozon 的 Seller Edu 编辑器示例支持用 AI 补齐画幅边缘或替换真实照片的背景，并明确按示例换背景时保留原图商品。这个示例说明的是编辑能力，Global 的成图审核仍按上面的一致性要求。**项目建议**用本 SKU 实拍或已获授权的同款实物照片作主图底图，允许生成背景、排版及经核实的图文，保留商品本体。对电子件保住屏幕数量、面板、旋钮、按键、接线及实际随箱探头。任何生成的场景图也按这个标准验收。 [Ozon Seller Edu AI 照片编辑器][seller-ai] · [Ozon Global 图片要求][global-images]

## 用 Seller API 核实平台读回和审核

下表的请求形状、响应路径和字段类型按 Ozon 官方 OpenAPI 的 `paths`、`components.schemas` 和响应示例核对。四个 `POST` 方法在此用于读取。 [Ozon 官方 OpenAPI][openapi]

| 要核实的事实 | 请求 | 读响应 |
|---|---|---|
| 导入或更新任务回执 | `POST /v1/product/import/info`，传原 `task_id`（`int64`） | 按 `result.items[].offer_id` 匹配本商品，取 `product_id`、`status`、`errors[]`。错误可含 `code`、`level`、`state`、`field`、`attribute_id`、`attribute_name`、`description`、`message`。状态有 `pending`、`imported`、`failed`、`skipped`。 [官方任务回执接口][api-task] |
| 店铺卡的实际类型、主图及当前审核 | `POST /v3/product/info/list`，如 `{"offer_id":["OZP1-000000000003","OZP1-000000000002"]}`。文档要求一批选一种 ID，亦可使用 `product_id` 或 `sku` | 每条 `items[]` 的 `id` 是本店 `product_id`，再读 `name`、`description_category_id`、`type_id`、`primary_image[]`、`images[]`。审核看 `statuses.moderate_status`、`validation_status`、`is_created`、`status`、`status_name`、`status_description`、`status_failed`、`status_updated_at` 及 `errors[]`（错误文字在 `texts` 中）。可售相关信号包括 `visibility_details.has_price/has_stock`、归档标记和 `availabilities[]` 的 `availability`、`reasons`。 [官方商品信息接口][api-product] |
| 当前卡片上的属性与图片交叉核对 | `POST /v4/product/info/attributes`，如 `{"filter":{"offer_id":["OZP1-000000000002"],"visibility":"ALL"},"limit":100}`。第一页可省略 `last_id`，翻页用响应 `last_id` | `result[]` 的 `id`、`offer_id`、`name`、`description_category_id`、`type_id`、`attributes[]`、`primary_image`、`images[]`。其中 `attributes[].values[]` 可核对实际属性值和字典 ID。 [官方商品特征读回接口][api-product-attrs] |
| 判断某张图是否有上传或处理错误 | `POST /v2/product/pictures/info`，传 `product_id` 数组，按官方请求示例可用字符串形式的 ID | `items[]` 按 `product_id` 匹配，读取 `primary_photo[]`、`photo[]`、`color_photo[]` 和 `errors[].url/message`。用于定位具体 URL，再结合商品的审核状态判断内容审核。 [官方图片读回接口][api-picture-info] |

导入接口成功响应的 `result.task_id` 表示平台收到了任务。任务 `status=imported` 表示这次加载结果，仍要看该货号有无错误。尤其当任务 `errors[]` 和商品 `items[].errors[]` 同时可用，应各查一次。商品信息接口的 `ERROR_LEVEL_ERROR`、`ERROR_LEVEL_INTERNAL` 是官方定义的严重错误，`ERROR_LEVEL_WARNING` 是非严重错误。其级别枚举与任务回执的 `level` 字符串分别解读。 [官方导入接口][api-import] · [官方任务回执接口][api-task] · [OpenAPI][openapi]

商品审核以该卡当前 `statuses.moderate_status` 及卖家后台为准。预审数据校验 `validation_status`、商品创建状态与审核结果是独立信号。确认审核通过后，再核对库存、价格、履约及可见性等销售条件。卖家后台区分「准备销售」和「在售」。API 的 `IN_SALE` 是在售过滤条件，`VISIBLE` 只说明买家可见。`/v3/product/list` 官方说明按货号或商品 ID 定向查询时会返回指定商品而不受可见性限制，所以定向查询命中也只证明有这张卡。 [官方商品信息接口][api-product] · [官方商品列表接口][api-list] · [Ozon Global 审核流程][global-moderation]

## 本次只读取证

两件商品来自开发库同一轮选品 `run-20261128-084513-248308`。用当前绑定店铺的 Seller API 读取商品、属性、原任务和俄语类目树，并对照本地 SQLite、生成规格及六图。以下接口虽用 HTTP POST，调用的是查询方法。[开发库](../../data/pipeline.db) · [候选快照](../../data/runs/run-20261128-084513-248308/candidates.json) · [找货快照](../../data/runs/run-20261128-084513-248308/sourcing.json) · [原选源证据](../../data/runs/run-20261128-084513-248308/source-selection.json)

| 核对项 | `OZP1-000000000003` | `OZP1-000000000002` |
| --- | --- | --- |
| 本地 ID / 本店 Ozon ID / 导入任务号 | `4` / `7154790564` / `6146484879` | `5` / `7154782523` / `6146479477` |
| 店铺实际类目、类型 | `17039638 / 970692078` · 气象站与传感器 / 电子温度计 | `17039638 / 970692078` · 气象站与传感器 / 电子温度计 |
| 平台审核错误 | `DESCRIPTION_DECLINE`，`4194` 图像、`8229` 类型 | `DESCRIPTION_DECLINE`，`8229` 类型 |
| 本地记导入成功 / 平台状态更新时间（UTC+8） | `09:15:15` / `09:16:29` | `09:14:48` / `09:16:12` |
| 竞品所示实物 | `5982913503`，窗把手式温度计套件 | `5995733273`，窗把手式双窗体温湿度测量套件 |
| 实际用于生图的货源 | `522068365914 / 5691681010348`，机械式 RTC70.26 电暖温控器 | `627555384564 / 4627696014624`，货源主图为 TA218B 温湿度计，单物理显示面板和桌面支架 |

两笔原任务本次回查都同时返回 `status=imported`、匹配的 `product_id` 和 `level=error` 的审核拒绝。两张卡当前都为 `validation_status=success`、`moderate_status=declined`、`is_created=false`、`status_name=Не продаётся`，且 `has_stock=false`。这组值说明结构校验通过、审核拒绝、当前不在售可以同时成立。平台状态更新时间晚于本地成功事件，与后续审核吻合。首轮原始回执未持久化，无法复原当时的 `errors` 数组。[原导入结果 API](https://docs.ozon.com/api/seller/zh/#operation/ProductAPI_GetImportProductsInfo) · [商品信息 API](https://docs.ozon.com/api/seller/zh/#operation/ProductAPI_GetProductInfoList) · [开发库](../../data/pipeline.db)

店铺读回的 `primary_image` 均为空、`images` 都是 `slot1.png` 至 `slot6.png` 顺序。按读回 URL 下载两张首图，均为 1536×2048 PNG，字节 SHA-256 和解码像素与各自本地 `slot1` 相同。003 图中清楚画出了机械旋钮温控器，但大字写「ЭЛЕКТРОННЫЙ ТЕРМОМЕТР」，卖点卡还写 LCD 和防冻 +5°C。002 图中清楚画出了单面板 TA218B，却写着「两个屏幕」「无线」和窗户/阳台安装。两份本地套图的后五张多处换回竞品的窗式外形，003 尺寸图还出现竞品包装。主图错配与整组混图应一起修。[003 主图](../../data/gen/522068365914/six-4/slot1.png) · [003 尺寸图](../../data/gen/522068365914/six-4/slot2.png) · [002 主图](../../data/gen/627555384564/six-5/slot1.png) · [002 尺寸图](../../data/gen/627555384564/six-5/slot2.png) · [003 竞品原图](https://ir.ozone.ru/s3/multimedia-1-l/wc1000/20764912881.jpg) · [002 竞品原图](https://ir.ozone.ru/s3/multimedia-1-m/wc1000/20976197422.jpg) · [003 货源参考图](https://cbu01.alicdn.com/img/ibank/O1CN01xd3C8e1ZXU4ZND98U_!!2653303204-0-cib.jpg) · [002 货源参考图](https://cbu01.alicdn.com/img/ibank/21243702640_1999779655.jpg)

### 003 的错配从找货开始

竞品图和俄语标题都指向窗式温度计，找货视觉描述却把它写成智能温控套装，声称有电动阀和 LCD。品级图搜把该描述与采购关键词送入查询。机械 RTC70 的图搜相似分为 `0.987109375`，并满足单件起订，自动选源按价格选中。该入口没有调用仓库已有的结构化同款判断。货源详情原文写 `RTC70.26 电暖16A`，参考图可见机械旋钮和开关。没有证据支持智能功能、LCD、防冻 +5°C 或水暖阀套装。[找货快照](../../data/runs/run-20261128-084513-248308/sourcing.json) · [选源详情](../../data/runs/run-20261128-084513-248308/source-selection.json) · [品级图搜实现](../../sourcing_agent.py#L161) · [品级调用分支](../../sourcing_agent.py#L616) · [自动选源实现](../../source_selection.py#L61) · [003 生成规格](../../data/gen/522068365914/six-4/spec.json)

### 002 的关键问题是换源后沿用了竞品卖点

原自动选中的货源是 `731780503200 / 5240089483004`。本地事件记载人工改选为 `627555384564`，最终 SKU 为 `4627696014624`。换源入口校验相似度、起订量和价格，保存图搜列表上的 SKU 与主图，没有为这次改选绑定能核实无线、外探头和窗把手配件的规格证据。货源商品总标题同时写「无线/带线」，单张营销图也无法确认最终 SKU 的配件。本次证据支持标题、图片与实际规格需要重核，无法据此判定电子温度计类型必须更换。[开发库换源事件](../../data/pipeline.db) · [找货快照](../../data/runs/run-20261128-084513-248308/sourcing.json) · [人工换源实现](../../review_server.py#L1683) · [002 生成规格](../../data/gen/627555384564/six-5/spec.json)

### 错误为何能进入发布

1. 生图队列从竞品 `fullCategoryId` 取最后一项，只核对它存在于类目树。`content_agent` 将竞品视觉描述与供应商标题同时交给模型，随后把类目末级俄文大写机械写入图顶。`build_item()` 又从同一 `categoryId` 拆出实际提交的两个 ID。错类目因此能同时污染分类和图中文字。[生图队列](../../imaging_queue.py#L117) · [文案输入](../../content_agent.py#L128) · [主图类目词](../../content_agent.py#L310) · [导入组包](../../listing_worker.py#L502)
2. `slot1` 使用货源列表图片，`slot2` 至 `slot6` 在竞品图存在时使用竞品图。图片接口成功后即记该图产出成功，入队阶段至少一张图即可通过；`slot1` 缺失时首张现存图会成为导入数组首图。这次 `slot1` 存在，缺图置顶是代码允许的另一个场景。[生图参考与成功判断](../../image_worker.py#L336) · [图审入队](../../listing_edit.py#L169) · [图位排序](../../listing_edit.py#L59) · [导入图片参数](../../listing_worker.py#L529)
3. 两份规格都标了 `need_confirm`，校验各发现一条数字无出处。保存图审把待核对标记清除，最终标题仍与初稿相同。现有完整性检查覆盖数字、字段和类目必填，缺少实物、标题、类型和六图一致性的确认依据。[003 规格](../../data/gen/522068365914/six-4/spec.json) · [002 规格](../../data/gen/627555384564/six-5/spec.json) · [数字校验](../../content_agent.py#L454) · [保存图审](../../listing_edit.py#L169)
4. 两件本地当前都显示 `listed / imported`、`can_refresh=false`。现有原任务入口主要处理提交中、结果不明或缺失店铺绑定的旧记录，未读回已绑定商品的后续审核状态。[发布状态资格规则](../../listing_worker.py#L165) · [成功状态写入](../../listing_worker.py#L553) · [开发库](../../data/pipeline.db)

## 两张卡的一次性修正方案

### 先确认要卖的货

| 货号 | 需要卖家确认 | 按核实结果处理 |
|---|---|---|
| `003` | 要卖原候选的窗把手温度计套件，还是所选货源的 `RTC70.26`？请对照实际采购变体的型号、正反面、套件及说明书。标题中的智能功能、手动/自动模式、外置探头、地暖和暖气片适用性各自需要依据。 | 若销售窗式温度计，确认同款窗把手、各组件及实际功能后，以该套件重核官方类型、标题、属性和整套图。若实际已绑定的商品本身就是 `RTC70.26`，以铭牌及控制输出说明判断是否属温控器，核对候选 `(88265327, 95402)` «Терморегулятор, термостат» 及其必填特征。两种实物若属不同商品，应按 Ozon 的新商品路径处理，保留原卡和货号记录。 [Ozon Global 类目与类型][global-category] · [Ozon Seller Edu 类目变更规则][seller-category] |
| `002` | 当前人工选中的变体是否确为 `TA218B`？核对机身物理显示屏数量及显示内容、是否测湿、是否随箱有外置传感器、是有线还是无线、是否支持窗外安装。 | 若实物功能和官方定义支持现有电子温度计类型，保留该类目对，清理无依据的标题及文案并全部换成同款图。如果湿度功能和使用场景支持湿度计分类，再对照相应父类目下的 «Гигрометр» `type_id=91691` 比选。双数值显示、两块物理屏、两件式窗把手套件是三个不同的事实，按实际交付形态填写。 [Ozon Global 类目与类型][global-category] · [官方类目树接口][api-tree] · [Ozon Global 卡片常见错误][global-errors] |

### 再沿原店铺的卡片操作

1. **保存现状。** 按原店铺、原 `offer_id`、`product_id`、任务号保存类型、标题、属性、公开图片次序和审核错误。对照拟发货型号及配件，确定是修正同一商品还是计划销售另一件商品。保留已绑定的原货号和任务历史。 [官方商品信息接口][api-product] · [官方任务回执接口][api-task] · [仓库新建入口保护][publish-code]
2. **同一商品用卖家后台单卡修正。** Ozon Global 给出「商品 → 商品列表 → 编辑商品 → 类目和类型」的单卡变更路径及限制。变更后检查新类型必填特征。Ozon Seller Edu 说明改出另一件商品的编辑会被拒绝。若该卡的类型栏受限，先通过支持或官方归档与新建流程确认怎么处理。OpenAPI 虽有 `new_description_category_id`，只能据此确认请求字段存在，店铺和商品是否允许迁类仍需按后台核实。 [Ozon Global 类目与类型][global-category] · [Ozon Seller Edu 类目变更规则][seller-category] · [官方导入接口][api-import]
3. **统一更换存疑材料。** 主图优先用授权同款实物照片，完整清楚地展示本体和实际随箱组件。逐张复核附图，对不属于同款的包装、安装方式、显示屏或尺寸图删除或重做，同时核对富内容、标题、说明和属性中的功能承诺。如最终只有已确认的主图，可先用它完成重审。纯媒体修正走后台编辑，或在获准的更新流程用 `/v2/product/pictures/import` 提交完整媒体清单。图片内容变化时使用新的直链，任务文档说明媒体地址不变时可返回 `skipped`。 [Ozon Global 图片要求][global-images] · [Ozon Global 卡片编辑][global-edit] · [官方图片更新接口][api-picture-import] · [官方任务回执接口][api-task]
4. **同货号回读验收。** 在后台送审后，等待结果并读回新的类目对、实际主图、完整图片次序和审核状态。对应本轮资料已经应用、审核已明确通过且无当次严重错误，才算修卡验收完成。销售条件则按展示区域和履约模式另查实际在售状态。 [Ozon Global 审核流程][global-moderation] · [官方商品信息接口][api-product]

## 系统预防方案

| 环节 | 确定阻断的情况 | 通过条件 |
|---|---|---|
| 找货后、调用生图前 | 当前供应商变体未确认，或已确认其核心功能、型号、形态、关键部件与拟销售商品冲突。人工改选后，旧身份确认失效。 | 以选中采购变体的实物图和规格锁定商品。区分只测量并显示数值的装置与能控制负载的温控器。竞品类目和视觉识别只给候选，有疑点交人工判定。 [视觉找货][sourcing-code] · [生图队列输入][imaging-input] · [Ozon Global 类目与类型][global-category] |
| 生成文案、审核及发布前 | 类目对不存在、被禁用或当前查不到；选中类目必填属性缺失或字典值无效；拟发布标题、图文或规格仍含未核实的关键承诺。 | 由确认过的实际商品选择成对 ID，再用同一类目对查必填字段。卖点和图中文字引用当前 SKU 的证据。更换货源、类型或关键文案后按当前版本重新确认。 [官方类目树接口][api-tree] · [官方类目属性接口][api-attr] · [图审类目校验][listing-attrs] |
| 媒体审图、上传前 | 指定主图缺失、损坏、不可公开读取或未获同款确认；图集含已确认的异款部件、画错的屏幕、虚构参数或未核实配件；审核过的文件与待提交版本不一致。 | 全套图使用当前货源的身份参考。主图保留真实商品像素，允许背景与排版生成；逐张人工验收关键部件，OCR 或视觉比对只提供疑点。预览最终顺序，明确主图并固定已审图的内容与 URL 版本。 [Ozon Global 图片要求][global-images] · [生成图参考选择][image-refs] · [官方任务回执接口][api-task] |
| 导入以后 | 任务、店铺、货号或产品 ID 对不上，查不到当前审核结果、平台拒绝、发现严重错误，或平台读回资料仍与已审版本冲突时，暂停业务上的「上架成功」。原任务有提交结果不明或已存在平台卡时，禁止从新建入口补发。 | 先保留原货号绑定、`product_id` 和导入任务历史，展示导入和审核各自结果。通过只读查询确认当前平台资料和明确过审后，再展示审核成功。另读库存、价格、履约和销售状态后才确认在售。 [官方任务回执接口][api-task] · [官方商品信息接口][api-product] · [Ozon Global 审核流程][global-moderation] · [仓库新建入口保护][publish-code] |

## 建议先验收的三条规则

1. **同款核验放在比价之前。** 复用已有的结构化同款判断来标记通过、证据不足或明确冲突。保留运营核对入口，在通过的同款 SKU 中按现有单件可采购规则比价。回放 003 时，测温与控制负载冲突应拦在生图前。回放 002 时，卖点仍依赖未经证明的无线、外探头或窗把手形态，应卡在规格核对。再用一个已核实同款的正常 SKU 确认流程可通行。 [已有同款判断][identity-code] · [现有比价规则][source-selector] · [本次只读取证](#本次只读取证)
2. **每张图的主体都来自当前 SKU。** 建议采用「授权实物主体 + 可生成背景与排版」，信息图样式可保留。审核以实物正面、铭牌和随箱件为参照，在全图和缩略图核对主体可辨、关键结构正确、图中文字可核实。专门回放缺 `slot1`、主图正确但附图混入竞品、图审后换源或改图三种情况，均应拦在提交前。确认有可解码、公开可取的上传媒体后，才调用商品导入。 [Ozon Global 图片要求][global-images] · [当前参考图选择][image-refs] · [当前图审入队][review-save]
3. **成功计数等审核明确。** 回放本地先见 `imported`、随后发现 `DESCRIPTION_DECLINE`，应展示「审核拒绝」而非「上架成功」，也不重放导入。审核通过、库存为零时显示审核已通过及当前销售状态。保留任务中的预留号和平台已存在的货号用于防重；新商品的正式货号写入条件建议与你确认后改为审核明确通过，历史绑定继续保留用于对账。 [官方任务回执接口][api-task] · [官方商品信息接口][api-product] · [本地成功记录][local-listed]

需要核实的运营决定是 003 的采购目标、002 所选 SKU 的说明书与随箱清单，以及是否采用上述实物主图和审核成功口径。核实后再确定修原卡或按平台流程处理，并安排离线回放和单卡验收。


[openapi]: https://docs.ozon.com/api/seller/swagger.json
[api-tree]: https://docs.ozon.ru/api/seller/#operation/DescriptionCategoryAPI_GetTree
[api-attr]: https://docs.ozon.ru/api/seller/#operation/DescriptionCategoryAPI_GetAttributes
[api-values]: https://docs.ozon.ru/api/seller/#operation/DescriptionCategoryAPI_GetAttributeValues
[api-dependent]: https://docs.ozon.ru/api/seller/#operation/DescriptionCategoryDependentAttributes
[api-import]: https://docs.ozon.ru/api/seller/#operation/ProductAPI_ImportProductsV3
[api-task]: https://docs.ozon.ru/api/seller/#operation/ProductAPI_GetImportProductsInfo
[api-product]: https://docs.ozon.ru/api/seller/#operation/ProductAPI_GetProductInfoList
[api-product-attrs]: https://docs.ozon.ru/api/seller/#operation/ProductAPI_GetProductAttributesV4
[api-picture-import]: https://docs.ozon.ru/api/seller/#operation/ProductImportPicturesV2
[api-picture-info]: https://docs.ozon.ru/api/seller/#operation/ProductAPI_ProductInfoPicturesV2
[api-list]: https://docs.ozon.ru/api/seller/#operation/ProductAPI_GetProductList
[global-category]: https://global-help.ozon.com/products/requirements/product-info/category?region=CHN
[global-images]: https://global-help.ozon.com/en/products/requirements/media/image-requirements?region=CHN
[global-errors]: https://global-help.ozon.com/products/upload/moderation/errors-with-pdps?region=CHN
[global-moderation]: https://global-help.ozon.com/products/upload/moderation/intro?region=CHN
[global-edit]: https://global-help.ozon.com/products/upload/created-pdp/editing-products?region=CHN
[seller-category]: https://seller-edu.ozon.ru/libra/work-with-goods/trebovaniya-k-kartochkam-tovarov/product-information/kategoriya-tovara
[seller-ai]: https://seller-edu.ozon.ru/libra/work-with-goods/zagruzka-tovarov/zagruzka-media/redaktor-foto-ai
[imaging-input]: ../../imaging_queue.py#L110
[sourcing-code]: ../../sourcing_agent.py#L161
[cover-word]: ../../content_agent.py#L310
[cover-prompt]: ../../image_worker.py#L236
[image-refs]: ../../image_worker.py#L336
[slot-order]: ../../listing_edit.py#L59
[listing-attrs]: ../../listing_edit.py#L82
[review-save]: ../../listing_edit.py#L169
[upload-code]: ../../listing_worker.py#L502
[receipt-code]: ../../listing_worker.py#L590
[local-listed]: ../../listing_worker.py#L553
[publish-code]: ../../listing_worker.py#L650
[identity-code]: ../../sourcing_agent.py#L253
[source-selector]: ../../source_selection.py#L61
