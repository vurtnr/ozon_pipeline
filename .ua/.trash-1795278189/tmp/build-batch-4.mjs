import fs from "fs";

const OUT_DIR = ".ua/intermediate";
const neighborMap = JSON.parse(fs.readFileSync(".ua/tmp/ua-batch-4-data.json", "utf8")).neighborMap || {};
const W = { imports: 0.7, contains: 1.0, calls: 0.8, tested_by: 0.5 };

// ---- file-level nodes ----
const files = {
  "listing_form.py": {
    type: "file", summary: "图审工作台内的 Ozon 上架表单渲染模块：render() 生成含俄语标题、简介、主题标签、富内容与包装尺寸/重量等字段的 HTML 表单，类目属性与字典项由前端异步加载。",
    tags: ["view", "form", "html-rendering", "listing"], complexity: "complex",
    languageNotes: "纯视图模块：以 f-string 拼 HTML，类目属性经 data-attrs 以 JSON 内嵌给前端 JS 使用。" },
  "listing_view.py": {
    type: "file", summary: "商品上架工作台展示层：把商品状态与发布记录映射为用户可读的中文状态/提示，渲染商品列表页与单品已保存资料页。",
    tags: ["view", "listing", "status-mapping", "html-rendering"], complexity: "complex" },
  "pricing.py": {
    type: "file", summary: "Ozon 跨境定价计算器（毛子ERP 公式）：物流费按重量计费、售价按 (成本+国内运费+物流费)/(1−各费率) 反推，佣金按售价₽三档迭代收敛，输出划线价与逐项费用明细；费率库存于 data/ 下的 JSON 文件。",
    tags: ["pricing", "calculator", "commission-tiers", "logistics", "utility"], complexity: "moderate",
    languageNotes: "佣金按售价₽三档（≤1500/≤5000/>5000），低档起算、跨档重算至收敛；本店币种为 CNY。" },
  "review_server.py": {
    type: "file", summary: "本地人工审核服务器（Ozon 运营助手总入口）：以 stdlib http.server 零依赖实现 Web UI，以 pipeline.db 为唯一事实源，提供选品表单、流水线看板、图审工作台、商品列表与上架队列等页面及配套 JSON API；内置尺寸图/套装卡人工确认、单图重生与图片灯箱。",
    tags: ["entry-point", "http-server", "web-ui", "review-workflow", "api-handler"], complexity: "complex",
    languageNotes: "仅用 Python 标准库（ThreadingHTTPServer + 正则路由）实现多线程 Web 服务；HTML/CSS/JS 以 f-string 内嵌，依赖 17 个本地模块完成业务分发。" },
  "run_view.py": {
    type: "file", summary: "选品任务结果页的中文只读渲染：把选品评分、图搜找货、货源 offer、一致性与生图进度等内部数据转成普通运营可理解的业务信息（失败原因中文化、真实进度计数），内部字段与原始响应不进页面。",
    tags: ["view", "html-rendering", "selection", "i18n-zh"], complexity: "complex",
    languageNotes: "通过 FLAG_LABELS/ISSUE_MESSAGES 等常量表把内部错误码映射为中文文案，实现信息不泄漏的展示契约。" },
  "selection_view.py": {
    type: "file", summary: "面向普通运营用户的简化中文选品页视图：/select 简单表单、热销榜单页（前端筛选、类目列、图片灯箱与人工确认入口）、选品记录列表与执行日志的渲染。",
    tags: ["view", "form", "selection", "html-rendering"], complexity: "complex" },
  "tests/test_pricing.py": {
    type: "file", summary: "pricing 定价计算器的单元测试：毛子ERP 实测案例对拍到分、佣金档自动迭代与人工指定、物流尺寸档阈值以及无效类目/负分母等异常路径，另覆盖编辑器属性白名单与佣金下拉真实费率。",
    tags: ["test", "pytest", "pricing"], complexity: "moderate" },
  "tests/test_run_view.py": {
    type: "file", summary: "run_view 选品结果页的渲染与 HTTP 契约测试（30+ 用例）：中文业务信息展示、内部字段不泄漏、货源选择守卫与价格复核、批量生图队列串行隔离、进度可见性、metrics 损坏容错等。",
    tags: ["test", "pytest", "http-contract", "selection"], complexity: "complex" },
  "tests/test_selection_observability.py": {
    type: "file", summary: "选品阶段可观测性的契约测试：状态时间线与找货错误信息对用户安全（不泄漏内部细节）、无日志遗留任务回退公开状态、history/log 路由与结果页互链。",
    tags: ["test", "pytest", "observability", "http-contract"], complexity: "moderate" },
  "tests/test_selection_web.py": {
    type: "file", summary: "中文选品页与 HTTP 接口的契约测试（26 用例）：/select 表单与中文进度、用户错误映射不泄漏内部细节、热榜页筛选/灯箱/转义、批准与批量生图端点守卫、单图重生的状态校验与路径穿越拒绝。",
    tags: ["test", "pytest", "http-contract", "selection"], complexity: "complex" },
};

