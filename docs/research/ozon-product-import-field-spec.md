# Ozon 新商品导入：图审时必须核对什么

适用范围：本店单 SKU、realFBS，目标接口 [创建或更新商品 `POST /v3/product/import`][import]。字段核对日期：2026-11-18；文案与富内容更新：2026-11-19。**本地入队、Ozon 导入成功、商品在售是三个不同的结果。** 早期验收未提交真实商品；后续用户自主执行后的真实故障见下方事件记录。

## 字段清单

“必填”说明**何时需要**；“图审动作”说明**由谁提供**。例如货号是接口必填，但无需运营手输。OpenAPI 镜像在 `v3ImportProductsRequestItem.required` 列出 `offer_id`、`price`、`description_category_id`、`type_id`；这不是商品能创建成功的充要条件。

| 字段 | 必填层级与适用条件 | 图审动作 / 后续发送值 | 证据 |
|---|---|---|---|
| `items[].offer_id` 卖家货号 | 通用必填 | 每件商品在实际发起导入前生成 32 字符的 UUID v4 十六进制货号，图审无需手填 | [官方公告 666][666] 明确标记必填；[接口结构镜像][schema] |
| `description_category_id`、`type_id` | 通用必填，必须是一对对应的上架类目和类型 | 新套图使用对照实际 SKU 确认的官方类目与类型。发布前校验当前类目树，选品类目与竞品类目供参考 | [官方类目树][tree]、[接口结构镜像][schema]、[本地解析实现][client] |
| `price`、`currency_code` | 售价通用必填；币种与店铺配置一致，不能把 CNY 当成通用要求 | 运营填正数售价，或显式采用定价器建议；本店系统传 CNY、价格转字符串 | [接口结构镜像][schema]、[文档正文转引][guide]、[本店币种记录][store] |
| `old_price` 划线价 | 选填；提供时须大于 `price` | 可手改或留空，不固定为售价的两倍。留空时不发送 | [接口结构镜像][schema]、[本店组包][worker] |
| `depth`、`width`、`height`、`dimension_unit` | 建卡业务必需；真实包装三围及单位，不缺省、不为零 | 运营按包装实测或供应商包装资料填 cm，系统乘 10 传整数 mm。**商品本体尺寸、竞品规格、图片贴字都不能代填** | [导入正文转引][guide]：`Don’t skip these parameters ... and don’t specify 0`；[本店后台记录][form] |
| `weight`、`weight_unit` | 同上，须是**发货毛重** | 按发货状态连包装称重，或查供应商包装资料，填整数 g。属性 4383 是**商品净重（不含包装）**，是否必填看类目。两项独立：装箱后 300 g 只证明毛重，不能抄成净重 | [导入正文转引][guide]、[本店后台记录][form]、[第一方类目样本][sample] |
| `name` 标题 | 当前镜像未将其标成 schema 必填；后台样本也不支持断言所有类目都强制手填 | **项目入队必填**。生成俄语标题可改；图审上限 200 字符是项目规则，不是 Ozon 上限 | [接口结构镜像][schema]、[本店后台记录][form]、[本地校验][edit] |
| `vat` | 按卖家适用税务规则；并非所有卖家都填 `0` | 本店 worker 配置为字符串 `"0"`，只读展示；换主体须核对税务配置 | [接口结构镜像][schema]、[本店组包][worker] |
| `attributes[].id / values` | **类目必填**：取所选类目和类型的 `is_required`。字典属性还需真实 `dictionary_value_id`；自由文本填 `value`；是否多值看 `is_collection` | 显示常用可选项，并追加白名单外的必填项。品牌、型号不根据标题猜；类目或属性读不到不能入队 | [官方属性方法][attrs]、[第一方类目样本][sample]、[导入正文转引][guide] |
| 商品简介 `description_ru` → 属性 4191 | 按类目；有该简介属性才发送，是否必填看它的 `is_required`。未发现 v3 item 顶层 `description` | 保留原俄语简介，可手写、修改或清空；已隐藏生成按钮。富内容会替代买家看到的简介，但简介仍影响搜索，不自动清空或停止提交。本地限 1000 字符。无 4191 时仅存本地 | [第一方类目样本][sample]、[表单][ui]、[官方富内容帮助][rich-help] |
| 主题标签 → 属性 23171 | 只按当前类目定义发送；本例为非集合自由文本 | 使用 `qwen3.8-flash`，显式 `enable_thinking:false`，按品类和当前商品资料生成多个俄语 `#标签`，可改写、增删。本例拼为一个 `value`；集合类目按行提交多个值，无属性不发送 | [第一方类目样本][sample]、[表单][ui]、[百炼型号说明][flash] |
| JSON 富内容 → 属性 11254 | 仅在类目定义为单值自由文本时提供专用入口；不假定所有类目都支持 | `qwen3.8-flash` 根据当前标题、简介、货源标题和类目组织俄语章节；程序确定性生成 `version:0.3`、`raShowcase/billboard` 图文段，图不够时用 `raTextBlock`。完整 JSON 可预览、采用、编辑或清空；以一个 JSON **字符串**存入 `values[0].value`，不拆成多值，不另加 item 顶层字段 | [官方 JSON Schema][rich-schema]、[官方富内容帮助][rich-help]、[第一方类目样本][sample] |
| `images[]`、`primary_image` | 导入媒体为可公开访问的图片 URL，可显式指定主图 | `slot1` 为主图，新套图补齐六张后逐图确认。发布上传经审核的文件版本，匿名读取核对后才提交有序图集与 `primary_image` | [导入正文转引][guide]、[本店后台记录][form]、[本店组包][worker] |
| `barcode` 条码 | **履约条件**：中国/香港 FBP 入合作仓逐件需码；这是入仓要求，不等于 v3 导入对所有 SKU 强制传 `barcode` | 本店 realFBS 单品工作台不要求录码 | [官方 FBP 公告 89][89]（发布时为 v2）、[本店后台记录][form] |
| 海关编码 22232、其他受类目约束的特征 | **按类目/日期**。Ozon 公告明确把 22232 扩大到“大多数类目”，缺必填值不能建 SKU，并非所有类目都必填 | 使用当前类目定义，不写死为必填或选填；缓存可能滞后 | [官方公告 660][660]、[第一方类目样本][sample] |
| 视频、PDF、营销色图、促销、服务/迁类字段 | 指定对应媒体、业务或更新场景时再处理；未标 schema 必填不代表每种业务都可省 | 本店单品新建流程不发送 `complex_attributes` 视频、`pdf_list`、`color_image`、`promotions`、`new_description_category_id` 等；不让运营为新卡填 `product_id`、仓库或库存 | [接口结构镜像][schema]、[导入正文转引][guide]、[本店组包][worker] |

