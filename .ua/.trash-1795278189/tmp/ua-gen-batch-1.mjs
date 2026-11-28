import fs from 'fs';
const UA = '/Users/jiaoyumin/ozon-workflow/ozon-pipeline/.ua';
const batch = JSON.parse(fs.readFileSync(UA + '/tmp/ua-batch-1-data.json', 'utf8'));
const extract = JSON.parse(fs.readFileSync(UA + '/tmp/ua-file-extract-results-1.json', 'utf8'));

// ---------- per-file metadata (Chinese) ----------
const FILE_META = {
  'listing_edit.py': { summary: '上架编辑持久化模块，是审核台编辑器写入商品数据的唯一通道：校验编辑草稿、映射类目属性与富内容，并在事务中保存 spec 与审核记录。', tags: ['data-model', 'validation', 'persistence', 'ozon-api'], complexity: 'complex' },
  'listing_worker.py': { summary: 'approved → listed 的最小上架链路执行器：批量认领商品、构建 Ozon import item、上传图片到 OSS、提交发布并核对回执，含并发锁与批次状态管理。', tags: ['service', 'listing-publisher', 'concurrency', 'batch-processing', 'oss-upload'], complexity: 'complex', languageNotes: '使用 threading.Lock（_FLIGHT_LOCK）与数据库认领机制保证多 worker 并发安全；进程重启后由 _interrupt_batch 结算残留批次。' },
  'ozon_client.py': { summary: 'Ozon Seller API 薄封装：获取类目上架属性定义与字典属性值，带磁盘缓存、分页拉取与颜色字典核验逻辑。', tags: ['api-client', 'ozon-api', 'cache', 'pagination'], complexity: 'complex', languageNotes: '仅用标准库 urllib 发请求；颜色字典缓存以 _VERIFIED_COLOR_IDS 的 frozenset ID 区间拒绝被截断的缓存数据。' },
  'rich_content.py': { summary: 'Ozon Rich Content v0.3 富内容的构建与解析模块：生成确定性图文布局 JSON，并提供保存与导入共用的一致性校验。', tags: ['validation', 'serialization', 'rich-content', 'utility'], complexity: 'moderate', languageNotes: '对富内容 JSON 做白名单式结构校验，图片 URL 合法性检查借助 ipaddress/urlsplit 标准库。' },
  'tests/test_listing_batch.py': { summary: '批量上架核心测试：覆盖串行推进、并发冲突、all-or-nothing、失败与不确定态恢复、重启中断以及锁认领/释放等批次生命周期场景。', tags: ['test', 'batch-processing', 'concurrency'], complexity: 'complex' },
  'tests/test_listing_batch_http.py': { summary: '通过 HTTP 层验证批次接口的守卫逻辑（并发/重复请求防护），并确保进度查询不会触发重复 import。', tags: ['test', 'http', 'batch-processing'], complexity: 'moderate' },
  'tests/test_listing_edit.py': { summary: '编辑保存测试：字段校验（标题、重量）、原子写入与回滚、颜色与品牌字典默认值、包装自动填充优先级（1688 > seerfar > 手动）及富内容字段保留。', tags: ['test', 'validation', 'persistence'], complexity: 'complex' },
  'tests/test_listing_publish.py': { summary: '发布流程测试：确认后的发布仅上传一次并暴露任务结果，不确定任务只能查询不能重复提交。', tags: ['test', 'publishing', 'idempotency'], complexity: 'moderate' },
  'tests/test_listing_receipt_errors.py': { summary: '上架回执错误处理测试：回执含错误不算成功、仅显式 warning 可伴随成功、offer 冲突前置拦截、卖家权限失败不执行上传。', tags: ['test', 'error-handling', 'receipt-validation'], complexity: 'moderate' },
  'tests/test_listing_status.py': { summary: '上架状态持久化测试：排队商品的已保存记录仍可达、状态检索结合本地 offer 与平台标识、worker 进度在商品记录中重启后仍可读。', tags: ['test', 'state-management', 'persistence'], complexity: 'moderate' },
  'tests/test_listing_worker.py': { summary: 'build_item 单元测试：核心字段、尺寸 cm→mm 换算、必填品牌不编造且不被覆盖、首图为主图、富内容作为单一属性提交并保留简介。', tags: ['test', 'unit-test', 'data-model'], complexity: 'moderate' },
  'tests/test_ozon_client.py': { summary: 'Ozon API 封装测试：属性定义含可选与集合型、离线时不用过期要求、字典检索与列表请求区分、颜色值分页/按 ID 合并/缓存截断拒绝等边界。', tags: ['test', 'api-client', 'cache', 'pagination'], complexity: 'moderate' },
  'tests/test_review_attribute_failure.py': { summary: '审核台属性定义缺失场景测试：编辑器给出可操作的拒绝提示且无法审批，未知类目下功能区块保持可见但禁用。', tags: ['test', 'error-handling', 'review-ui'], complexity: 'simple' },
  'tests/test_review_copy_http.py': { summary: '文案生成 HTTP 错误处理测试：供应商错误时返回可操作的提示且不泄露内部细节。', tags: ['test', 'http', 'error-handling'], complexity: 'simple' },
  'tests/test_review_pricing.py': { summary: '价格计算 HTTP 测试：验证含可选折扣的价格接口返回。', tags: ['test', 'pricing', 'http'], complexity: 'simple' },
  'tests/test_review_rich_content.py': { summary: '审核台富内容端到端测试：非法富内容绝不持久化，生成—编辑—保存—清除—入队全流程，前置条件失败时不调用模型。', tags: ['test', 'rich-content', 'end-to-end'], complexity: 'moderate' },
};