// ---- function/class nodes: [file, kind, name, start, end, summary, tags, complexity] ----
const F = [
  ["listing_form.py", "function", "render", 6, 98, "生成整个上架表单 HTML（POST /edit）：标题/简介/标签/富内容编辑区、包装尺寸与重量必填项、含包装与定价字段，并附 AI 文案生成工具按钮；编辑过的值优先于 spec 与 package 默认值。", ["form", "html-rendering", "listing"], "complex"],
  ["listing_view.py", "function", "status", 16, 36, "把商品记录与 metrics 中的 listing 阶段归类为 failed/approved/processing/listed 等展示桶，并给出对应中文标签与用户提示文案。", ["status-mapping", "listing"], "moderate"],
  ["listing_view.py", "function", "render_products", 39, 119, "渲染商品列表页：按关键词（ID/标题/查询词/平台 ID）与状态桶全量过滤，为每件商品生成中文状态标签与批量上架操作入口。", ["listing", "html-rendering", "filter"], "complex"],
  ["listing_view.py", "function", "render_saved", 122, 197, "渲染单品已保存资料页：展示类目属性定义、已保存的编辑值、8-slot 图片与发布记录状态（发布任务回执）。", ["listing", "html-rendering", "detail-view"], "complex"],
  ["pricing.py", "function", "logistics_class", 26, 31, "按采购价（CNY 货值）划分物流尺寸档：≤135 为 extra_small、≤400 为 small、其余为 premium_small。", ["pricing", "logistics"], "simple"],
  ["pricing.py", "function", "commission_tiers", 38, 43, "从佣金库按类目 ID 返回 {1:低档,2:中档,3:高档} 佣金率；未命中抛 KeyError，提示需在界面人工选类目。", ["pricing", "commission-tiers", "data-files"], "simple"],
  ["pricing.py", "function", "shipping_options", 46, 52, "按尺寸档与包裹重量计算本地费率库中所有物流方案的运费，按运费升序返回。", ["logistics", "pricing"], "simple"],
  ["pricing.py", "function", "calc", 59, 114, "核心定价计算：低佣金档起算，售价₽跨档则用新档重算至收敛（人工指定档时跳过迭代），校验费率合计后输出 ¥/₽ 售价、划线价与佣金/物流/利润等逐项明细。", ["pricing", "iteration", "calculator"], "complex"],
  ["review_server.py", "function", "_run_batch", 258, 269, "批量生图线程体：对选中商品逐个调用 imaging_queue.imagine_product 入队并收集每件的错误信息。", ["imaging", "batch"], "simple"],
  ["review_server.py", "function", "topbar", 276, 295, "查询 pipeline.db 生成顶栏保险丝指标：今日上架数、待审图数、审图决策统计等。", ["dashboard", "metrics"], "moderate"],
  ["review_server.py", "function", "page", 298, 438, "页面骨架：拼装顶栏、四 tab 导航、页面主体与全局 CSS/JS，包含灯箱、尺寸图/套装卡/单图重生弹层及决策流程脚本。", ["html-rendering", "layout", "web-ui"], "complex"],
  ["review_server.py", "function", "mini", 441, 452, "渲染看板列内的商品小卡片，附货源与审图阶段的摘要文字。", ["dashboard", "html-rendering"], "simple"],
  ["review_server.py", "function", "board", 455, 477, "流水线看板页：把全部商品按状态分列展示（选品→审图全过程，只读）。", ["dashboard", "pipeline", "html-rendering"], "moderate"],
  ["review_server.py", "function", "_spec", 480, 490, "读取商品 spec JSON 文件并容错返回 dict（缺失或损坏时返回空对象）。", ["serialization", "utility"], "simple"],
  ["review_server.py", "function", "_slots", 493, 546, "生成图审详情的 8/9-slot 图片网格 HTML：含 slot 徽标、缺失占位、放大入口与单图重生按钮。", ["html-rendering", "imaging"], "complex"],
  ["review_server.py", "function", "_compose_measurements", 549, 560, "从 spec、人工输入与货源数据拼装包装尺寸/重量的展示值。", ["utility", "measurements"], "simple"],
  ["review_server.py", "function", "_overlay_text_problems", 563, 572, "检查生成图上文字叠层的已知问题并生成提示标记。", ["validation", "imaging"], "simple"],
  ["review_server.py", "function", "gen_slot7", 575, 632, "处理 POST /slot7：校验人工输入的真实包装尺寸（长宽高/容量），写入 spec 后触发尺寸图（slot7）生成。", ["route-handler", "imaging", "human-in-loop"], "complex"],
  ["review_server.py", "function", "gen_slot9", 635, 681, "处理 POST /kit9：校验人工确认的套装物品清单（俄语、逐行），写入 spec 后生成套装组合卡（slot9）。", ["route-handler", "imaging", "human-in-loop"], "complex"],
  ["review_server.py", "function", "regen_slot", 684, 743, "处理 POST /api/slot-regen：单图重生——校验商品状态与 slot 编号、防路径穿越，附加提示词持久化进 spec 后调用 image_worker 只重生该图。", ["route-handler", "imaging", "validation"], "complex"],
  ["review_server.py", "function", "review", 746, 880, "图审工作台主页面：左侧待审队列 + 右侧详情（slot 网格、决策 kv、佣金选项与上架表单、通过/打回/毙品三动作及死因弹层）。", ["review-workflow", "html-rendering", "web-ui"], "complex"],
  ["review_server.py", "function", "trace", 883, 910, "单品 trace 页：events 时间线、reviews 历史、已保存资料页与发布任务回执状态。", ["observability", "html-rendering"], "moderate"],
  ["review_server.py", "function", "products", 913, 917, "商品查询页处理器：按关键词与状态渲染商品列表并附可发布集合。", ["route-handler", "listing"], "simple"],
  ["review_server.py", "function", "_package_defaults", 938, 964, "从选品货源记录推导包装重量/尺寸默认值（1688→seerfar→人工优先级），供上架表单自动填入。", ["packaging", "defaults"], "moderate"],
  ["review_server.py", "function", "_commission_options", 966, 977, "按类目读取真实佣金三档费率，生成上架表单的佣金档下拉选项（含自动档）。", ["pricing", "form"], "simple"],
  ["review_server.py", "function", "editor_data", 996, 1015, "/api/editor-data：返回编辑器所需 JSON——类目属性定义（固定白名单）、当前编辑值与商品图集。", ["api-handler", "editor"], "moderate"],
  ["review_server.py", "function", "attr_values", 1018, 1028, "/api/attr-values：类目字典属性值的异步搜索接口（前端下拉联想）。", ["api-handler", "dictionary"], "simple"],
  ["review_server.py", "function", "copy_suggestion", 1031, 1090, "/api/copy-suggestion：按 kind（标题/简介/标签/富内容）调用内容代理生成俄语文案建议，校验类目属性白名单后返回预览。", ["api-handler", "content-generation"], "complex"],
  ["review_server.py", "function", "shipping", 1093, 1095, "/api/shipping：按采购价与包裹重量返回物流尺寸档与可用方案。", ["api-handler", "logistics"], "simple"],
  ["review_server.py", "function", "api_price", 1098, 1115, "/api/price：调用定价计算器返回 ¥/₽ 售价、划线价与逐项费用建议。", ["api-handler", "pricing"], "moderate"],
  ["review_server.py", "function", "api_edit", 1118, 1140, "POST /edit 处理器：保存上架编辑；intent=approve 时经校验后把商品转入待上架队列。", ["route-handler", "listing", "validation"], "moderate"],
  ["review_server.py", "function", "run_detail", 1143, 1148, "选品任务详情页处理器：按 run_id 渲染任务结果页。", ["route-handler", "selection"], "simple"],
  ["review_server.py", "class", "Handler", 1151, 1629, "BaseHTTPRequestHandler 子类：do_GET/do_POST 用正则路由分发全部页面与 JSON API（选品启动/确认、图搜、批量生图、上架队列与批量进度等），_send/_redirect 统一响应，log_message 静默访问日志。", ["http-server", "routing", "api-handler"], "complex"],
  ["run_view.py", "function", "_offer", 115, 166, "渲染单个货源 offer 卡：缩略图、价格、标题与选择单选框；被排除或信息不全的 offer 有明确展示。", ["html-rendering", "sourcing"], "complex"],
  ["run_view.py", "function", "_selection", 180, 212, "渲染选品结论卡：六维评分构成、业务证据标签与失败原因的中文说明。", ["html-rendering", "selection"], "complex"],
  ["run_view.py", "function", "_research", 215, 244, "渲染图搜找货区块：搜索状态、结果摘要与重新图搜控件。", ["html-rendering", "sourcing"], "complex"],
  ["run_view.py", "function", "_sourcing", 247, 297, "渲染找货匹配结果：对相似度不足、非单件起订、价格缺失等逐项给出中文失败原因，并展示供应商信息。", ["html-rendering", "sourcing", "i18n-zh"], "complex"],
  ["run_view.py", "function", "_stage", 300, 323, "渲染商品阶段徽标与说明：把 pipeline 状态映射为中文阶段名与提示。", ["status-mapping", "i18n-zh"], "moderate"],
  ["run_view.py", "function", "_candidate_card", 332, 368, "渲染候选商品卡：缩略图、标题、评分与阶段信息。", ["html-rendering", "selection"], "complex"],
  ["run_view.py", "function", "_run_stage", 377, 408, "单品阶段条：区分生图停等/失败/进行中，展示真实进度计数（不用假百分比）、重试生图与去审图入口。", ["imaging", "html-rendering"], "complex"],
  ["run_view.py", "function", "render_run", 610, 656, "主入口：从 pipeline.db 读取商品与 metrics，结合选品任务工件拼装整个选品任务结果页（含批量操作栏与原生进度条）。", ["entry-point", "html-rendering", "selection"], "complex"],
  ["selection_view.py", "function", "render", 245, 269, "渲染 /select 简单中文选品表单页（面向普通运营用户的引导文案与字段）。", ["form", "html-rendering"], "moderate"],
  ["selection_view.py", "function", "render_hot_page", 272, 308, "渲染热销榜单页：前端筛选、类目列、图片灯箱与人工挑选确认入口。", ["selection", "html-rendering"], "complex"],
  ["selection_view.py", "function", "render_runs", 311, 328, "渲染选品记录列表：展示各次任务的状态并链接到对应页面。", ["html-rendering", "selection"], "moderate"],
  ["selection_view.py", "function", "render_log", 331, 348, "渲染选品执行日志页，以用户可读的中文展示执行过程。", ["observability", "html-rendering"], "moderate"],
  ["tests/test_pricing.py", "function", "test_maozi_reference_case", 12, 27, "毛子ERP 实测案例对拍：收纳类 12% 佣金档、GUOO express 物流下售价/划线价精确到分。", ["test", "pricing"], "simple"],
  ["tests/test_pricing.py", "function", "test_editor_attrs_whitelist", 64, 79, "验证编辑器属性区按固定白名单（必填+筛选+运营必填）过滤属性并保持后台顺序。", ["test", "validation"], "simple"],
  ["tests/test_run_view.py", "function", "_post", 389, 398, "测试辅助：构造 Handler 实例并触发 do_POST，捕获响应。", ["test-helper"], "simple"],
  ["tests/test_run_view.py", "function", "_research_page", 673, 686, "测试辅助：在临时库搭建图搜/找货场景数据并调用 render_run 返回页面与控件封装。", ["test-helper"], "simple"],
  ["tests/test_run_view.py", "class", "_SourceControls", 652, 670, "测试辅助类：封装货源选择控件的查询与交互断言（单选框状态、禁用态等）。", ["test-helper"], "simple"],
  ["tests/test_selection_web.py", "function", "_handler", 15, 24, "测试辅助：用 object.__new__ 构造 review_server.Handler 并捕获 _send/_redirect 响应。", ["test-helper"], "simple"],
  ["tests/test_selection_web.py", "function", "_regen_env", 333, 355, "测试辅助：搭建临时数据库与 data/gen 生成图目录环境（spec.json 与 slot 图片）。", ["test-helper"], "simple"],
];

