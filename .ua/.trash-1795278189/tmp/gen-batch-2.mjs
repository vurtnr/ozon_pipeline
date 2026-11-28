// Generator for batch-2 parts (understand-anything file-analyzer).
// Nodes metadata (Chinese) + edges built programmatically from extraction results + batchImportData.
import fs from "fs";

const input = JSON.parse(fs.readFileSync(".ua/tmp/ua-file-analyzer-input-2.json", "utf8"));
const ex = JSON.parse(fs.readFileSync(".ua/tmp/ua-file-extract-results-2.json", "utf8"));
const resByPath = Object.fromEntries(ex.results.map(r => [r.path, r]));
const importData = input.batchImportData;
const neighborPaths = new Set();
const symsByPath = {};
for (const v of Object.values(input.neighborMap || {})) for (const n of v) {
  neighborPaths.add(n.path);
  symsByPath[n.path] = new Set([...(symsByPath[n.path] || []), ...n.symbols]);
}
const importPaths = new Set(Object.values(importData).flat());
const batchPaths = new Set(input.batchFiles.map(f => f.path));

// ---------- file node metadata ----------
const fileMeta = {
  "offer_detail.py": { summary: "1688 offer 详情抓取与解析模块：通过 Moli 未登录只读接口抓取商品页 Markdown 快照，解析出 SKU 表、重量、尺寸、包装信息等结构化字段并留痕 issues，供确定性选源（source_selection）使用。", tags: ["parser", "1688", "sku", "data-extraction", "service"], complexity: "complex", languageNotes: "用 TypedDict OfferDetailSnapshot 定义快照结构；解析基于 Markdown 表格切分而非 HTML，占位符与非法值统一记入 issues 而非丢弃。" },
  "selection_input.py": { summary: "简单选品入口：解析用户提交的中文表单条件（类目叶子、价格下限、利润率、退货率等），把人民币过滤条件按 CNY→RUB 汇率换算为卢布区间，并抓取校验汇率，汇率不可用时阻止选品启动。", tags: ["input-validation", "form-parsing", "exchange-rate", "utility"], complexity: "moderate", languageNotes: "用 Decimal + ROUND_HALF_UP 做精确小数校验；自定义 InputError / ExchangeRateUnavailable 区分用户可修正错误与系统级故障。" },
  "selection_runner.py": { summary: "中文选品任务的后台编排器：串起表单解析、热销榜单选品（select_from_pool）、1688 找货（sourcing_agent）与 DB 回填（sync_to_db），提供 start/confirm/retry/status 入口，用 run 目录的 status.json 维护可恢复状态机。", tags: ["orchestration", "state-machine", "background-task", "service"], complexity: "complex", languageNotes: "线程锁 + 全局 ACTIVE_RUN_ID 保证同一时刻仅一个选品任务；子任务在 daemon 线程执行，状态只前进可重试。" },
  "source_selection.py": { summary: "确定性选源模块：在图搜结果中筛选 sim≥0.70 且支持单件起订的 1688 offer，抓取详情后取最低价 offer 再取其最低价 SKU，输出带完整证据链与失败码的 SourceSelectionResult。", tags: ["algorithm", "selection", "1688", "deterministic"], complexity: "moderate", languageNotes: "选源规则以 SELECTION_RULE 常量明示（sim>=0.70,moq=1,min_price）；规格冲突仅留痕不校验，失败码区分低相似度与 MOQ 不满足。" },
  "sourcing_agent.py": { summary: "1688 找货 agent（流水线 Layer 3.5）：把 Ozon 爆款主图批量喂给 vendor/1688-product-find skill 做图搜/文字搜，经 1 QPS 限速、供应商筛选、Bailian VL 同一性闸与图片本地化后输出货源报告 JSON。", tags: ["agent", "1688", "image-search", "vlm", "data-pipeline"], complexity: "complex", languageNotes: "全进程共享 threading.Lock 实现 1688 搜索 1 QPS 限速；ThreadPoolExecutor 商品间 4 路并发，内部调用 Bailian VL 模型做同一性判断与图片描述。" },
  "sync_to_db.py": { summary: "把现有 artifacts（candidates / sourcing / specs / 生成图片）幂等回填进 pipeline.db 的桥接脚本；品级 Run 执行确定性选源并写入不可变 source-selection.json，重复运行复用快照，状态只前进不回退。", tags: ["data-pipeline", "sqlite", "sync", "idempotent"], complexity: "complex", languageNotes: "状态推进经 _advance 单向流转；GEN_DIR_ALIASES 与 QUERY_ALIASES 处理遗留目录名与同义俄语 query 的资产复用，避免重复生图。" },
  "tests/test_candidate_trace.py": { summary: "验证候选商品在 pipeline.db 与 sourcing 报告中的留痕行为：硬过滤拒绝不打分、文字搜保留身份审计且合格供应商不被误杀、图搜缺失主图与 VL offer 核验记录。", tags: ["test", "pytest", "traceability", "audit"], complexity: "moderate" },
  "tests/test_identity_gate.py": { summary: "针对 sourcing_agent 身份闸（identity_gate）的单元测试：相似度降序核验、最多查 5 个供应商、成人/儿童标题冲突拒绝、外部文本防注入清洗与 1688 限速等行为。", tags: ["test", "pytest", "identity-gate", "vlm"], complexity: "complex" },
  "tests/test_image_search_query.py": { summary: "图搜请求体构造的小型回归测试：验证 query 参数与原图都进入网关请求体，无 query 时保持旧版请求形状。", tags: ["test", "pytest", "regression", "cli"], complexity: "simple" },
  "tests/test_offer_detail.py": { summary: "offer_detail.load_offer_detail 的测试套件：覆盖 SKU 表合并、字段缺失标记、混合销售冲突、登录墙、超时/Moli 不可用等失败路径与证据归一化。", tags: ["test", "pytest", "parser", "error-handling"], complexity: "complex" },
  "tests/test_selection_input.py": { summary: "selection_input 的测试：类目叶子默认启用、汇率接口 CNY 基准与时间戳新鲜度校验、利润率/退货率边界值校验与卢布过滤透传。", tags: ["test", "pytest", "validation", "exchange-rate"], complexity: "moderate" },
  "tests/test_selection_runner.py": { summary: "selection_runner 的集成风格测试：启动暂停在热销榜单等待人工挑选、confirm/retry 状态机流转、重复启动拒绝、中断恢复，以及熔断/限流/缺配置时的可操作中文报错。", tags: ["test", "pytest", "state-machine", "integration"], complexity: "complex" },
  "tests/test_source_selection.py": { summary: "确定性选源算法的穷举测试：相似度与 MOQ 过滤、最低价 offer/SKU 选择、ID 破平、无效价格跳过、列表级降级与 incomparable 区分等边界。", tags: ["test", "pytest", "algorithm", "edge-cases"], complexity: "complex" },
  "tests/test_sourcing_run.py": { summary: "找货 run 端到端行为测试：AK 过期可操作报错、1688 限速、图片本地化复用、并发隔离临时目录、sync_run 选源推进与快照复用/校验、低相似度与 bulk MOQ 毙单等。", tags: ["test", "pytest", "e2e", "concurrency"], complexity: "complex" },
};