// per-function/class summaries (Chinese), keyed by file then symbol
const SYM_META = {
  'listing_edit.py': {
    validate: ['校验编辑草稿的合法性（标题必填且限长、重量非负等），complete 模式下追加完整性检查，返回错误消息或 None。', ['validation', 'utility']],
    slot_images: ['从商品 metrics 中提取各图片槽位对应的本地文件路径，供上传流程使用。', ['utility', 'images']],
    listing_image_url: ['拼接商品槽位图片上传后的 OSS 公网访问 URL。', ['utility', 'oss-upload']],
    category_attributes: ['按 spec 元数据中的 categoryId 调用 Ozon API 拉取类目上架属性定义，供编辑器渲染表单。', ['ozon-api', 'service']],
    import_attributes: ['将编辑值映射为 Ozon import 接口所需的 attributes 结构，并处理类型/简介等特殊映射属性与富内容 JSON。', ['data-model', 'ozon-api', 'serialization']],
    save: ['编辑写入的唯一通道：以事务方式保存 spec 与属性值、更新 metrics、记录 pipeline 事件与图片审核记录，失败时整体回滚。', ['persistence', 'transaction', 'service']],
  },
  'listing_worker.py': {
    ListingConflict: ['表示上架并发冲突（同一商品正被其他流程处理）的异常类型，用于触发认领失败路径。', ['exception', 'concurrency']],
    publication_status: ['读取商品的上架发布状态记录（含批次关联与结果），供状态查询与续跑判断使用。', ['state-management', 'service']],
    publishable_ids: ['筛选当前处于 approved 状态且可进入上架流程的商品 ID 列表。', ['service', 'listing-publisher']],
    _claim: ['通过数据库行级认领（含持有者存活检测）获取商品的处理权，防止多 worker 并发操作同一商品。', ['concurrency', 'locking']],
    start_listing: ['单商品上架入口：认领商品后依次执行构建 item、上传图片与提交发布，并负责释放认领。', ['entry-point', 'listing-publisher']],
    _batch_active: ['判断批次任务是否仍在运行：检查工作线程/进程的存活状态与数据库中的批次标记。', ['concurrency', 'batch-processing']],
    _interrupt_batch: ['进程重启后的批次结算：将排队中的商品重置为可重新确认状态，避免任务悬挂。', ['batch-processing', 'recovery']],
    _batch_result: ['汇总批次内各商品的最终结果（成功/失败/不确定），用于生成批次状态报告。', ['batch-processing', 'reporting']],
    start_batch: ['批量上架主流程：按序认领并发布每个商品，处理冲突、失败与不确定态，支持 all-or-nothing 与失败续跑模式。', ['batch-processing', 'entry-point', 'concurrency']],
    batch_status: ['输出批次状态报告：进度、各商品结果与不确定任务的查询指引，纯只读操作。', ['reporting', 'service']],
    build_item: ['将审核通过的编辑数据构建为 Ozon import API 的 product item：尺寸换算为 mm、必填校验、品牌不编造、富内容作为单一属性。', ['data-model', 'ozon-api', 'listing-publisher']],
    upload_images: ['将各槽位图片上传到 OSS 并生成对应的公网 URL 列表。', ['oss-upload', 'images']],
    _listing_record: ['组装并更新商品在数据库中的上架记录字段（task_id、状态、错误信息等）。', ['persistence', 'state-management']],
    list_product: ['向 Ozon 提交单个商品的 import 请求并返回 task_id。', ['ozon-api', 'publishing']],
    _check_import: ['轮询 Ozon import/info 回执校验导入结果：区分成功、仅警告的成功与失败，含错误信息提取。', ['receipt-validation', 'ozon-api', 'error-handling']],
    _publish: ['单商品发布核心：预检已有 offer 冲突、上传图片、提交 import 并核对回执，失败或结果不明时进入不确定态。', ['publishing', 'listing-publisher', 'error-handling']],
  },
  'ozon_client.py': {
    OzonAPIError: ['Ozon Seller API 请求失败或响应异常时抛出的统一错误类型。', ['exception', 'error-handling']],
    _post: ['基于 urllib 的 POST 封装：附带 Client-Id/Api-Key 请求头，解析 JSON 响应并统一抛出 OzonAPIError。', ['api-client', 'utility']],
    parse_category_ids: ['从 spec 元数据解析 description_id 与 type_id 类目对，供属性查询使用。', ['utility', 'parsing']],
    get_attributes: ['拉取类目上架属性定义（含可选属性与集合型属性），优先使用 data/attr-cache 磁盘缓存。', ['ozon-api', 'cache', 'service']],
    _list_attr_values_all: ['分页拉取字典属性的全部候选值，聚合各页结果直到取完。', ['pagination', 'ozon-api']],
    _read_color_cache: ['读取并校验本地颜色字典缓存：对照已核验的 ID 区间拒绝被截断或不完整的缓存数据。', ['cache', 'validation']],
    get_attr_values: ['获取字典属性候选值：支持中文/俄文大小写不敏感检索，并按 ID 合并颜色字典缓存。', ['ozon-api', 'cache', 'service']],
  },
  'rich_content.py': {
    build: ['由图文 section 列表与图片 URL 构建 Ozon Rich Content v0.3 的 JSON 结构，采用确定性的布局生成。', ['rich-content', 'serialization']],
    parse: ['解析并校验富内容 JSON：内容必须覆盖 introduction、图片 URL 必须合法、禁止未知字段等基础一致性检查。', ['validation', 'rich-content', 'parsing']],
  },
  'tests/test_listing_batch.py': {
    isolated_worker_memory: ['pytest fixture：为 worker 测试提供隔离的内存环境。', ['test', 'fixture']],
    _approved: ['构造已审核通过的商品数据的辅助函数。', ['test', 'helper']],
    _double: ['创建两个待上架商品并返回其关键信息的辅助函数。', ['test', 'helper']],
    _StubThread: ['可控的线程替身类，用于模拟线程启动失败等异常场景。', ['test', 'test-double']],
    test_serial_order_progress_and_batch_association: ['验证串行上架按顺序推进，且商品与批次正确关联记录。', ['test', 'batch-processing']],
    test_conflicts_with_single_api_cli_and_second_batch: ['验证单商品 API/CLI 调用与第二批次并发时被冲突机制拒绝。', ['test', 'concurrency']],
    test_all_or_nothing_ineligible_or_missing: ['验证 all-or-nothing 模式下存在不合格或缺失商品时整批拒绝发布。', ['test', 'batch-processing']],
    test_continue_after_failure_and_uncertain: ['验证批次中某商品失败或不确定后，剩余商品仍可继续处理。', ['test', 'error-handling']],
    test_history_frozen_after_product_retry: ['验证商品重试后其历史记录保持冻结、不被后续操作改写。', ['test', 'state-management']],
    test_status_readonly_and_absent_table: ['验证批次状态查询是只读操作，且状态表缺失时不抛错。', ['test', 'reporting']],
    test_restart_interrupts_queued_and_allows_reconfirm: ['验证 worker 重启后排队的任务被中断标记，商品可重新确认后再上架。', ['test', 'recovery']],
    test_restart_midsubmit_stays_blocked: ['验证提交中途重启后商品保持阻塞状态，防止重复提交。', ['test', 'recovery']],
    test_foreign_live_owner_blocks_release: ['验证持有者仍存活时，其他进程不能释放其认领锁。', ['test', 'locking']],
    test_foreign_dead_owner_settles: ['验证持有者已死亡时，接管方可以结算并释放其认领锁。', ['test', 'locking']],
    test_invalid_input_rejected: ['验证批次命令对非法输入参数直接拒绝。', ['test', 'validation']],
    test_dedup_preserves_order: ['验证商品去重时保持原始提交顺序。', ['test', 'batch-processing']],
    test_thread_start_failure_releases_and_recovers: ['验证工作线程启动失败时释放认领，且后续可恢复正常运行。', ['test', 'concurrency']],
  },
  'tests/test_listing_batch_http.py': {
    test_batch_http_guards_and_progress_do_not_duplicate_import: ['通过 HTTP 接口验证批次守卫逻辑（并发/重复请求防护），并确认进度查询不会触发重复的 import 提交。', ['test', 'http', 'batch-processing']],
  },
  'tests/test_listing_edit.py': {
    env: ['pytest fixture：搭建隔离的编辑器测试环境（临时 spec、类目属性缓存、pipeline 数据库等）。', ['test', 'fixture']],
    _edits: ['构造标准编辑草稿的辅助函数。', ['test', 'helper']],
    test_save_writes_spec_and_clears_need_confirm: ['验证 save 正确写入 spec 数据并清除 need_confirm 标记。', ['test', 'persistence']],
    test_title_required: ['验证商品标题为必填字段，缺失时拒绝保存。', ['test', 'validation']],
    test_title_too_long: ['验证超长标题被校验拒绝。', ['test', 'validation']],
    test_negative_weight_rejected: ['验证负数重量值被校验拒绝。', ['test', 'validation']],
    test_last_edit_is_queued_once_and_consumed_by_worker: ['验证最后一条编辑只入队一次，且被 worker 正确消费处理，不产生重复队列项。', ['test', 'queueing']],
    test_malformed_draft_not_saved: ['验证格式错误的草稿不会被持久化保存。', ['test', 'validation']],
    test_incomplete_approval_leaves_no_partial_write: ['验证审批数据不完整时不产生部分写入，保证保存的原子性。', ['test', 'transaction']],
    test_spec_replace_failure_rolls_back_approval: ['验证 spec 替换失败时审批状态被回滚，保持数据一致。', ['test', 'transaction']],
    test_color_dropdown_shows_chinese_and_saves_official_value: ['验证颜色下拉框展示中文标签，而保存时写入 Ozon 官方字典值。', ['test', 'dictionary-attributes']],
    test_brand_defaults_from_dictionary_and_preserves_manual_selection: ['验证品牌默认值来自字典建议，且用户手动选择优先保留不被覆盖。', ['test', 'dictionary-attributes']],
    test_package_autofill_1688_priority_seerfar_fallback_manual_wins: ['验证包装信息自动填充优先级：1688 货源数据优先，seerfar 兜底，手动填写最高。', ['test', 'autofill']],
    test_form_keeps_description_tags_rich_fields: ['验证编辑表单保留简介、标签与富内容等字段不被丢失。', ['test', 'persistence']],
  },
  'tests/test_listing_publish.py': {
    test_confirmed_publish_uploads_once_and_exposes_task_result: ['验证确认后的发布流程只执行一次图片上传与提交，并将任务结果暴露给查询接口。', ['test', 'publishing', 'idempotency']],
    test_uncertain_task_can_only_be_queried_not_resubmitted: ['验证结果不确定的任务只能被查询确认，不允许重复提交。', ['test', 'idempotency', 'error-handling']],
  },
  'tests/test_listing_receipt_errors.py': {
    test_batch_imported_with_error_is_not_a_third_success: ['验证 import 回执中包含错误时不会被误判为第三种成功状态。', ['test', 'receipt-validation']],
    test_only_explicit_warnings_can_accompany_success: ['验证只有显式的 warning 才允许与成功状态并存，其他异常一律判失败。', ['test', 'receipt-validation']],
    test_existing_offer_is_blocked_before_upload_or_update: ['验证已存在的 offer 冲突在上传图片或更新之前就被前置拦截。', ['test', 'error-handling']],
    test_batch_reports_seller_access_failure_without_upload: ['验证卖家权限校验失败时批次直接报告错误，不执行任何上传动作。', ['test', 'error-handling']],
  },
  'tests/test_listing_status.py': {
    test_queued_product_keeps_reachable_saved_record: ['验证排队中的商品其已保存的编辑记录仍然可访问、不丢失。', ['test', 'state-management']],
    test_product_status_search_uses_local_offer_and_platform_identifiers: ['验证商品状态检索同时使用本地 offer_id 与平台侧标识进行匹配。', ['test', 'state-management']],
    test_worker_progress_survives_in_product_record: ['验证 worker 的处理进度持久化在商品记录中，重启后仍可读取恢复。', ['test', 'persistence']],
  },
  'tests/test_listing_worker.py': {
    test_build_item_core_fields: ['验证 build_item 生成的核心字段（名称、价格、类目等）正确。', ['test', 'unit-test']],
    test_dimensions_cm_to_mm_and_weight: ['验证尺寸从 cm 到 mm 的单位换算与重量字段处理。', ['test', 'unit-test']],
    test_required_brand_never_invented: ['验证必填品牌缺失时不会凭空编造默认值。', ['test', 'validation']],
    test_existing_brand_not_overwritten: ['验证已存在的品牌值不会被自动填充覆盖。', ['test', 'validation']],
    test_first_image_is_primary: ['验证第一张槽位图片被设置为主图。', ['test', 'unit-test']],
    test_missing_required_raises: ['验证缺少必填字段时 build_item 抛出异常。', ['test', 'validation']],
    test_no_stale_projected_attributes_or_strikethrough: ['验证不产生过期的投影属性或划线价残留数据。', ['test', 'regression']],
    test_rich_json_is_one_attribute_and_keeps_introduction: ['验证富内容 JSON 以单一属性提交，且 introduction 文案得以保留。', ['test', 'rich-content']],
  },
  'tests/test_ozon_client.py': {
    isolated_cache: ['pytest fixture：提供隔离的属性缓存目录。', ['test', 'fixture']],
    test_get_attributes_includes_optional_and_collection: ['验证属性定义结果包含可选属性与集合型属性。', ['test', 'api-client']],
    test_expired_requirements_not_used_if_offline: ['验证离线环境下不会使用已过期的必填属性要求数据。', ['test', 'cache']],
    test_dictionary_search_and_list_use_distinct_requests: ['验证字典值检索与全量列表使用相互独立的 API 请求路径。', ['test', 'api-client']],
    _paged_post: ['模拟分页式 POST 响应序列的辅助函数。', ['test', 'helper']],
    test_color_values_join_by_id_not_position: ['验证颜色候选值按属性 ID 合并，而非依赖数组位置对齐。', ['test', 'regression']],
    test_color_values_pagination_keeps_tail_beyond_50: ['验证颜色值分页拉取保留第 50 条之后的尾部数据。', ['test', 'pagination']],
    test_color_query_single_chinese_char: ['验证使用单个汉字检索颜色字典正常工作。', ['test', 'i18n']],
    test_color_query_russian_case_insensitive: ['验证俄文颜色名检索大小写不敏感。', ['test', 'i18n']],
    test_color_values_stop_when_page_stuck: ['验证分页拉取遇到重复页（卡住）时能及时终止。', ['test', 'pagination']],
    test_color_values_reject_incomplete_disk_cache_when_api_disabled: ['验证 API 禁用时拒绝不完整的磁盘缓存，不返回被截断的数据。', ['test', 'cache']],
    test_verified_color_dictionary_rejects_truncation: ['验证已核验的颜色字典缓存被截断时会被拒绝使用。', ['test', 'cache']],
  },
  'tests/test_review_attribute_failure.py': {
    test_editor_denial_is_actionable_and_cannot_approve_without_definitions: ['验证类目属性定义缺失时编辑器返回可操作的拒绝提示，且无法执行审批。', ['test', 'error-handling']],
    test_unknown_category_support_keeps_feature_sections_visible_but_disabled: ['验证未知类目场景下各功能区块保持可见但处于禁用状态。', ['test', 'review-ui']],
  },
  'tests/test_review_copy_http.py': {
    test_copy_provider_error_is_actionable_without_leaking: ['验证文案生成供应商报错时，HTTP 响应给出可操作的提示且不泄露内部实现细节。', ['test', 'http', 'error-handling']],
  },
  'tests/test_review_pricing.py': {
    test_price_with_optional_discount_over_http: ['通过 HTTP 接口验证含可选折扣的价格计算返回正确结果。', ['test', 'pricing', 'http']],
  },
  'tests/test_review_rich_content.py': {
    test_invalid_rich_content_never_persists: ['验证非法的富内容数据永远不会被持久化保存。', ['test', 'rich-content', 'validation']],
    test_rich_generation_edit_save_clear_and_queue: ['端到端验证富内容的生成、编辑、保存、清除与入队完整流程。', ['test', 'rich-content', 'end-to-end']],
    test_rich_prerequisite_failure_makes_no_model_call: ['验证前置条件（如图片）不满足时不调用生成模型。', ['test', 'rich-content']],
  },
};