const tests_run_view = [
  ["test_render_run_shows_business_evidence_without_internal_fields", 23, 62, "验证结果页展示中文业务证据且不出现内部字段名。", ["test", "contract"], "moderate"],
  ["test_render_run_shows_only_identity_passed_offers", 65, 94, "验证货源列表只展示通过一致性检查的 offer。", ["test", "contract"], "moderate"],
  ["test_render_run_shows_chinese_selection_evidence_without_raw_data", 97, 141, "验证选品证据以中文展示且原始评分数据不进页面。", ["test", "contract"], "moderate"],
  ["test_render_run_distinguishes_failure_no_source_review_and_legacy_data", 148, 179, "验证失败、无货源审查与遗留数据三种情形的展示区分。", ["test", "contract"], "moderate"],
  ["test_run_route_returns_artifact_page", 192, 209, "验证 /runs/<id> 路由返回任务结果页而非错误。", ["test", "http-contract"], "simple"],
  ["test_render_run_shows_new_failure_reasons_in_chinese", 212, 235, "验证新增失败原因全部映射为中文文案。", ["test", "i18n-zh"], "moderate"],
  ["test_render_run_keeps_selected_offer_visible_beyond_top5", 238, 263, "验证已选中的 offer 跌出前五名后仍保持可见。", ["test", "contract"], "moderate"],
  ["test_render_run_shows_only_approved_products_after_sourcing", 266, 288, "验证找货确认后结果页仅展示已批准商品。", ["test", "contract"], "moderate"],
  ["test_render_run_before_sourcing_shows_all_candidates", 291, 301, "验证找货前结果页展示全部候选商品。", ["test"], "simple"],
  ["test_render_run_shows_product_stage_retry_and_review_link", 304, 340, "验证商品阶段徽标、重试生图按钮与审图链接的渲染规则。", ["test", "contract"], "moderate"],
  ["test_failed_idle_stage_label_shows_running_when_in_flight", 343, 356, "验证 imaging 停等商品在队列执行中时标签显示为进行中而非失败。", ["test"], "simple"],
  ["test_stage_api_exposes_imaging_active", 359, 374, "验证阶段 API 正确暴露 imaging_active 执行状态。", ["test", "http-contract"], "simple"],
  ["test_review_tab_shows_imaging_failure_reason", 377, 386, "验证审图页展示生图失败原因供人工判断。", ["test"], "simple"],
  ["test_source_choice_writes_selected_offer", 417, 433, "验证货源选择接口把所选 offer 写入 selected_offer。", ["test", "http-contract"], "moderate"],
  ["test_source_choice_guards_state_and_unknown_offer", 436, 445, "验证货源选择对非法状态与未知 offer 的守卫。", ["test", "validation"], "simple"],
  ["test_batch_queue_serial_isolated_and_status", 448, 478, "验证批量生图队列串行执行、任务隔离与进度状态接口。", ["test", "imaging"], "moderate"],
  ["test_render_run_source_picker_and_batch_bar", 485, 509, "验证货源选择器与批量操作栏的渲染规则。", ["test", "contract"], "moderate"],
  ["test_shell_unified_nav_lightbox_and_buttons", 512, 525, "验证页面骨架的统一导航、灯箱与操作按钮。", ["test"], "simple"],
  ["test_imaging_idle_without_error_shows_idle_and_retry", 528, 541, "验证 imaging 空闲且无错误时显示空闲状态与重试入口。", ["test"], "simple"],
  ["test_manual_source_override_marks_system_evidence", 544, 558, "验证人工改换货源时把系统证据来源标记清楚。", ["test"], "simple"],
  ["test_source_choice_rechecks_eligibility_and_price", 568, 579, "验证货源选择前重新校验商品资格与价格有效性。", ["test", "validation"], "moderate"],
  ["test_source_choice_prefers_verified_evidence_price", 582, 592, "验证选择时优先采用已核实的证据价格而非展示价。", ["test", "pricing"], "simple"],
  ["test_render_grays_unparseable_price", 595, 608, "验证无法解析的价格以置灰样式展示不误导。", ["test"], "simple"],
  ["test_batch_survives_corrupt_metrics", 611, 635, "验证商品 metrics 损坏时批量接口不崩溃并安全降级。", ["test", "robustness"], "moderate"],
  ["test_batch_button_hidden_when_no_sourced", 638, 649, "验证没有可生图商品时隐藏批量操作按钮。", ["test"], "simple"],
  ["test_render_run_item_progress_visibility_and_counts", 722, 758, "验证单品生图进度的可见性规则与真实计数展示。", ["test", "contract"], "moderate"],
  ["test_render_run_queue_bar_has_native_batch_progress", 761, 774, "验证批量进度条使用原生 progress 元素展示。", ["test"], "simple"],
];