// ---------- symbol node metadata: path -> [{name, summary, tags, complexity}] ----------
const symMeta = {
  "offer_detail.py": [
    { name: "OfferDetailSnapshot", summary: "TypedDict 快照结构：offer_id、抓取时间、解析器版本、原始 Markdown、状态、issues 与解析出的 SKU 列表。", tags: ["type-definition", "data-model", "1688", "parser"], complexity: "simple" },
    { name: "_tables", summary: "把 Markdown 文本切成带所属小节标题的表格列表，供各字段解析器定位数据。", tags: ["parser", "markdown", "utility"], complexity: "moderate" },
    { name: "_package_section", summary: "在『包装信息 → 商品件重尺』小节中定位并解析包装表格，忽略包装小节之外长相相似的表格。", tags: ["parser", "packaging", "1688"], complexity: "moderate" },
    { name: "_weight", summary: "从包装表格解析商品件重，识别占位符与非法值并记入 issues。", tags: ["parser", "validation", "weight"], complexity: "simple" },
    { name: "_dimensions", summary: "解析长×宽×高三维尺寸，校验占位值与数值合法性，异常时留痕 issues。", tags: ["parser", "validation", "dimensions"], complexity: "simple" },
    { name: "_skus", summary: "合并全部 SKU 表并解析为规格/价格条目列表，标记混合销售冲突与无法解析的 SKU 表。", tags: ["parser", "sku", "data-model"], complexity: "moderate" },
    { name: "load_offer_detail", summary: "主入口：调用 Moli 只读抓取 1688 offer 页面 Markdown，解析 SKU/重量/尺寸/包装并产出带 issues 与状态（ok/login_wall/query_failed 等）的快照。", tags: ["entry-point", "parser", "error-handling", "1688"], complexity: "complex" },
  ],
  "selection_input.py": [
    { name: "InputError", summary: "用户输入可自行修正的校验错误，选品 runner 与 review 服务据此返回可读提示。", tags: ["exception", "validation", "error-handling"], complexity: "simple" },
    { name: "ExchangeRateUnavailable", summary: "汇率不可用时抛出，阻止选品任务启动的系统级异常。", tags: ["exception", "exchange-rate", "error-handling"], complexity: "simple" },
    { name: "enabled_leaf_ids", summary: "读取 categories-leaf.json，返回所有未禁用类目叶子的 categoryId 列表，为空时报错。", tags: ["utility", "category", "validation"], complexity: "simple" },
    { name: "_decimal", summary: "把表单字符串解析为 Decimal 并按精度四舍五入，拒绝非法或超范围输入。", tags: ["validation", "utility", "decimal"], complexity: "simple" },
    { name: "_optional_pct", summary: "解析可选的百分比字段（利润率/退货率），允许留空，超出 0–100 抛 InputError。", tags: ["validation", "form-parsing", "utility"], complexity: "simple" },
    { name: "parse_selection_form", summary: "解析中文选品表单：叶子类目 ID、价格下限与可选百分比字段，输出结构化 criteria。", tags: ["form-parsing", "entry-point", "validation"], complexity: "moderate" },
    { name: "rub_filters", summary: "把人民币价格过滤条件按 CNY→RUB 汇率换算成卢布区间供选品过滤使用。", tags: ["exchange-rate", "utility", "filtering"], complexity: "simple" },
    { name: "fetch_cny_rub_rate", summary: "从公开汇率接口抓取 CNY→RUB 汇率，校验基准货币与时间戳新鲜度，异常载荷直接抛 ExchangeRateUnavailable。", tags: ["exchange-rate", "api-client", "validation"], complexity: "moderate" },
  ],
  "selection_runner.py": [
    { name: "SelectionBusy", summary: "已有选品任务运行时抛出，用于拒绝重复启动。", tags: ["exception", "concurrency", "error-handling"], complexity: "simple" },
    { name: "_write_status", summary: "在 run 目录写入 status.json，记录任务阶段与可展示的中文状态。", tags: ["state-machine", "utility", "persistence"], complexity: "simple" },
    { name: "_latest_by_states", summary: "扫描 runs 目录按状态集合过滤出最新的 run，用于状态查询与列表。", tags: ["utility", "state-machine", "query"], complexity: "simple" },
    { name: "get_selection_status", summary: "返回当前选品任务的状态快照，供 review 服务轮询展示。", tags: ["api-handler", "state-machine", "service"], complexity: "simple" },
    { name: "active_selection", summary: "返回正在运行的 run_id，无任务时为 None。", tags: ["utility", "concurrency", "service"], complexity: "simple" },
    { name: "list_selections", summary: "列出全部选品 run 的状态摘要供历史页面展示。", tags: ["utility", "service", "state-machine"], complexity: "simple" },
    { name: "selection_log", summary: "读取并整理 run 的执行日志与各阶段时间线，过滤内部细节后返回。", tags: ["logging", "service", "traceability"], complexity: "moderate" },
    { name: "selection_candidates", summary: "读取 run 目录的 candidates 结果供人工挑选页面使用。", tags: ["service", "data-access", "utility"], complexity: "simple" },
    { name: "_execute", summary: "后台执行选品主流程：调用 select_from_pool 生成候选并写状态，失败时转为中文可读错误。", tags: ["orchestration", "background-task", "error-handling"], complexity: "moderate" },
    { name: "_execute_sourcing", summary: "确认挑选后执行 1688 找货（sourcing_agent.run）并联动 sync_to_db.sync_run 回填数据库。", tags: ["orchestration", "background-task", "pipeline"], complexity: "simple" },
    { name: "confirm_selection", summary: "处理人工挑选确认：校验等待状态与勾选商品，调用 select_from_pool.approve 后进入找货阶段。", tags: ["state-machine", "api-handler", "validation"], complexity: "moderate" },
    { name: "start_selection", summary: "启动一次选品任务：解析表单、抓取汇率、建 run 目录并起后台线程执行，重复启动抛 SelectionBusy。", tags: ["entry-point", "state-machine", "concurrency"], complexity: "moderate" },
    { name: "retry_selection", summary: "重试失败任务：校验状态后跳过已完成的选品阶段，直接恢复找货执行。", tags: ["state-machine", "recovery", "error-handling"], complexity: "moderate" },
  ],
  "source_selection.py": [
    { name: "SourceSelectionResult", summary: "TypedDict 选源结果契约：状态、issues、选中的 offer/SKU、详情快照与选择证据。", tags: ["type-definition", "data-model", "selection"], complexity: "simple" },
    { name: "select_source", summary: "确定性选源主入口：对每个图搜 offer 过滤相似度与 MOQ，抓取详情后选最低价 offer 与 SKU，输出带失败码与证据的结果。", tags: ["algorithm", "selection", "entry-point"], complexity: "complex" },
  ],
  "sourcing_agent.py": [
    { name: "run_skill", summary: "调用 vendor/1688-product-find skill 子进程并解析其 JSON 输出，image/text 搜索前先做 1 QPS 限速。", tags: ["subprocess", "1688", "throttle"], complexity: "moderate" },
    { name: "localize", summary: "把货源图片下载到本地缓存目录，生成可复用的本地路径供后续生图使用。", tags: ["image", "cache", "utility"], complexity: "moderate" },
    { name: "_supplier", summary: "把 1688 搜索结果中的供应商条目归一化为内部结构（销量、相似度、价格区间等）。", tags: ["normalization", "data-model", "utility"], complexity: "simple" },
    { name: "pick_suppliers", summary: "按销量下限与相似度阈值筛选供应商并保留前 TOP_KEEP 个。", tags: ["filtering", "algorithm", "utility"], complexity: "simple" },
    { name: "search_trace", summary: "记录一次图搜/文字搜的完整留痕：原始响应、排序后的货源与失败原因，供审计与测试。", tags: ["traceability", "audit", "logging"], complexity: "moderate" },
    { name: "search_one", summary: "对单个 query 执行一次 1688 搜索并封装留痕结果。", tags: ["utility", "1688", "search"], complexity: "simple" },
    { name: "vl_same_product", summary: "用 Bailian VL 模型判断 1688 货源图与 Ozon 主图是否同一商品，返回判定与理由。", tags: ["vlm", "identity-gate", "bailian"], complexity: "complex" },
    { name: "identity_gate", summary: "VL 同一性闸：按相似度从高到低逐个核验供应商主图，最多检查 5 个，图文冲突直接拒绝。", tags: ["identity-gate", "vlm", "filtering"], complexity: "moderate" },
    { name: "search_text", summary: "文字搜路径：把俄语 query 本地化为中文关键词后调用 skill text_search，整理留痕与货源。", tags: ["1688", "text-search", "localization"], complexity: "moderate" },
    { name: "vl_describe", summary: "用 Bailian VL 模型生成 Ozon 主图的中文商品描述，作为文字搜 query 与身份闸上下文。", tags: ["vlm", "bailian", "image"], complexity: "moderate" },
    { name: "search_with_fallback", summary: "搜索编排：先图搜，相似度不足时降级文字搜，输出统一留痕结构。", tags: ["orchestration", "fallback", "search"], complexity: "moderate" },
    { name: "search_vl", summary: "VL 图搜完整流程：准备图片、执行图搜、自动应用身份闸并处理 1688 限速与失败降级。", tags: ["image-search", "vlm", "orchestration"], complexity: "complex" },
    { name: "_run_tasks", summary: "读取任务清单，用 ThreadPoolExecutor 并发跑多个商品的找货流程并汇总写报告。", tags: ["concurrency", "orchestration", "data-pipeline"], complexity: "complex" },
    { name: "run", summary: "库入口：执行指定品级 Run 的已确认找货任务（供 selection_runner 调用）。", tags: ["entry-point", "pipeline", "service"], complexity: "simple" },
    { name: "main", summary: "CLI 入口：解析 --image/--limit/--run 等参数并执行找货，输出 data/sourcing-*.json 报告。", tags: ["entry-point", "cli", "argparse"], complexity: "moderate" },
  ],
  "sync_to_db.py": [
    { name: "sync_run", summary: "品级 Run 回填：对 selected 商品执行确定性选源，写入不可变 source-selection.json 快照并把 scored→sourced 状态推进（含低相似度/bulk MOQ 毙单）。", tags: ["data-pipeline", "state-machine", "idempotent"], complexity: "complex" },
    { name: "sync", summary: "全量回填主入口：扫描 data 目录的 candidates/sourcing/specs/生成图片，幂等写入 pipeline.db，并处理 query 同义合并与遗留目录别名。", tags: ["data-pipeline", "sqlite", "sync"], complexity: "complex" },
  ],
  "tests/test_candidate_trace.py": [
    { name: "_record", summary: "构造并插入一条候选商品 DB 记录的测试辅助。", tags: ["test-helper", "fixture", "utility"], complexity: "simple" },
    { name: "test_run_persists_hard_filter_rejection_without_scoring", summary: "验证硬过滤拒绝的候选在 DB 中留痕且不进入打分。", tags: ["test", "traceability", "state-machine"], complexity: "moderate" },
    { name: "test_text_search_preserves_identity_audit_and_keeps_suppliers_qualified", summary: "验证文字搜保留身份审计记录且合格供应商不被误杀。", tags: ["test", "identity-gate", "traceability"], complexity: "moderate" },
    { name: "test_vl_search_returns_identity_offer_checks", summary: "验证 VL 图搜返回每个 offer 的身份核验记录。", tags: ["test", "vlm", "traceability"], complexity: "moderate" },
  ],
  "tests/test_identity_gate.py": [
    { name: "test_identity_gate_keeps_only_first_pass", summary: "验证身份闸对已通过的供应商只核验一次。", tags: ["test", "identity-gate", "optimization"], complexity: "simple" },
    { name: "test_identity_gate_checks_highest_similarity_first", summary: "验证身份闸按相似度从高到低的顺序核验供应商。", tags: ["test", "identity-gate", "ordering"], complexity: "simple" },
    { name: "test_vl_image_auto_applies_identity_gate", summary: "验证 VL 图搜结果自动经过身份闸过滤。", tags: ["test", "vlm", "identity-gate"], complexity: "simple" },
    { name: "test_vl_image_search_applies_1688_throttle", summary: "验证 VL 图搜对 1688 接口施加 1 QPS 限速。", tags: ["test", "throttle", "rate-limiting"], complexity: "simple" },
    { name: "test_vl_identity_gate_rejects_adult_child_title_conflict", summary: "验证图文标题冲突（成人用品 vs 儿童标题）被身份闸拒绝。", tags: ["test", "identity-gate", "safety"], complexity: "moderate" },
    { name: "test_search_vl_passes_ozon_description_to_identity_gate", summary: "验证 search_vl 把 Ozon 商品描述传给身份闸做上下文比对。", tags: ["test", "vlm", "identity-gate"], complexity: "moderate" },
    { name: "test_identity_prompt_sanitizes_external_text", summary: "验证身份闸 prompt 对外部文本做清洗，防止提示注入。", tags: ["test", "security", "prompt-injection"], complexity: "moderate" },
  ],
  "tests/test_image_search_query.py": [
    { name: "_run_cli", summary: "以打桩方式运行 sourcing_agent 的图搜参数构造路径并捕获请求体的测试辅助。", tags: ["test-helper", "cli", "mock"], complexity: "simple" },
  ],
  "tests/test_offer_detail.py": [
    { name: "mock_moli", summary: "用假 Moli 子进程替换真实抓取的测试夹具。", tags: ["test-helper", "fixture", "mock"], complexity: "simple" },
    { name: "test_load_offer_detail_returns_all_skus_with_normalized_evidence", summary: "验证解析出的全部 SKU 带归一化证据（表格行引用等）。", tags: ["test", "parser", "traceability"], complexity: "moderate" },
    { name: "test_load_offer_detail_marks_missing_fields_without_dropping_skus", summary: "验证字段缺失时标记 issues 但不丢弃 SKU。", tags: ["test", "parser", "error-handling"], complexity: "simple" },
    { name: "test_load_offer_detail_rejects_placeholder_and_invalid_package", summary: "验证包装占位符与非法值被拒绝并留痕。", tags: ["test", "validation", "packaging"], complexity: "simple" },
    { name: "test_load_offer_detail_ignores_lookalike_package_section_outside_packaging", summary: "验证包装小节之外长相相似的表格不会被误解析。", tags: ["test", "parser", "edge-cases"], complexity: "simple" },
    { name: "test_load_offer_detail_marks_mixed_sale_conflict_and_preserves_skus", summary: "验证混合销售冲突被标记且 SKU 保留。", tags: ["test", "parser", "sku"], complexity: "simple" },
    { name: "test_load_offer_detail_marks_login_wall_and_preserves_raw_content", summary: "验证登录墙场景返回 login_wall 状态并保留原始内容。", tags: ["test", "error-handling", "parser"], complexity: "simple" },
    { name: "test_load_offer_detail_returns_query_failed_with_fetch_diagnostics", summary: "验证抓取失败返回 query_failed 并附诊断信息。", tags: ["test", "error-handling", "diagnostics"], complexity: "simple" },
    { name: "test_load_offer_detail_returns_query_failed_on_fetch_timeout", summary: "验证抓取超时归类为 query_failed。", tags: ["test", "error-handling", "timeout"], complexity: "simple" },
    { name: "test_load_offer_detail_returns_query_failed_when_moli_is_unavailable", summary: "验证 Moli 服务不可用时返回 query_failed。", tags: ["test", "error-handling", "availability"], complexity: "simple" },
    { name: "test_load_offer_detail_marks_missing_sku_specs", summary: "验证 SKU 规格缺失被标记为 issue。", tags: ["test", "parser", "sku"], complexity: "simple" },
  ],
  "tests/test_selection_input.py": [
    { name: "_leaves", summary: "生成类目叶子 JSON 的测试辅助。", tags: ["test-helper", "fixture", "utility"], complexity: "simple" },
    { name: "_Response", summary: "模拟 urllib 响应的上下文管理器，返回固定汇率 JSON。", tags: ["test-helper", "mock", "exchange-rate"], complexity: "simple" },
    { name: "test_fetch_cny_rub_rate_uses_cny_base_and_validates_timestamp", summary: "验证汇率以 CNY 为基准且时间戳新鲜度被校验。", tags: ["test", "exchange-rate", "validation"], complexity: "simple" },
  ],
  "tests/test_selection_runner.py": [
    { name: "ImmediateThread", summary: "立即执行目标函数的假线程，让后台任务在测试内同步跑完。", tags: ["test-helper", "mock", "concurrency"], complexity: "simple" },
    { name: "_start_mocks", summary: "统一打桩选品启动依赖（选品模块、汇率、外部客户端）的辅助。", tags: ["test-helper", "mock", "fixture"], complexity: "moderate" },
    { name: "test_start_pauses_at_hot_list_for_manual_selection", summary: "验证启动后暂停在热销榜单阶段等待人工挑选。", tags: ["test", "state-machine", "ux"], complexity: "moderate" },
    { name: "test_confirm_selection_runs_sourcing_to_success", summary: "验证确认挑选后找货流程跑到 success 状态。", tags: ["test", "state-machine", "pipeline"], complexity: "simple" },
    { name: "test_confirm_rejects_empty_selection_or_wrong_state", summary: "验证空挑选或状态不对时 confirm 拒绝执行。", tags: ["test", "validation", "state-machine"], complexity: "simple" },
    { name: "test_confirm_all_skipped_stays_awaiting_without_tasks", summary: "验证全部跳过时保持 awaiting 且不产生找货任务。", tags: ["test", "state-machine", "edge-cases"], complexity: "simple" },
    { name: "test_invalid_form_or_rate_failure_has_zero_external_selection", summary: "验证表单非法或汇率失败时不触发外部选品调用。", tags: ["test", "validation", "error-handling"], complexity: "simple" },
    { name: "IdleThread", summary: "不执行目标函数的假线程，模拟后台任务从未启动。", tags: ["test-helper", "mock", "concurrency"], complexity: "simple" },
    { name: "test_duplicate_start_is_rejected_before_another_rate_request", summary: "验证重复启动被拒绝且不会再次请求汇率。", tags: ["test", "concurrency", "validation"], complexity: "simple" },
    { name: "test_failed_flow_has_chinese_status_without_internal_detail", summary: "验证失败状态展示中文提示且不泄漏内部细节。", tags: ["test", "security", "ux"], complexity: "simple" },
    { name: "test_retry_resumes_failed_sourcing_without_repeating_selection", summary: "验证重试直接恢复找货阶段而不重跑选品。", tags: ["test", "recovery", "state-machine"], complexity: "moderate" },
    { name: "test_system_exit_becomes_retryable_failure", summary: "验证 SystemExit 被归类为可重试失败。", tags: ["test", "error-handling", "recovery"], complexity: "simple" },
    { name: "test_interrupted_running_task_is_recovered_as_retryable", summary: "验证 running 状态被中断的任务可恢复为可重试。", tags: ["test", "recovery", "state-machine"], complexity: "moderate" },
    { name: "test_confirm_without_candidates_file_is_user_error", summary: "验证缺少 candidates 文件时 confirm 报用户可读错误。", tags: ["test", "error-handling", "validation"], complexity: "simple" },
    { name: "test_credit_fuse_shows_actionable_message", summary: "验证 SeerFar 额度熔断时给出可操作提示。", tags: ["test", "error-handling", "ux"], complexity: "simple" },
    { name: "test_rate_limit_shows_actionable_message", summary: "验证限流场景给出可操作提示。", tags: ["test", "error-handling", "ux"], complexity: "simple" },
    { name: "test_missing_config_shows_actionable_message", summary: "验证缺配置时给出可操作提示。", tags: ["test", "error-handling", "ux"], complexity: "simple" },
  ],
  "tests/test_source_selection.py": [
    { name: "test_select_source_ignores_low_sim_and_bulk_moq_then_picks_cheapest_sku", summary: "验证低相似度与批量 MOQ 被过滤后在合格 offer 中选最低价 SKU。", tags: ["test", "algorithm", "selection"], complexity: "moderate" },
    { name: "test_select_source_failure_codes_separate_sim_from_moq", summary: "验证失败码能区分低相似度与 MOQ 不满足两种死因。", tags: ["test", "error-handling", "traceability"], complexity: "simple" },
    { name: "test_select_source_selects_without_ozon_specs", summary: "验证缺少 Ozon 规格时仍能正常选源。", tags: ["test", "algorithm", "edge-cases"], complexity: "simple" },
    { name: "test_select_source_reports_no_source_before_fetch", summary: "验证所有 offer 不合格时在抓详情前就报 no_source。", tags: ["test", "algorithm", "optimization"], complexity: "simple" },
    { name: "test_select_source_rejects_incomparable_eligible_offer", summary: "验证合格但无法比价的 offer 被拒绝并归类 incomparable。", tags: ["test", "validation", "error-handling"], complexity: "simple" },
    { name: "test_select_source_breaks_offer_and_sku_ties_by_id", summary: "验证 offer 与 SKU 并列时按 ID 稳定排序破平。", tags: ["test", "algorithm", "determinism"], complexity: "simple" },
    { name: "test_select_source_picks_cheapest_when_duplicate_sku_ids", summary: "验证重复 SKU ID 时选最低价条目。", tags: ["test", "edge-cases", "algorithm"], complexity: "simple" },
    { name: "test_select_source_skips_invalid_sku_price", summary: "验证非法 SKU 价格被跳过。", tags: ["test", "validation", "edge-cases"], complexity: "simple" },
    { name: "test_select_source_degrades_when_no_valid_sku_price", summary: "验证全部 SKU 价格无效时降级处理。", tags: ["test", "degradation", "error-handling"], complexity: "simple" },
    { name: "test_select_source_does_not_fallback_to_other_offer", summary: "验证选中的 offer 详情失败时不会回退到其他 offer。", tags: ["test", "edge-cases", "determinism"], complexity: "simple" },
    { name: "test_select_source_degrades_to_list_level_when_detail_not_ready", summary: "验证详情未就绪时降级为列表级选源锚点。", tags: ["test", "degradation", "edge-cases"], complexity: "simple" },
    { name: "test_select_source_ignores_sku_spec_conflicts", summary: "验证 SKU 规格冲突仅留痕不影响选源结果。", tags: ["test", "edge-cases", "traceability"], complexity: "simple" },
  ],
  "tests/test_sourcing_run.py": [
    { name: "test_app_key_expired_is_an_actionable_auth_error", summary: "验证 AK 过期被识别为可操作的认证错误。", tags: ["test", "error-handling", "auth"], complexity: "simple" },
    { name: "test_1688_skill_search_starts_at_most_once_per_second", summary: "验证 1688 skill 搜索最多每秒启动一次。", tags: ["test", "throttle", "rate-limiting"], complexity: "simple" },
    { name: "test_localize_reuses_downloaded_image", summary: "验证图片本地化对已下载图片复用缓存。", tags: ["test", "cache", "image"], complexity: "moderate" },
    { name: "test_run_mode_reads_and_writes_run_directory", summary: "验证 run 模式正确读写 run 目录的任务与报告。", tags: ["test", "data-pipeline", "io"], complexity: "moderate" },
    { name: "test_run_processes_products_concurrently_in_isolated_tmp_dirs", summary: "验证多商品并发处理且各自使用隔离的临时目录。", tags: ["test", "concurrency", "isolation"], complexity: "moderate" },
    { name: "test_run_text_mode_records_missing_query_cn", summary: "验证文字搜模式下缺失中文 query 被留痕。", tags: ["test", "traceability", "text-search"], complexity: "simple" },
    { name: "test_sync_run_selects_lowest_offer_and_sku_and_advances_scored", summary: "验证 sync_run 选最低价 offer/SKU 并把 scored 商品推进到 sourced。", tags: ["test", "data-pipeline", "state-machine"], complexity: "complex" },
    { name: "test_sync_run_missing_specs_and_bad_detail_advances_with_list_level_anchor", summary: "验证缺规格与详情失败时以列表级锚点推进。", tags: ["test", "degradation", "data-pipeline"], complexity: "complex" },
    { name: "test_sync_run_reuses_immutable_selection_snapshot", summary: "验证重复执行复用不可变 source-selection.json 快照。", tags: ["test", "idempotent", "snapshot"], complexity: "moderate" },
    { name: "test_sync_run_rejects_selection_snapshot_offer_mismatch", summary: "验证快照与当前 offer 不匹配时拒绝复用。", tags: ["test", "validation", "snapshot"], complexity: "simple" },
    { name: "test_sync_run_skips_no_source_and_non_scored", summary: "验证无货源与未打分商品被跳过。", tags: ["test", "state-machine", "filtering"], complexity: "moderate" },
    { name: "test_sync_run_marks_low_similarity_dead", summary: "验证低相似度商品被标记 dead。", tags: ["test", "state-machine", "selection"], complexity: "moderate" },
    { name: "test_sync_run_marks_bulk_moq_dead", summary: "验证批量 MOQ 商品被标记 dead。", tags: ["test", "state-machine", "selection"], complexity: "moderate" },
    { name: "test_search_trace_keeps_full_raw_and_sorts_by_price", summary: "验证留痕保留完整原始响应且货源按价格排序。", tags: ["test", "traceability", "ordering"], complexity: "moderate" },
    { name: "test_search_trace_failure_keeps_raw_response", summary: "验证搜索失败时留痕仍保留原始响应。", tags: ["test", "traceability", "error-handling"], complexity: "simple" },
    { name: "test_search_trace_empty_vl_fails_without_image_search", summary: "验证 VL 描述为空时直接失败而不发起图搜。", tags: ["test", "edge-cases", "vlm"], complexity: "simple" },
    { name: "test_sync_run_only_advances_products_from_same_run", summary: "验证 sync_run 只推进同一 run 的商品，不越界处理。", tags: ["test", "isolation", "state-machine"], complexity: "moderate" },
  ],
};