// ---------- build nodes ----------
const nodes = [];
const byPath = Object.fromEntries(extract.results.map(r => [r.path, r]));
const lines = f => f.endLine - f.startLine + 1;
const subComplexity = n => (n >= 60 ? 'complex' : n >= 20 ? 'moderate' : 'simple');

for (const file of batch.files) {
  const meta = FILE_META[file.path];
  nodes.push({
    id: `file:${file.path}`, type: 'file', name: file.path.split('/').pop(), filePath: file.path,
    summary: meta.summary, tags: meta.tags, complexity: meta.complexity,
    ...(meta.languageNotes ? { languageNotes: meta.languageNotes } : {}),
  });
  const r = byPath[file.path];
  if (!r) throw new Error('no extraction result for ' + file.path);
  for (const fn of (r.functions || [])) {
    const isPrivate = fn.name.startsWith('_');
    if (isPrivate && lines(fn) < 10) continue; // significance filter: private + short
    if (lines(fn) < 3) continue;               // skip trivial one-liners
    const m = (SYM_META[file.path] || {})[fn.name];
    if (!m) throw new Error('missing SYM_META for ' + file.path + ':' + fn.name);
    nodes.push({
      id: `function:${file.path}:${fn.name}`, type: 'function', name: fn.name, filePath: file.path,
      lineRange: [fn.startLine, fn.endLine], summary: m[0], tags: m[1],
      complexity: subComplexity(lines(fn)),
    });
  }
  for (const cl of (r.classes || [])) {
    const m = (SYM_META[file.path] || {})[cl.name];
    if (!m) throw new Error('missing SYM_META for class ' + file.path + ':' + cl.name);
    nodes.push({
      id: `class:${file.path}:${cl.name}`, type: 'class', name: cl.name, filePath: file.path,
      lineRange: [cl.startLine, cl.endLine], summary: m[0], tags: m[1],
      complexity: subComplexity(lines(cl)),
    });
  }
}