## 类目核对：鼓风机，不是全平台模板

本次向 Seller API **只读实查** `description_category_id=17039623`、`type_id=91617`：`/v1/description-category/attribute` 返回 52 个属性，仅 **85 品牌**（字典）、**8229 类型**（字典）、**9048 型号名称**（文本）标为必填。4191 `Аннотация` 是可选自由文本；22232 在这次响应里是可选字典。可对照[同类目本地快照][sample]。加湿器等其他类型必须另查，不能复用这张清单。

- **字典列表 ≠ 字典搜索。** 实查 `POST /v1/description-category/attribute/values`，品牌返回 `Hansa`（5056747）、`Samsung`（5060050）；实查 [`.../values/search`][search]，用 `attribute_id=85, value="Нет бренда"` 搜到 `id=126745801`。按用户配置，图审品牌为空时自动查询当前类目的官方「无品牌」候选并默认选中，不硬编码字典 ID；已有选择和查询期间的手改不覆盖。未找到或字典不可用时保持空白，不伪造候选。默认值仅填在表单，保存或入队才持久化；它**不能证明商品无品牌**，有实际品牌时仍须改选。搜索的 `value` 至少 2 字符、`limit` 1–100，不传 `language`；列表可传 `language` 和 `last_value_id`，参数界限来自[接口结构镜像][schema]。服务端校验字典 ID 是正整数，不逐值回查 Ozon，不认证父子依赖或商品真实性。
- **商品颜色 10096** 读取同一类目和类型的 `RU`、`ZH_HANS` 列表，按字典 ID 对齐。审核台按 `中文 · 俄文` 展示，两种语言都能搜，多色逐个添加。保存与导入仍用 `dictionary_value_id` 和俄文规范值。Seller API 不可用或未拉全时，`17039623/91617` 用[卖家后台只读核验的 56 项双语快照][color-snapshot]。回退前核对完整 ID 集合和双语字段；在线结果不覆盖这份快照。其他类目不复用它，历史的部分已用值也不当作整表。
- **8229 的边界还没有一手写入结论。** [依赖属性方法][deps]的[镜像描述][schema]称 `parent_attribute_id = 8229` 的特征对应 `type_id`，不应在 `items.attributes.id` 重复指定；同一镜像的 v3 import 示例却仍含 `id=8229`。**项目取舍：类型只传 `type_id`，不要求运营再填 8229。** 不据这段话排除其子属性。父值限制子属性的候选值，不等于子属性必填。
- **4191 的映射依据。** 上述类目实查确认它名为“简介”；[镜像][schema]中的 v3 item 属性表没有顶层 `description`，`/v4/product/info/attributes` 示例的 4191 值为整段描述。按适用类目发送 4191 是有依据的项目映射，不是“全平台都有 4191”的官方明文。