// ---------- build nodes ----------
const nodes = [];
for (const f of input.batchFiles) {
  const r = resByPath[f.path];
  const meta = fileMeta[f.path];
  nodes.push({
    id: `file:${f.path}`, type: "file", name: f.path.split("/").pop(), filePath: f.path,
    summary: meta.summary, tags: meta.tags, complexity: meta.complexity,
    ...(meta.languageNotes ? { languageNotes: meta.languageNotes } : {}),
  });
}
for (const [path, syms] of Object.entries(symMeta)) {
  const r = resByPath[path];
  const isTest = path.startsWith("tests/");
  for (const m of syms) {
    const fn = (r.functions || []).find(x => x.name === m.name);
    const cls = (r.classes || []).find(x => x.name === m.name);
    const src = fn || cls;
    if (!src) throw new Error(`symbol ${m.name} not found in extraction for ${path}`);
    nodes.push({
      id: `${cls ? "class" : "function"}:${path}:${m.name}`,
      type: cls ? "class" : "function", name: m.name, filePath: path,
      lineRange: [src.startLine, src.endLine],
      summary: m.summary, tags: m.tags, complexity: m.complexity,
    });
  }
}

// ---------- build edges ----------
const edges = [];
const add = (source, target, type, weight) => edges.push({ source, target, type, direction: "forward", weight });