// ---------- build edges ----------
const edges = [];
const add = (source, target, type, weight) => edges.push({ source, target, type, direction: 'forward', weight });
const nodeIds = new Set(nodes.map(n => n.id));

// contains + exports (Python public top-level symbols are importable = exported)
for (const n of nodes) {
  if (n.type === 'function' || n.type === 'class') {
    add(`file:${n.filePath}`, n.id, 'contains', 1.0);
    if (!n.name.startsWith('_')) add(`file:${n.filePath}`, n.id, 'exports', 0.8);
  }
}

// imports: 1:1 from batchImportData
let importExpected = 0;
for (const [file, targets] of Object.entries(batch.batchImportData)) {
  importExpected += targets.length;
  for (const t of targets) add(`file:${file}`, `file:${t}`, 'imports', 0.7);
}

// tested_by: production -> test (one per production file each test imports)
const importTargetsByFile = batch.batchImportData;
for (const f of batch.files) {
  if (!f.path.startsWith('tests/')) continue;
  const prods = (importTargetsByFile[f.path] || []).filter(t => !t.startsWith('tests/'));
  for (const p of prods) add(`file:${p}`, `file:${f.path}`, 'tested_by', 0.5);
}

// calls: high-confidence cross-file function calls, grounded in grep of call sites
const CALLS = [
  ['function:listing_edit.py:category_attributes', 'function:ozon_client.py:parse_category_ids'],
  ['function:listing_edit.py:category_attributes', 'function:ozon_client.py:get_attributes'],
  ['function:listing_edit.py:import_attributes', 'function:rich_content.py:parse'],
  ['function:listing_edit.py:save', 'function:rich_content.py:parse'],
  ['function:listing_edit.py:save', 'function:pipeline.py:conn'],
  ['function:listing_edit.py:save', 'function:pipeline.py:now'],
  ['function:listing_edit.py:save', 'function:pipeline.py:_event'],
  ['function:listing_edit.py:save', 'function:pipeline.py:record_review'],
  ['function:listing_worker.py:build_item', 'function:listing_edit.py:validate'],
  ['function:listing_worker.py:build_item', 'function:listing_edit.py:import_attributes'],
  ['function:listing_worker.py:build_item', 'function:ozon_client.py:parse_category_ids'],
  ['function:listing_worker.py:upload_images', 'function:listing_edit.py:slot_images'],
  ['function:listing_worker.py:upload_images', 'function:listing_edit.py:listing_image_url'],
  ['function:listing_worker.py:_check_import', 'function:ozon_client.py:_post'],
  ['function:listing_worker.py:_publish', 'function:listing_edit.py:category_attributes'],
  ['function:listing_worker.py:_publish', 'function:listing_edit.py:slot_images'],
  ['function:listing_worker.py:_publish', 'function:ozon_client.py:_post'],
];
for (const [s, t] of CALLS) add(s, t, 'calls', 0.8);