## 图审入队与发布边界

仅保存可留空包装或售价，商品仍为 `review_pending`。入队请求提交**表单当前值**，服务端核对文案、包装、价格、图片和类目要求，保存人工版本 `spec.listing_edits` 后使一次审核生效（`review_pending → approved`）。类目定义按类目对缓存 **24 小时**；过期重新请求，读取失败不凭旧定义放行。见[表单][ui]、[校验和持久化][edit]、[类目读取][client]、[审核记录][review]。

浏览图审页不调用文案模型。生成标签或富内容只返回预览，不修改 spec 和审核状态；「采用建议」只改屏幕上的输入，仍须人工保存或入队。生成中或预览后手改会令建议过期，不能覆盖新稿。模型不提供发货毛重、包装尺寸或商品净重。

富内容按[官方 Schema][rich-schema]使用数字 `version:0.3`，标题/正文为 `{content:[...]}` 文本对象，图片同时填 `src` 与 `srcMobile`。图片 URL 由本商品实际 slot 文件与既有 OSS 上传路径构造，不由模型生成；本地预览映射回商品图，图审不上传，worker 才将对应文件上传到相同地址。生成前检查单图不超过 10 MB / 1600 万像素；不把官方推荐宽高当硬性最小值。保存/导入做基础 JSON、图文结构和公网 JPG/PNG 直链检查，不等于完整 Schema 和 Ozon 媒体审核；手工粘贴的其他布局需在官方编辑器核对。

模型共用同步出口显式关闭思考，标签与富内容使用 JSON Object 回复；仍校验业务形状、俄语、禁词与数字出处。上游鉴权、权限、参数、限流、网络或回复格式失败返回可操作的中文信息和 HTTP 502，不把上游失败归成商品输入 HTTP 400，不暴露凭据、上游请求头或响应体。故障回归从旧版 `400 + 文案服务暂不可用` 转绿；旧请求未留上游证据，不能断言原故障的具体上游原因。

验证边界：一次经用户批准的 `qwen3.8-flash` 短文本请求返回 4 个有效俄语标签；富内容布局经官方 Draft7 Schema 校验。富内容生成、保存与 worker 使用隔离回放验证，未再调用付费模型，未上传 OSS 或向 Ozon 导入真实商品。

后续按用户选择解除启动耦合：`SEERFAR_API_KEY`、`PACKY_IMAGE_API_KEY`、`PACKY_BASE_URL` 未配置不再阻止图审启动；Seerfar 和 Packy 的公共请求路径在实际网络调用前明确报缺配置，Packy 同时在读取参考图前拒绝调用。没有修改真实 `.env`，也没有填占位凭据。已用真实配置重启 8080 并确认 `/review` 返回 HTTP 200、新版富内容入口存在且简介生成按钮已隐藏。未配置的集成需补齐真实配置并重启后使用。