// contains + exports for every symbol node
for (const n of nodes) {
  if (n.type === "function" || n.type === "class") {
    add(`file:${n.filePath}`, n.id, "contains", 1.0);
    if (!n.filePath.startsWith("tests/")) add(`file:${n.filePath}`, n.id, "exports", 0.8);
  }
}

// imports: 1:1 from batchImportData
for (const [from, targets] of Object.entries(importData)) {
  for (const t of targets) add(`file:${from}`, `file:${t}`, "imports", 0.7);
}

// tested_by: production -> test (cross-batch sources validated via neighborMap/batchImportData)
const testedBy = [
  ["offer_detail.py", "tests/test_offer_detail.py"],
  ["selection_input.py", "tests/test_selection_input.py"],
  ["selection_runner.py", "tests/test_selection_runner.py"],
  ["source_selection.py", "tests/test_source_selection.py"],
  ["source_selection.py", "tests/test_sourcing_run.py"],
  ["sourcing_agent.py", "tests/test_candidate_trace.py"],
  ["sourcing_agent.py", "tests/test_identity_gate.py"],
  ["sourcing_agent.py", "tests/test_image_search_query.py"],
  ["sourcing_agent.py", "tests/test_sourcing_run.py"],
  ["sync_to_db.py", "tests/test_sourcing_run.py"],
  ["pipeline.py", "tests/test_candidate_trace.py"],
  ["select_from_pool.py", "tests/test_candidate_trace.py"],
  ["pipeline.py", "tests/test_sourcing_run.py"],
];
for (const [p, t] of testedBy) add(`file:${p}`, `file:${t}`, "tested_by", 0.5);