const tests_selection_web = [
  ["test_default_selection_page_has_simple_chinese_form", 27, 52, "验证 /select 默认页是简洁的中文表单。", ["test", "contract"], "moderate"],
  ["test_start_and_status_routes_return_chinese_progress", 55, 73, "验证启动与状态路由返回中文进度信息。", ["test", "http-contract"], "moderate"],
  ["test_start_route_maps_user_errors_without_internal_detail", 76, 87, "验证启动路由把用户错误映射为友好提示且不泄漏内部细节。", ["test", "validation"], "simple"],
  ["test_retry_route_resumes_same_selection", 90, 100, "验证重试路由续跑同一选品任务而非新建。", ["test"], "simple"],
  ["test_selection_chrome_contains_no_review_or_internal_terms", 103, 115, "验证选品页界面不出现审图等内部术语。", ["test", "contract"], "simple"],
  ["test_editor_data_has_no_seerfar_specs_reference", 118, 130, "验证编辑器数据不引用 seerfar 内部规格字段。", ["test", "contract"], "simple"],
  ["test_candidates_route_returns_hot_list", 133, 142, "验证热榜路由返回候选列表数据。", ["test", "http-contract"], "simple"],
  ["test_candidates_route_missing_list_is_404", 145, 154, "验证榜单文件缺失时热榜路由返回 404。", ["test", "http-contract"], "simple"],
  ["test_approve_route_passes_all_checked_ids", 157, 168, "验证批准路由把全部勾选的商品 ID 传递给确认逻辑。", ["test", "http-contract"], "simple"],
  ["test_approve_route_maps_user_error_to_400", 171, 180, "验证批准路由把用户输入错误映射为 400 响应。", ["test", "validation"], "simple"],
  ["test_hot_list_escapes_single_quotes_and_has_exit", 183, 195, "验证热榜页转义单引号防注入并提供返回出口。", ["test", "security"], "simple"],
  ["test_hot_page_has_filters_category_column_and_lightbox", 198, 214, "验证热榜页包含筛选栏、类目列与图片灯箱。", ["test", "contract"], "moderate"],
  ["test_select_redirects_running_run_to_hot_page", 228, 237, "验证任务运行中访问 /select 被重定向到热榜页。", ["test", "http-contract"], "simple"],
  ["test_select_shows_form_when_run_awaiting", 240, 251, "验证任务待人工确认时 /select 显示选择表单。", ["test"], "simple"],
  ["test_runs_list_links_awaiting_run_to_hot_page", 254, 263, "验证选品记录列表把待确认任务链接到热榜页。", ["test"], "simple"],
  ["test_stage_endpoint_returns_state_and_error", 266, 281, "验证阶段端点返回商品状态与可读错误信息。", ["test", "http-contract"], "moderate"],
  ["test_imagine_endpoint_launches_queue_for_sourced", 295, 316, "验证 imagine 端点为已选货源的商品启动生图队列。", ["test", "imaging"], "moderate"],
  ["test_imagine_endpoint_rejects_review_pending", 319, 330, "验证 imagine 端点拒绝待审图状态的商品。", ["test", "validation"], "simple"],
  ["test_slot_regen_persists_prompt_keeps_state", 358, 373, "验证单图重生把附加提示词持久化进 spec 且不改变商品状态。", ["test", "imaging"], "moderate"],
  ["test_slot_regen_validates_state_and_slot", 376, 390, "验证单图重生对商品状态与 slot 编号的校验。", ["test", "validation"], "simple"],
  ["test_slot_regen_preserves_concurrent_metrics_write", 393, 416, "验证单图重生不会覆盖并发的 metrics 写入。", ["test", "robustness"], "moderate"],
  ["test_slot_regen_rejects_path_traversal", 419, 432, "验证单图重生拒绝路径穿越参数。", ["test", "security"], "simple"],
];