// ---------- self-validation ----------
if (edges.filter(e => e.type === 'imports').length !== importExpected)
  throw new Error(`imports edge count mismatch: expected ${importExpected}`);
const knownFileTargets = new Set(Object.values(batch.batchImportData).flat());
const neighborSymbols = {}; // path -> Set(symbols) from neighborMap
for (const list of Object.values(batch.neighborMap || {}))
  for (const nb of list) (neighborSymbols[nb.path] ??= new Set(Object.keys(nb.symbols || {}))).forEach?.call;
for (const list of Object.values(batch.neighborMap || {}))
  for (const nb of list) { const s = neighborSymbols[nb.path]; for (const sym of (nb.symbols || [])) s.add(sym); }
for (const e of edges) {
  if (e.source === e.target) throw new Error('self edge ' + e.source);
  for (const ep of [e.source, e.target]) {
    if (nodeIds.has(ep)) continue;
    const m = ep.match(/^(file|function|class):([^:]+)(?::(.+))?$/);
    if (!m) throw new Error('unparseable edge endpoint ' + ep);
    const [, kind, path, sym] = m;
    if (kind === 'file') {
      if (!knownFileTargets.has(path)) throw new Error('edge endpoint not in batchImportData: ' + ep);
    } else {
      if (!(neighborSymbols[path] && neighborSymbols[path].has(sym))) throw new Error('cross-batch symbol not in neighborMap: ' + ep);
    }
  }
}