// calls: high-confidence cross-file function calls (verified in source / neighborMap symbols)
const calls = [
  ["function:selection_runner.py:_execute_sourcing", "function:sourcing_agent.py:run"],
  ["function:selection_runner.py:_execute_sourcing", "function:sync_to_db.py:sync_run"],
  ["function:selection_runner.py:_execute", "function:select_from_pool.py:run"],
  ["function:selection_runner.py:confirm_selection", "function:select_from_pool.py:approve"],
  ["function:selection_runner.py:start_selection", "function:selection_input.py:parse_selection_form"],
  ["function:selection_runner.py:start_selection", "function:selection_input.py:fetch_cny_rub_rate"],
  ["function:selection_runner.py:start_selection", "function:selection_input.py:rub_filters"],
  ["function:sync_to_db.py:sync_run", "function:source_selection.py:select_source"],
  ["function:sync_to_db.py:sync", "function:pipeline.py:conn"],
  ["function:source_selection.py:select_source", "function:offer_detail.py:load_offer_detail"],
];
for (const [s, t] of calls) add(s, t, "calls", 0.8);

// ---------- partition: alphabetical files, ceil(14/3)=5 per part ----------
const sortedFiles = input.batchFiles.map(f => f.path).sort();
const parts = Math.ceil(Math.max(nodes.length / 60, edges.length / 120));
const perPart = Math.ceil(sortedFiles.length / parts);
const groups = [];
for (let i = 0; i < sortedFiles.length; i += perPart) groups.push(new Set(sortedFiles.slice(i, i + perPart)));