后续连接故障诊断：同一 Python 环境对配置域名的非计费 `/models` 请求复现 `SSLEOFError`，curl 和官方北京通用域名也曾在 TLS 握手时失败；未改代码、密钥、地址或证书校验，原配置随后恢复 HTTP 200。经用户另行授权，在运行的 8080 对标签、富内容各调用一次：均 HTTP 200，分别返回 5 个有效俄语标签、3 个富内容模块，未保存、入队、上传或重试。证据确认间歇性传输中断，不足以定位具体网络设备或上游节点；本次没有代码修复，不能据一次恢复保证不再断连。

只有显式启动的 [listing worker][worker] 才组包、上传图片并调用导入，可由工作台确认按钮或 CLI 执行；入队本身不发布。Ozon 返回 `task_id` 后需查 [`/v1/product/import/info`][info] 的逐品 `status`、`errors`：即使 `status=imported`，存在 `level=error` 或级别不明的错误也不得计为成功；仅明确的 warning 不阻断。匹配的回执为 `failed` 且没有已知的本店商品 ID 时，才按明确拒收处理。收到任务号不代表导入成功，导入成功也不等于可购买。

### 在工作台找回入队商品

- 顶部「商品与上架」进入 `/products`：按标题、商品编号、货号、来源参考 ID 或本店 Ozon 商品 ID 搜索，可筛选待上架、结果待确认、导入失败、已导入或待审图。流水线也保留待上架、已导入列，选品任务结果提供商品状态链接。
- 入队成功直接进入 `/product/{id}?queued=1`，显示从 `spec.listing_edits` 读取的最终标题、简介、价格、包装毛重与尺寸、类目属性（含富内容）、保存时间和本地文件位置。已入队商品为只读回看，不会重新调用模型或覆盖资料；旧图审商品链接跳到该记录，而不悄悄切换到下一件待审商品。
- `approved` 表示已保存至本地队列，**不会自动启动发布程序**。`listed` / 本店 `ozon_product_id` 表示有本地导入记录，不代表在售；本店商品 ID 与 `products.ozon_id` 来源参考 ID 分开显示。没有平台审核、库存和可售状态的核验，界面始终标「在售未核实」，可前往卖家后台核对。
- `listing_worker` 实际运行时把最后阶段、时间、导入任务号和受控失败说明保存到 `metrics_json.listing`；成功回执且本店商品 ID 有效时才推进 `listed`。上传或校验失败可查失败记录；提交请求后断连或轮询超时显示「导入结果待确认」，保留任务号，不谎报失败并诱导重复提交。不保存上游响应体或凭据；已知官方错误码仅保留受限字符集。工作台在执行期间显示同一进程的活动状态；重启后不会根据旧阶段猜测仍在运行或自动接管重提。
- 本次故障原因是图审/流水线筛掉 `approved` 且原商品记录只显示审核日志，并非入队时丢失资料。真实商品仅只读核对；发布成功、失败与超时的验收使用临时数据库、spec 和本机替身，未向 Ozon/OSS 写入真实商品。

### 如何提交到 Ozon