// ---------- partition & write ----------
const N = batch.files.length;
const parts = Math.ceil(Math.max(nodes.length / 60, edges.length / 120));
const chunk = Math.ceil(N / parts);
const sorted = batch.files.map(f => f.path).sort();
const partOf = {};
sorted.forEach((p, i) => { partOf[p] = Math.floor(i / chunk) + 1; });
const partNodes = Array.from({ length: parts }, () => []);
for (const n of nodes) partNodes[partOf[n.filePath] - 1].push(n);
const partEdges = Array.from({ length: parts }, () => []);
for (const e of edges) {
  const srcPath = e.source.split(':')[1];
  const idx = partOf[srcPath] ? partOf[srcPath] - 1 : partOf[e.target.split(':')[1]] - 1;
  partEdges[idx].push(e);
}
const counts = [];
for (let k = 0; k < parts; k++) {
  const out = { nodes: partNodes[k], edges: partEdges[k] };
  const fp = `${UA}/intermediate/batch-1${parts > 1 ? `-part-${k + 1}` : ''}.json`;
  JSON.parse(JSON.stringify(out)); // serializability check
  fs.writeFileSync(fp, JSON.stringify(out, null, 2));
  counts.push(`${fp}: ${out.nodes.length} nodes, ${out.edges.length} edges`);
}
console.log('TOTAL nodes:', nodes.length, 'edges:', edges.length, 'parts:', parts);
console.log(counts.join('\n'));
console.log('imports edges:', edges.filter(e => e.type === 'imports').length, '/ expected', importExpected);
console.log('edge types:', JSON.stringify(edges.reduce((a, e) => (a[e.type] = (a[e.type] || 0) + 1, a), {})));