// cross-batch-source tested_by edges ride with the part containing the test file
const partOfEdge = (e) => {
  const srcNode = nodes.find(n => n.id === e.source);
  if (srcNode) return groups.findIndex(g => g.has(srcNode.filePath));
  const m = e.source.match(/^file:(.+)$/);
  if (m) { const i = groups.findIndex(g => g.has(m[1])); if (i >= 0) return i; }
  const m2 = e.source.match(/^(?:function|class):(.+):[^:]+$/);
  if (m2) { const i = groups.findIndex(g => g.has(m2[1])); if (i >= 0) return i; }
  // cross-batch source (e.g. tested_by from another batch's production file): attach to target's part
  const tNode = nodes.find(n => n.id === e.target);
  if (tNode) return groups.findIndex(g => g.has(tNode.filePath));
  let m3 = e.target.match(/^file:(.+)$/);
  if (m3) { const i = groups.findIndex(g => g.has(m3[1])); if (i >= 0) return i; }
  m3 = e.target.match(/^(?:function|class):(.+):[^:]+$/);
  if (m3) return groups.findIndex(g => g.has(m3[1]));
  return -1;
};

const validFileRef = (p) => batchPaths.has(p) || neighborPaths.has(p) || importPaths.has(p);
const neighborSyms = (p) => symsByPath[p] || new Set();
const okEndpoint = (id) => {
  if (nodes.some(n => n.id === id)) return true;
  let m = id.match(/^file:(.+)$/);
  if (m) return validFileRef(m[1]);
  m = id.match(/^(?:function|class):(.+):([^:]+)$/);
  if (m) return validFileRef(m[1]) && (neighborSyms(m[1]).has(m[2]) || batchPaths.has(m[1]));
  return false;
};