1. 打开「商品与上架」，勾选需要提交的商品，点击列表上方「批量上架」，核对清单并明确确认后开始；仅提交一件时也使用此入口。列表不再提供每行独立的确认提交按钮，点击商品标题仍可查看详情、已保存资料与原任务查询操作。浏览或刷新页面不会提交。
2. `POST /api/products/{id}/publish` 要求 `X-Review-Action: publish` 与 `confirm=publish`。服务端在外部调用前以 SQLite 条件更新认领已批准商品，并在后台复用 `listing_worker`：读取最终保存值 → 上传本商品 slot 图片到 OSS → 生成货号并发起 `POST /v3/product/import` → 保存任务号并轮询 `/v1/product/import/info`。CLI 与网页共用本地防重复入口。明确拒收后，人工重新确认即可发起使用新货号的导入。已导入及结果未知的商品不可再次提交。
3. 页面用只读 `GET /api/products/{id}/listing` 显示本地执行阶段，结束后刷新详情，展示回执、失败或待确认原因。执行中的重复请求返回 409；按货号匹配任务里的商品，不把别的商品回执认作本商品。
4. 轮询未取得最终结果但有任务号时，点击「查询导入结果（不重新提交）」。`POST /api/products/{id}/listing-refresh` 要求 `X-Review-Action: publish` 及当前记录保存的 `task_id`，按原货号核对回执。没有任务号但提交结果未知时，保留本机记录并到卖家后台按原货号核对，核对前不能重新提交。重启中断且尚在上传或校验阶段的记录需人工确认后处理。
5. 此操作完成的是 Seller API 商品导入，不调用库存或仓库接口。导入成功后，仍需在平台核对审核、仓库库存及其他可售条件；工作台不声称已在售。

验收使用临时数据库、真实表单与实际 worker/上传组包函数，在 OSS/Seller API 网络出口回放；涵盖确认前零请求、重复点击、成功回执、失败/超时和原任务查询。未对真实 3 个待上架商品发起上传或导入。

### 列表批量上架

1. 在「商品与上架」勾选可发布商品。「全选（当前筛选结果）」与「反选」只作用于当前显示且允许发布的商品，已导入、待审和结果待确认的商品不可勾选；可清空选择。点击「批量上架」展开本次商品清单，核对后勾选确认并点击「确认并开始上架」。改变选择会取消之前的确认。
2. `POST /api/listing-batches` 接收重复的 `pid`、`confirm=publish`，并要求 `X-Review-Action: publish`。所有商品先在同一 SQLite 事务中校验和认领，任意一件不允许发布就整批拒绝。已认领的商品会阻止单件网页与 CLI 重复认领。
3. 确认后后台按选择顺序串行执行已有 `listing_worker` 上传、导入与结果查询，每件结束才处理下一件。失败或结果待确认后继续后续商品，不自动重试、不设置库存。一次只运行一个批量任务；再次发布必须重新选择并明确确认。
4. 列表显示原生进度条、已处理件数/总数、百分比、当前阶段，以及成功/失败/待确认/中断统计。100% 表示整批处理结束，不代表全部导入成功或在售。逐商品结果链接可查看已保存资料、任务号、本店商品 ID 和受控错误；待确认项只查询原任务，不新建导入。
5. `GET /api/listing-batches/latest` 与 `GET /api/listing-batches/{batch_id}` 只读取本地进度，不调用 Seller API。关闭窗口不停止后台任务，刷新可恢复查看。提交回复断连时先读取最新任务，不自动重发 POST；进度读取失败提供「重新读取进度」。批次清单及终态快照保存在本地 `listing_batches` 表，后续单件重试或查询不会改写历史结果。
6. 服务重启不自动续传。确认原队列进程已退出后，未提交项本地记为 `interrupted`，需重新选择确认；已进入提交或持有任务号的商品保留原记录供核对。队列进程仍存活、无权检查或 PID 复用时保留本地认领。

批量验收使用临时数据库、spec 和真实工作台/worker，仅替换 OSS 与 Seller API 网络出口：相关 49 项测试通过；桌面与 390px 手机验证选择、全选/反选、确认保护、进度读取恢复和刷新恢复。4 件隔离商品按顺序处理，最终为 2 件成功、1 件拒绝、1 件提交结果待确认，进度为 4/4（100%）；另一次明确确认的新批次模拟提交回复丢失，只发出 1 次 POST 后从本地恢复结果。设计独立复核结论为 ship；不对真实商品执行上传、导入或库存写入。

### 2026-11-19：3 件成功误报、平台列表仅见 2 件