const tests_observability = [
  ["test_status_timeline_history_and_sourcing_errors_are_safe", 23, 54, "验证状态时间线、历史与找货错误信息对用户安全，不泄漏内部细节。", ["test", "observability"], "moderate"],
  ["test_legacy_run_without_log_falls_back_to_public_status", 57, 72, "验证无日志的遗留选品任务回退到公开状态展示。", ["test", "robustness"], "simple"],
  ["test_history_and_log_routes_link_existing_results", 75, 97, "验证 history 与 log 路由能正确链接到已存在的结果页。", ["test", "http-contract"], "moderate"],
];

// ensure every node has >=3 meaningful tags
function tagFix(name, tags, filePath) {
  const out = [...tags];
  const push = (t) => { if (!out.includes(t) && out.length < 3) out.push(t); };
  if (out.some((t) => t.startsWith("test-helper"))) {
    push(/_post|_handler|do_POST|_redirect/.test(name) ? "http-contract" : "fixture");
    push("testing");
  } else if (name.startsWith("test_")) {
    push(/imagine|slot|stage|imaging|batch|kit/.test(name) ? "imaging" : /review/.test(name) ? "review-workflow" : filePath.includes("test_pricing") ? "pricing" : "selection");
    push(/route|endpoint|api|status|http/.test(name) ? "http-contract" : "contract");
  } else if (filePath === "tests/test_pricing.py") {
    push("pricing", "contract");
  } else {
    push("view", "html-rendering", "review-workflow");
  }
  return out;
}