const importExpected = Object.values(importData).reduce((s, a) => s + a.length, 0);
const importActual = edges.filter(e => e.type === "imports").length;
if (importExpected !== importActual) throw new Error(`imports mismatch: expected ${importExpected} got ${importActual}`);

let totalN = 0, totalE = 0;
groups.forEach((g, i) => {
  const ids = new Set(nodes.filter(n => g.has(n.filePath)).map(n => n.id));
  const pn = nodes.filter(n => g.has(n.filePath));
  const pe = edges.filter(e => partOfEdge(e) === i);
  for (const e of pe) {
    if (e.source === e.target) throw new Error(`self edge ${e.source}`);
    if (!okEndpoint(e.source)) throw new Error(`bad source ${e.source}`);
    if (!okEndpoint(e.target)) throw new Error(`bad target ${e.target}`);
    if (!ids.has(e.source) && !e.source.startsWith("file:")) {
      // source sub-node of another part is allowed within batch; target checked by okEndpoint
    }
  }
  const out = { nodes: pn, edges: pe };
  const fp = `.ua/intermediate/batch-2-part-${i + 1}.json`;
  fs.writeFileSync(fp, JSON.stringify(out, null, 1));
  JSON.parse(fs.readFileSync(fp, "utf8")); // validity check
  console.log(`${fp}: nodes=${pn.length} edges=${pe.length} files=${[...g].join(",")}`);
  totalN += pn.length; totalE += pe.length;
});
console.log(`TOTAL nodes=${totalN} edges=${totalE} parts=${groups.length} imports=${importActual}/${importExpected}`);