- 用户实际执行后，批次 `4fd587f5297a4252b60927d96e3eceec` 将 #1/#2/#3 均计为 imported；商家后台截图只有 `ozp-1`、`ozp-3`。只读查询原任务 `6078544312` 查明：`ozp-2` 同时返回 `status=imported` 与 error 级 `description_category_has_no_description_type`；原实现先判断状态、忽略伴随错误，错误统计了第 3 件成功。
- 只读商品查询确认 `ozp-2` 已关联 2026-11-11 创建的餐具收纳盒（商品 ID `6948441051`，类目/类型 `17028714/594158428`），而本次已保存资料是鼓风机（`17039623/91617`）。平台状态为“未更新”，不是本次鼓风机成功建卡。不能为补足数量直接覆盖旧卡、迁类或盲目重发。
- 当时在公共 worker 修复了成功回执判断：先检查错误再判断 imported，错误码受限保存并显示中文诊断，回执中的旧商品 ID 仅留作排错。
- 回归以真实回执形状回放三商品串行批次，结果为 2 成功、1 失败，后续商品继续执行；另覆盖 warning 和缺少错误级别的回执，相关 53 项测试通过。本地批次已纠正为 2 成功/1 失败；#2 移除误标的成功 ID，将旧 ID 留在排错记录，原误报事件保留且标明纠正原因。本次排障仅查询原任务/商品和纠正本地误报，不重新上传、导入、迁类或修改库存。

### 2026-11-20：批量发布只显示通用 RuntimeError

- 用户点击批量发布后，`ozp-12` 的失败记录没有导入任务号，只保存了“发布未完成，尚未提交导入”。随后在数据库副本中运行同一批量链路，仅允许类目与货号只读查询，复现 `/v3/product/info/list` 返回 HTTP 403、错误码 7、`Api access disabled, please contact support`；未上传图片或提交导入。原发布未保留上游详情，不能据后续响应断言当时的全部原因。
- 公共 Seller API 出口现在生成受控 `OzonAPIError`，仅保留 HTTP 状态和整数错误码，不透传上游正文、请求头或凭据；发布记录保留该诊断。403/7 明确提示 API 访问已停用，需在卖家后台核对权限并联系 Ozon 支持。提交阶段的失败仍保守记为结果待确认，不因改善提示而放开重提。
- 批量回归覆盖真实形状的 403/7 与非 JSON 502，验证错误可操作、无上游私密正文、无图片上传和导入任务号；相关 23 项测试通过，隔离工作台确认提示可见，8080 已重启加载修复。未改真实凭据或历史失败记录；代码不能解除平台权限限制。

- 继续排查：旧凭据调用商品列表 `/v3/product/list`、角色列表 `/v1/roles`、原导入回执 `/v1/product/import/info` 也返回 403/7；curl 与 Python、显式代理与绕过显式代理的请求结果一致。后台 Client ID 与项目一致，配置密钥掩码匹配「自动化测试」，显示已激活，角色清单包含上述方法，且未设置允许网络限制；不能据此继续归因为缺少单个接口角色。
- 经用户明确授权，创建 `ozon-pipeline-20261120` 专用密钥，仅选择 `Product`、`Description Category`，保留旧密钥和 ERP。新密钥同样在 `/v1/roles`、`/v3/product/info/list` 返回 403/7，未获得恢复证据；账号级访问策略、风控或密钥生效异常仍需平台排查，不能直接断言具体原因。已安全替换本地 `.env` 并重启，启动时验证加载的是新密钥，本地状态接口 HTTP 200；没有上传或导入商品。专用密钥按平台默认有效至 2027-02-18；旧配置备份仅存于本机权限 0700 的临时目录，文件权限 0600，不将凭据写入文档或日志。

### 2026-11-20：生图无进度、图审标签与富内容消失