const fnDefs = [...F,
  ...tests_run_view.map((a) => ["tests/test_run_view.py", "function", ...a]),
  ...tests_selection_web.map((a) => ["tests/test_selection_web.py", "function", ...a]),
  ...tests_observability.map((a) => ["tests/test_selection_observability.py", "function", ...a]),
];

// ---- build nodes ----
const nodes = [];
for (const [path, meta] of Object.entries(files)) {
  nodes.push({
    id: `file:${path}`, type: meta.type, name: path.split("/").pop(), filePath: path,
    summary: meta.summary, tags: meta.tags, complexity: meta.complexity,
    ...(meta.languageNotes ? { languageNotes: meta.languageNotes } : {}),
  });
}
for (const [path, kind, name, s, e, summary, tags, complexity] of fnDefs) {
  nodes.push({
    id: `${kind}:${path}:${name}`, type: kind, name, filePath: path, lineRange: [s, e],
    summary, tags: tagFix(name, tags, path), complexity,
  });
}

// ---- edges ----
const edges = [];
const add = (source, target, type) =>
  edges.push({ source, target, type, direction: "forward", weight: W[type] });
const fid = (p) => `file:${p}`;

// contains: file -> every fn/class node
for (const n of nodes) {
  if (n.type === "function" || n.type === "class") add(fid(n.filePath), n.id, "contains");
}

// imports: 1:1 from batchImportData (verified sums = 27)
const imports = {
  "review_server.py": ["content_agent.py","image_worker.py","imaging_queue.py","listing_edit.py","listing_form.py","listing_view.py","listing_worker.py","ozon_client.py","pipeline.py","pricing.py","rich_content.py","run_view.py","selection_input.py","selection_runner.py","selection_view.py","source_research.py","source_selection.py"],
  "run_view.py": ["imaging_queue.py","pipeline.py","source_selection.py"],
  "tests/test_pricing.py": ["pricing.py"],
  "tests/test_run_view.py": ["review_server.py","run_view.py"],
  "tests/test_selection_observability.py": ["review_server.py","selection_runner.py","selection_view.py"],
  "tests/test_selection_web.py": ["review_server.py"],
};
let importCount = 0;
for (const [src, targets] of Object.entries(imports)) {
  for (const t of targets) { add(fid(src), fid(t), "imports"); importCount++; }
}

// tested_by: production -> test
const testedBy = [
  ["listing_form.py", "tests/test_review_attribute_failure.py"],
  ["pricing.py", "tests/test_pricing.py"],
  ["run_view.py", "tests/test_run_view.py"],
  ["selection_view.py", "tests/test_selection_observability.py"],
  ["review_server.py", "tests/test_run_view.py"],
  ["review_server.py", "tests/test_selection_observability.py"],
  ["review_server.py", "tests/test_selection_web.py"],
  ["review_server.py", "tests/test_image_progress_http.py"],
  ["review_server.py", "tests/test_listing_batch_http.py"],
  ["review_server.py", "tests/test_listing_edit.py"],
  ["review_server.py", "tests/test_listing_publish.py"],
  ["review_server.py", "tests/test_listing_status.py"],
  ["review_server.py", "tests/test_review_attribute_failure.py"],
  ["review_server.py", "tests/test_review_copy_http.py"],
  ["review_server.py", "tests/test_review_pricing.py"],
  ["review_server.py", "tests/test_review_rich_content.py"],
  ["review_server.py", "tests/test_source_research.py"],
];
for (const [p, t] of testedBy) add(fid(p), fid(t), "tested_by");