- 两件商品已生成各 9 张图并进入待审，但原生图队列只在整品结束后写结果，没有逐图进度，结果页也没有进度条。现由 `generate_slots` 的可选逐图回调将已处理/失败计数持久化到 `metrics_json.imaging_progress`，队列和商品状态接口返回真实阶段及总进度；页面顶部与卡头显示原生进度条，完成后更新图审计数。文案阶段明确显示尚未出图，刷新恢复已知计数，中断不假装仍在运行，100% 只表示本批处理结束。
- 标签、富内容和更多属性依赖当前类目定义；旧页面在读取成功前隐藏，且 `category_attributes` 吞掉了具体拒绝原因。本次实际查询厨房秤 `17028912/91418` 的属性接口和 `/v1/roles` 均返回 HTTP 403 / code 7。后台核对当前 `ozon-pipeline-20261120` 密钥已激活，Client ID 一致，拥有 `Product` 与 `Description Category`，授权清单包含类目属性、字典和导入方法；现有证据不能归因为少勾某个角色，平台拒绝原因仍需 Ozon 侧排查。
- 表单现显示“类目要求待核对/更多属性未能加载”，保留已保存的标签和富内容；在定义未知时禁用属性编辑、生成和入队，允许保存基础资料。重试恢复定义后启用本类目支持的功能，不将读取失败误标为不支持，不伪造定义或借用其他类目放行。受控错误保留 HTTP/错误码，不回显上游正文或凭据。
- 已用临时数据库、任务/图片副本及真实线程/表单验证进度递增、刷新恢复、部分图片失败、自动图审计数，以及属性拒绝/恢复与人工标题保留；仅替换模型、图片生成和类目定义网络出口，没有重生真实 #14/#15、没有上传或导入商品。相关图像/队列/编辑器回归通过；这不代表真实类目接口权限已恢复。
- 最终复核补充：开始新一轮重试时同步清除上一轮的 `imaging_error`；否则重试中断会被旧错误误标为失败终态并显示 100%。回归以真实重试入口处理到 4/9 后模拟进程退出，要求保留 44% 且显示中断，不将本轮算为失败结束；相关进度回归 24 项通过。


## 证据如何复核

**可直接核对的一手证据**：Ozon 官方公告 [666][666]、[660][660]、[89][89]；上面列出的认证只读 API 结果。[本店后台记录][form]是历史的单类目观察，不是平台规范。**二手证据**：[DragonSigh 英文正文镜像][guide] 与 [vispar-tech 的固定版本 OpenAPI 镜像][schema] 均非 Ozon 托管；官方文档深链用于定位，本次直连未取得完整 Swagger 正文。旧英文镜像还含已被 [666][666] 删除的 `images360`，故不据旧镜像规定当前图片上限。

[import]: https://docs.ozon.ru/api/seller/#operation/ProductAPI_ImportProductsV3
[tree]: https://docs.ozon.ru/api/seller/#operation/DescriptionCategoryAPI_GetTree
[attrs]: https://docs.ozon.ru/api/seller/#operation/DescriptionCategoryAPI_GetAttributes
[search]: https://docs.ozon.ru/api/seller/#operation/DescriptionCategoryAPI_SearchAttributeValues
[deps]: https://docs.ozon.ru/api/seller/#operation/DescriptionCategoryDependentAttributes
[info]: https://docs.ozon.ru/api/seller/#operation/ProductAPI_GetImportProductsInfo
[666]: https://t.me/OzonSellerAPI/666
[660]: https://t.me/OzonSellerAPI/660
[89]: https://t.me/OzonEnSellerAPI/89
[guide]: https://github.com/DragonSigh/ozon-seller-api-docs/blob/master/uploading-and-updating-products-1.md
[schema]: https://github.com/vispar-tech/ozon-seller-api-schema/blob/e22c5e9ee2a0d114a3396e16a5c1a0c2c593c4ea/schemas/ozon-seller-api-openapi.json
[sample]: ../../data/attr-cache/17039623_91617.json
[color-snapshot]: ../../data/attr-cache/values_17039623_91617_10096.json
[form]: ozon-seller-form-alignment.md
[store]: ozon-listing-api.md
[client]: ../../ozon_client.py
[edit]: ../../listing_edit.py
[worker]: ../../listing_worker.py
[ui]: ../../listing_form.py
[review]: ../../pipeline.py
[rich-schema]: https://st.ozone.ru/s3/artifact/schema.json
[rich-help]: https://global-help.ozon.com/products/upload/adding-content/rich-content/?__rr=1
[flash]: https://help.aliyun.com/zh/model-studio/qwen3-8-flash
[flash-json]: https://help.aliyun.com/zh/model-studio/qwen-structured-output