// calls: cross-file, grounded in source lines + neighborMap symbols
const calls = [
  // in-batch
  ["function:review_server.py:review", "function:listing_form.py:render"],
  ["function:review_server.py:trace", "function:listing_view.py:render_saved"],
  ["function:review_server.py:products", "function:listing_view.py:render_products"],
  ["function:review_server.py:_commission_options", "function:pricing.py:commission_tiers"],
  ["function:review_server.py:shipping", "function:pricing.py:logistics_class"],
  ["function:review_server.py:api_price", "function:pricing.py:calc"],
  // cross-batch (symbols verified in neighborMap)
  ["function:review_server.py:_run_batch", "function:imaging_queue.py:imagine_product"],
  ["function:review_server.py:regen_slot", "function:image_worker.py:generate_slots"],
  ["function:review_server.py:trace", "function:listing_worker.py:publication_status"],
  ["function:review_server.py:products", "function:listing_worker.py:publishable_ids"],
  ["function:review_server.py:_package_defaults", "function:selection_runner.py:_run_dir"],
  ["function:review_server.py:_package_defaults", "function:content_agent.py:parse_dims"],
  ["function:review_server.py:copy_suggestion", "function:content_agent.py:suggest_listing_copy"],
  ["function:review_server.py:editor_data", "function:listing_edit.py:category_attributes"],
  ["function:review_server.py:api_edit", "function:listing_edit.py:save"],
  ["class:review_server.py:Handler", "function:imaging_queue.py:batch_progress"],
  ["class:review_server.py:Handler", "function:selection_runner.py:selection_candidates"],
  ["class:review_server.py:Handler", "function:listing_worker.py:batch_status"],
  ["class:review_server.py:Handler", "function:source_research.py:status"],
  ["class:review_server.py:Handler", "function:source_research.py:start"],
  ["class:review_server.py:Handler", "function:selection_runner.py:start_selection"],
  ["class:review_server.py:Handler", "function:selection_runner.py:confirm_selection"],
  ["class:review_server.py:Handler", "function:selection_runner.py:retry_selection"],
  ["function:run_view.py:render_run", "function:imaging_queue.py:progress"],
  ["function:run_view.py:render_run", "function:pipeline.py:conn"],
  ["function:run_view.py:_sourcing", "function:source_selection.py:_similarity"],
];
for (const [s, t] of calls) add(s, t, "calls");

// ---- split into parts (alphabetical chunking, parts sized to keep <=60 nodes) ----
const batchPaths = Object.keys(files).sort();
// parts = 3 (2 would leave part 2 at 68 nodes): chunk size ceil(10/3) = 4
const chunks = [batchPaths.slice(0, 4), batchPaths.slice(4, 8), batchPaths.slice(8, 10)];
const nodeFile = (id) => {
  if (id.startsWith("file:")) return id.slice(5);
  const rest = id.slice(id.indexOf(":") + 1);
  return rest.slice(0, rest.lastIndexOf(":"));
};
chunks.forEach((chunk, i) => {
  const set = new Set(chunk);
  const partNodes = nodes.filter((n) => set.has(n.filePath));
  const ids = new Set(partNodes.map((n) => n.id));
  const partEdges = edges.filter((e) => ids.has(e.source));
  const out = `${OUT_DIR}/batch-4-part-${i + 1}.json`;
  fs.writeFileSync(out, JSON.stringify({ nodes: partNodes, edges: partEdges }, null, 1));
  console.log(`${out}: nodes=${partNodes.length} edges=${partEdges.length}`);
});

// ---- self-validation ----
const ids = new Set(nodes.map((n) => n.id));
const dup = nodes.length !== ids.size;
if (dup) throw new Error("duplicate node ids");
for (const e of edges) {
  if (e.source === e.target) throw new Error(`self edge ${e.source}`);
  if (!ids.has(e.source)) throw new Error(`unknown source ${e.source}`);
  const tFile = nodeFile(e.target);
  const known = ids.has(e.target)
    || (e.target.startsWith("file:") && (imports[tFile] !== undefined
      || Object.values(imports).some((ts) => ts.includes(tFile))
      || testedBy.some(([p, t]) => p === tFile || t === tFile)))
    || ((e.target.startsWith("function:") || e.target.startsWith("class:"))
      && Object.values(neighborMap).some((ns) => ns.some((n) =>
        n.path === tFile && (n.symbols || []).includes(e.target.slice(e.target.lastIndexOf(":") + 1)))));
  if (!known) throw new Error(`unknown target ${e.target}`);
}
if (importCount !== 27) throw new Error(`import edge count ${importCount} != 27`);
console.log(`TOTAL nodes=${nodes.length} edges=${edges.length} imports=${importCount} contains=${edges.filter(e=>e.type==="contains").length} calls=${calls.length} tested_by=${testedBy.length}`);
