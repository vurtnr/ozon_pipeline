#!/usr/bin/env node
// Generator for batch-3 knowledge graph fragments (nodes/edges hand-judged, edges computed).
import fs from 'fs';

const batch = JSON.parse(fs.readFileSync('.ua/tmp/ua-batch-3-data.json', 'utf8'));
const importData = batch.batchImportData;

// ---------- helper constructors ----------
let seq = 0;
const file = (path, summary, tags, complexity, languageNotes) => ({
  id: `file:${path}`, type: 'file', name: path.split('/').pop(), filePath: path,
  summary, tags, complexity, ...(languageNotes ? { languageNotes } : {}),
});
const fn = (path, name, startLine, endLine, summary, tags, complexity) => ({
  id: `function:${path}:${name}`, type: 'function', name, filePath: path,
  lineRange: [startLine, endLine], summary, tags, complexity,
});
const cls = (path, name, startLine, endLine, summary, tags, complexity) => ({
  id: `class:${path}:${name}`, type: 'class', name, filePath: path,
  lineRange: [startLine, endLine], summary, tags, complexity,
});

// ---------- nodes ----------
const N = [];

// ===== imaging_queue.py =====
N.push(file('imaging_queue.py',
  '生图队列模块：将 sourced 状态商品串行自动推进「文案→套图→审图」（review_pending），整品失败留 imaging_error 可重试、部分 slot 失败照常进审图；提供单品生图 imagine_product、队列调度 run_queue 及进程重启后的 progress/batch_progress 进度恢复查询。',
  ['service', 'imaging-pipeline', 'state-machine', 'queue', 'progress-tracking'], 'complex',
  '使用 SQLite CAS（UPDATE ... WHERE state=?）防止并发双跑与状态回拽，配合 threading.Lock 管理 _IN_FLIGHT 在途集合。'));
N.push(fn('imaging_queue.py', 'imagine_product', 43, 85,
  '单品生图入口：将 sourced/imaging（重试）商品推进到 review_pending；未知类目等数据性错误经 PermanentError 置 dead，可重试失败留 imaging_error 供结果页重试。',
  ['imaging', 'state-machine', 'error-handling'], 'moderate'));
N.push(fn('imaging_queue.py', '_work', 88, 170,
  '队列工作核心：串行执行文案生成与九宫格套图，逐 slot 回调持久化进度（content/images 两阶段），整品失败停 imaging 留痕、部分失败继续进审图。',
  ['imaging', 'worker', 'progress-tracking'], 'complex'));
N.push(fn('imaging_queue.py', 'run_queue', 173, 186,
  '队列调度入口：拉取本进程 Run 内 sourced 状态商品逐个执行 imagine_product，跳过非本 Run 或 metrics 损坏的数据行。',
  ['queue', 'scheduler', 'batch'], 'moderate'));
N.push(fn('imaging_queue.py', '_save_progress', 189, 202,
  '将 imaging_progress（阶段/完成数/失败数）写入 products.metrics_json，使进度在进程重启后仍可由 HTTP 接口恢复。',
  ['progress-tracking', 'persistence'], 'simple'));
N.push(fn('imaging_queue.py', 'progress', 216, 270,
  '单品生图进度查询：优先读内存批次，缺失时回退 products 表持久化进度并推导 stage/completed/failed，保证页面刷新后的进度契约。',
  ['progress-tracking', 'recovery', 'query'], 'complex'));
N.push(fn('imaging_queue.py', 'batch_progress', 273, 317,
  '批次进度聚合：合并内存批次与 DB 行，对丢失内存批次的商品从持久化进度恢复 partial 完成/失败计数，供审图页顶栏展示。',
  ['progress-tracking', 'aggregation', 'recovery'], 'complex'));
N.push(cls('imaging_queue.py', 'PermanentError', 24, 25,
  '数据性永久失败异常：重试无意义的错误（如未知类目）抛出后商品直接置 dead，区别于可重试的 transient 失败。',
  ['exception', 'error-handling'], 'simple'));

// ===== pipeline.py =====
N.push(file('pipeline.py',
  '全流程状态机与 SQLite 唯一事实源：定义 discovered→scored→sourced→…→done（任何阶段可 dead）的 TRANSITIONS 合法流转表与 products 表 SCHEMA，并提供 init/add/advance/kill/list CLI 命令及 record_review 人工审核写入接口。',
  ['state-machine', 'sqlite', 'cli', 'entry-point', 'data-model'], 'complex',
  '模块级 DB 路径便于测试 monkeypatch 隔离；conn() 上下文管理器统一提交/关闭，是全项目数据访问入口。'));
N.push(fn('pipeline.py', 'conn', 105, 109,
  'SQLite 连接上下文管理器：row_factory 设为 sqlite3.Row，退出时自动提交/回滚并关闭，是全项目数据访问的统一入口。',
  ['database', 'context-manager', 'utility'], 'simple'));
N.push(fn('pipeline.py', '_migrate', 111, 137,
  '建库与增量迁移：执行 SCHEMA 并为历史库补充缺失的列/表，保证旧 pipeline.db 平滑升级。',
  ['database', 'migration'], 'moderate'));
N.push(fn('pipeline.py', 'cmd_init', 144, 148,
  'CLI 子命令 init：初始化数据库（建表 + 增量迁移）。',
  ['cli', 'entry-point'], 'simple'));
N.push(fn('pipeline.py', 'cmd_add', 156, 163,
  'CLI 子命令 add：将候选商品录入为 discovered 状态并写入初始 metrics。',
  ['cli', 'entry-point', 'data-model'], 'simple'));
N.push(fn('pipeline.py', 'cmd_advance', 166, 177,
  'CLI 子命令 advance：按 TRANSITIONS 校验并推进商品状态，非法流转直接报错并附事件备注。',
  ['cli', 'state-machine', 'validation'], 'moderate'));
N.push(fn('pipeline.py', 'cmd_kill', 180, 188,
  'CLI 子命令 kill：将商品置 dead 并记录 death_reason，任何阶段均可执行。',
  ['cli', 'state-machine'], 'simple'));
N.push(fn('pipeline.py', 'cmd_list', 191, 199,
  'CLI 子命令 list：按状态筛选列出商品及其备注信息。',
  ['cli', 'query'], 'simple'));
N.push(fn('pipeline.py', 'record_review', 202, 218,
  '人工审核结果写入：将审图/审核结论落库并按结论推进状态，是人工审核服务器与状态机的正式对接点。',
  ['review', 'state-machine', 'api-handler'], 'moderate'));

// ===== seerfar_client.py =====
N.push(file('seerfar_client.py',
  'Seerfar Open API 薄封装：统一 call() 入口带积分台账、独立日熔断（DAILY_CREDIT_CAP=500）、单 Run 硬上限（10 次）、24h 参数缓存、付费调用 2s 串行限速与 429 有界退避；quota() 免费对账 creditUsed 差值。',
  ['api-client', 'rate-limiting', 'caching', 'cost-control', 'service'], 'complex',
  '按一手文档建模计费语义：HTTP 200 且 code!=200 业务失败仍扣 1 积分禁止重试；HTTP 非 200/异常退预扣积分可安全重试一次。'));
N.push(fn('seerfar_client.py', 'spent_today', 47, 53,
  '汇总当日已消耗积分台账记录，供日熔断阈值判断。',
  ['cost-control', 'query'], 'simple'));
N.push(fn('seerfar_client.py', '_request', 93, 103,
  '底层 HTTP 请求封装：带 API Key 发起 POST 并解析 JSON 响应。',
  ['api-client', 'http'], 'moderate'));
N.push(fn('seerfar_client.py', '_request_with_429_backoff', 116, 127,
  '429 限流退避：按 3s→跨分钟递增等待，最多 3 次有界重试，超限抛出。',
  ['rate-limiting', 'retry', 'backoff'], 'moderate'));
N.push(fn('seerfar_client.py', '_post_with_retry', 130, 139,
  '网络层重试：HTTP 非 200/异常时退还预扣积分后安全重试一次。',
  ['retry', 'error-handling'], 'moderate'));
N.push(fn('seerfar_client.py', 'call', 142, 165,
  '统一调用入口：熔断/Run 配额检查→参数缓存命中→预扣积分→限速调用→计费台账记录与 quota 对账，是所有 Seerfar 数据获取的咽喉。',
  ['api-client', 'cost-control', 'caching'], 'complex'));
N.push(fn('seerfar_client.py', 'quota', 168, 170,
  '免费查询 creditUsed 配额，用于调用前后差值对账（不记账、不熔断）。',
  ['api-client', 'cost-control'], 'simple'));
N.push(fn('seerfar_client.py', 'product_report', 173, 175,
  '商品池报表查询便捷封装（productReport/search/ozon，10 积分/次），带 run_id 供 Run 级配额计数。',
  ['api-client', 'utility'], 'simple'));
N.push(cls('seerfar_client.py', 'CreditFuseError', 43, 44,
  '积分熔断异常：日消耗超 DAILY_CREDIT_CAP 或单 Run 调用超 max_run_calls 时抛出。',
  ['exception', 'cost-control'], 'simple'));

// ===== select_from_pool.py =====
N.push(file('select_from_pool.py',
  '品级选品模块：对目标叶子类目切片调用 Seerfar 商品池（weight/price/reviewCount 硬约束下推服务端）→ check_record 兜底硬过滤 → run 内 + products 表 sku 去重 → LLM 之外的确定性评分 → data/runs/<run_id>/ 落盘 candidates.json 等产物；approve 将人工确认候选入库推进为 scored 并生成 sourcing 任务。',
  ['data-pipeline', 'selection', 'filtering', 'deduplication', 'service'], 'complex',
  'Run 目录隔离替代全局日期文件；本模块使用已购响应做确定性评分，LLM 不参与数值计算。'));
N.push(fn('select_from_pool.py', 'build_body', 32, 49,
  '组装 Seerfar 请求体：weight/price/reviewCount/categoryIds 全部下推服务端（过滤不额外计费），支持可选毛利润率与退货率下推过滤。',
  ['request-building', 'filtering', 'api-client'], 'moderate'));
N.push(fn('select_from_pool.py', 'batches', 52, 54,
  '将叶子类目 id 列表按 BATCH=50 切片的生成器，控制单次调用批量。',
  ['utility', 'batching'], 'simple'));
N.push(fn('select_from_pool.py', 'to_candidate', 57, 75,
  '将 Seerfar record 归一化为候选 dict 契约（ozonId/title/价格/销量/评论/类目路径/图片等），供评分、去重与落盘统一使用。',
  ['data-model', 'normalization'], 'moderate'));
N.push(fn('select_from_pool.py', '_check_with_filters', 78, 93,
  '携带用户自定义过滤参数调用 check_record，返回是否通过及全部失败原因，供硬过滤与拒绝留痕。',
  ['filtering', 'validation'], 'moderate'));
N.push(fn('select_from_pool.py', 'evaluate_records', 96, 114,
  '对一批 records 逐条硬过滤并转候选，返回通过/拒绝两组结果，拒绝记录附带原因供 trace 留痕。',
  ['filtering', 'selection'], 'moderate'));
N.push(fn('select_from_pool.py', 'filter_records', 117, 118,
  '按用户过滤参数筛选 records 的薄封装。',
  ['filtering', 'utility'], 'simple'));
N.push(fn('select_from_pool.py', 'run', 128, 175,
  '选品主流程：分批调用 product_report → evaluate_records 硬过滤 → run 内与 DB 已有 ozon_id 去重 → ranking.rank_candidates 评分 → 截断 limit → 写 Run 目录产物与候选 trace。',
  ['data-pipeline', 'selection', 'deduplication'], 'complex'));
N.push(fn('select_from_pool.py', 'approve', 178, 218,
  '人工确认入选：跳过已存在活跃/死亡品后入库为 scored，仅推进人工勾选的 checked 子集，并为新入库品生成 sourcing 任务。',
  ['review', 'state-machine', 'task-generation'], 'complex'));

// ===== selection_policy.py =====
N.push(file('selection_policy.py',
  '选品硬约束边界：定义 weight≤500g、300–5000₽、upDays≥30、reviewCount≥10、必须 crossBorderSellable 等阈值常量，以及 docs/m.docx 八大禁售组转中文类目路径关键词黑名单；check_record 逐条校验并输出 Decision(ok, reasons)。',
  ['validation', 'business-rules', 'filtering', 'config'], 'moderate',
  '阈值全部来自 user-decided 决议并注释溯源；一级类目禁售用前缀匹配自动覆盖全部子类目，美容组因过宽未纳入待裁决。'));
N.push(fn('selection_policy.py', 'check_record', 53, 84,
  '单条商品硬过滤：校验重量/价格/上架天数/评论数/跨境可售/退货率缺失按通过，及禁售类目黑名单匹配，返回携带全部拒绝原因的 Decision。',
  ['validation', 'business-rules', 'filtering'], 'moderate'));
N.push(cls('selection_policy.py', 'Decision', 48, 50,
  'check_record 的返回契约 dataclass：ok 表示是否通过，reasons 汇总全部拒绝原因（通过时为空）。',
  ['data-model', 'contract'], 'simple'));

// ===== source_research.py =====
N.push(file('source_research.py',
  '用户确认后的单品图文重搜模块：仅允许 scored/sourced 商品重新找货，跨进程判定 running 残留（owner_pid 存活检测），搜索期间 _ACTIVE 占用防并发；失败保留原选源写错误留痕，成功原子落盘结果等待用户重新选源。',
  ['service', 'search', 'concurrency', 'state-machine'], 'complex',
  '结果用 .tmp + replace 原子写盘；owner_pid + 进程内 _ACTIVE 集合双重判定运行态，处理 PID 复用边界。'));
N.push(fn('source_research.py', '_running', 39, 53,
  '运行态判定：本进程查 _ACTIVE 集合，跨进程按 owner_pid 是否存活判断，容忍非法/陈旧 owner 值。',
  ['concurrency', 'process'], 'moderate'));
N.push(fn('source_research.py', 'status', 56, 69,
  '查询单品重搜状态：无记录/运行中/已完成/失败四态归一，供结果页展示与刷新。',
  ['query', 'state-machine'], 'moderate'));
N.push(fn('source_research.py', 'start', 72, 107,
  '发起重搜入口：校验商品状态与在途/下游冲突（抛 SourceSearchConflict），原子写 running 记录后由后台线程执行搜索，防止生图占用品被回拽。',
  ['concurrency', 'validation', 'state-machine'], 'complex'));
N.push(fn('source_research.py', '_search', 120, 167,
  '后台搜索执行体：调用 sourcing_agent.search_trace 图搜，成功原子写结果、失败 _fail 留痕且不替换原货源，结束后释放 _ACTIVE。',
  ['search', 'error-handling', 'concurrency'], 'complex'));
N.push(cls('source_research.py', 'SourceSearchConflict', 19, 20,
  '商品正在处理或已进入下游时抛出的重搜冲突异常，阻止并发/回拽操作。',
  ['exception', 'error-handling'], 'simple'));

// ===== tests/test_image_progress_http.py =====
N.push(file('tests/test_image_progress_http.py',
  '契约测试：验证进程重启与页面刷新（内存批次丢失）后，队列与单品生图进度仍能从 HTTP 接口正确恢复，完成/失败计数不丢失。',
  ['test', 'progress-tracking', 'http', 'recovery'], 'simple'));
N.push(fn('tests/test_image_progress_http.py', 'test_queue_and_product_progress_survive_missing_in_memory_batch', 9, 38,
  '构造 review_pending/imaging 两种商品并清空内存批次（RS._BATCH={}），断言 batch/progress 接口从持久化指标恢复 3/9 完成、1 失败及在途 imaging 态。',
  ['test', 'recovery', 'progress-tracking'], 'moderate'));

// ===== tests/test_imaging_queue.py =====
N.push(file('tests/test_imaging_queue.py',
  '生图队列契约测试：覆盖 sourced→文案→套图→review_pending 串行推进、0 图可重试、未知类目永久死亡、CAS 并发保护与状态回拽防护、在途双提交拒绝、内容/套图阶段进度持久化、部分 slot 失败继续与重试不复用上次失败。',
  ['test', 'imaging', 'state-machine', 'concurrency'], 'complex'));
N.push(fn('tests/test_imaging_queue.py', 'env', 18, 70,
  '环境夹具：隔离 DB、伪造 leaf 类目/文案 worker/生图 worker 与 1688 详情抓取，构造标准 sourced 商品并记录 worker 调用。',
  ['test', 'fixture'], 'complex'));
N.push(fn('tests/test_imaging_queue.py', 'test_imagine_product_advances_to_review_pending', 73, 89,
  '断言 imagine_product 成功后商品推进 review_pending、生成 9 图并留下事件轨迹。',
  ['test'], 'moderate'));
N.push(fn('tests/test_imaging_queue.py', 'test_imagine_product_zero_slots_stays_imaging_and_retryable', 92, 117,
  '断言 0 图产出时商品停留 imaging（可重试）而非死亡，并保留错误信息。',
  ['test', 'error-handling'], 'moderate'));
N.push(fn('tests/test_imaging_queue.py', 'test_imagine_product_rejects_wrong_state', 120, 126,
  '断言非 sourced/imaging 状态的商品拒绝进入生图。',
  ['test', 'validation'], 'simple'));
N.push(fn('tests/test_imaging_queue.py', 'test_imagine_product_unknown_category_dies_permanently', 129, 144,
  '断言未知叶子类目按数据性永久失败（PermanentError）置 dead 且不重试。',
  ['test', 'error-handling'], 'moderate'));
N.push(fn('tests/test_imaging_queue.py', 'test_need_confirm_spec_flagged_for_review', 147, 163,
  '断言文案 worker 返回 need_confirm 标记时商品仍进 review_pending 并携带需确认标记。',
  ['test', 'review'], 'moderate'));
N.push(fn('tests/test_imaging_queue.py', 'test_run_queue_serial_only_own_run_sourced', 166, 189,
  '断言 run_queue 串行处理且只拉取本 Run 的 sourced 商品。',
  ['test', 'queue'], 'moderate'));
N.push(fn('tests/test_imaging_queue.py', 'test_concurrent_state_change_not_pulled_back_to_review', 192, 207,
  '断言 CAS 推进防止并发下已上架/下游商品被拽回 review 状态。',
  ['test', 'concurrency', 'state-machine'], 'moderate'));
N.push(fn('tests/test_imaging_queue.py', 'test_double_submit_rejected_while_in_flight', 210, 223,
  '断言同一商品生图在途时二次提交被拒绝。',
  ['test', 'concurrency'], 'simple'));
N.push(fn('tests/test_imaging_queue.py', 'test_run_queue_skips_corrupt_metrics_row', 226, 235,
  '断言 metrics_json 损坏的商品行被跳过而不中断队列。',
  ['test', 'error-handling'], 'simple'));
N.push(fn('tests/test_imaging_queue.py', 'test_advance_cas_refuses_wrong_current_state', 238, 250,
  '断言 _advance 的 CAS 语义：当前态不符时拒绝推进且不写事件。',
  ['test', 'concurrency'], 'simple'));
N.push(fn('tests/test_imaging_queue.py', 'test_content_stage_progress_persisted_before_images', 253, 269,
  '断言文案阶段进度先于套图阶段持久化，重启后可恢复。',
  ['test', 'progress-tracking'], 'moderate'));
N.push(fn('tests/test_imaging_queue.py', 'test_slot_progress_persisted_mid_run_and_after_completion', 272, 312,
  '断言每个 slot 完成即落盘进度，跑完后 completed/total 与产出图数一致。',
  ['test', 'progress-tracking'], 'complex'));
N.push(fn('tests/test_imaging_queue.py', 'test_partial_slot_failure_keeps_going_and_counts', 315, 346,
  '断言部分 slot 失败不中断整批，失败计入 progress 且商品仍进 review_pending。',
  ['test', 'error-handling'], 'moderate'));
N.push(fn('tests/test_imaging_queue.py', 'test_retry_interruption_does_not_reuse_previous_failure', 349, 366,
  '断言中断重试不复用上次的失败计数，进度从零重新累计。',
  ['test', 'recovery'], 'moderate'));

// ===== tests/test_seerfar_client.py =====
N.push(file('tests/test_seerfar_client.py',
  'seerfar_client 契约测试：mock urlopen 零积分消耗，对齐一手文档验证计费/退积分语义、缓存命中、日/Run 熔断、业务失败扣 1 积分不重试、HTTP 错误重试一次、quota 免费不记账、429 有界退避与付费调用 2s 限速。',
  ['test', 'api-client', 'cost-control', 'rate-limiting'], 'moderate'));
N.push(fn('tests/test_seerfar_client.py', 'db', 22, 27,
  '夹具：隔离 pipeline.db 并初始化 schema。',
  ['test', 'fixture'], 'simple'));
N.push(fn('tests/test_seerfar_client.py', 'make_response', 30, 37,
  '夹具辅助：构造带 JSON body 的假 HTTP 响应。',
  ['test', 'fixture'], 'simple'));
N.push(fn('tests/test_seerfar_client.py', 'ok_payload', 40, 42,
  '夹具辅助：生成 code=200 的成功业务负载。',
  ['test', 'fixture'], 'simple'));
N.push(fn('tests/test_seerfar_client.py', 'patch_urlopen', 45, 56,
  '夹具：替换 urllib.urlopen 并按脚本化响应序列返回，同时清空缓存与限速状态。',
  ['test', 'fixture', 'mock'], 'moderate'));
N.push(fn('tests/test_seerfar_client.py', 'test_success_records_credits_and_returns_data', 59, 66,
  '断言成功调用记录预扣积分并返回数据。',
  ['test'], 'simple'));
N.push(fn('tests/test_seerfar_client.py', 'test_cache_hit_skips_second_call', 69, 74,
  '断言相同 endpoint+body 在 24h 内命中缓存，第二次调用不发 HTTP 不扣费。',
  ['test', 'caching'], 'simple'));
N.push(fn('tests/test_seerfar_client.py', 'test_daily_fuse', 77, 80,
  '断言当日积分消耗超 DAILY_CREDIT_CAP 后拒绝调用并抛 CreditFuseError。',
  ['test', 'cost-control'], 'simple'));
N.push(fn('tests/test_seerfar_client.py', 'test_run_fuse_counts_calls', 83, 88,
  '断言单 Run 调用次数超 max_run_calls 后熔断。',
  ['test', 'cost-control'], 'simple'));
N.push(fn('tests/test_seerfar_client.py', 'test_business_failure_no_retry_logs_one_credit', 91, 97,
  '断言 HTTP 200 且 code!=200 的业务失败记 1 积分且不重试。',
  ['test', 'cost-control'], 'simple'));
N.push(fn('tests/test_seerfar_client.py', 'test_http_error_retries_once', 100, 107,
  '断言 HTTP 错误退预扣积分后安全重试一次并成功。',
  ['test', 'retry'], 'simple'));
N.push(fn('tests/test_seerfar_client.py', 'test_quota_free_and_unlogged', 110, 115,
  '断言 quota 调用免费、不记积分台账、不受熔断限制。',
  ['test', 'cost-control'], 'simple'));
N.push(fn('tests/test_seerfar_client.py', 'test_429_backs_off_then_succeeds', 118, 130,
  '断言 429 触发退避等待后重试成功。',
  ['test', 'rate-limiting'], 'moderate'));
N.push(fn('tests/test_seerfar_client.py', 'test_429_persistent_raises_after_bounded_backoff', 133, 141,
  '断言持续 429 在有界 3 次退避后抛出而非无限等待。',
  ['test', 'rate-limiting'], 'simple'));
N.push(fn('tests/test_seerfar_client.py', 'test_paid_calls_paced', 144, 152,
  '断言串行付费调用间隔不低于 2 秒。',
  ['test', 'rate-limiting'], 'simple'));
N.push(fn('tests/test_seerfar_client.py', 'test_quota_429_backoff', 155, 162,
  '断言 quota 遇 429 同样走退避且不计入付费限速。',
  ['test', 'rate-limiting'], 'simple'));

// ===== tests/test_select_from_pool.py =====
N.push(file('tests/test_select_from_pool.py',
  'select_from_pool 契约测试：mock seerfar_client 零积分，验证过滤条件下推请求体、类目批次切分、策略过滤与去重、候选契约形状、Run 目录落盘、max_calls 上限，以及 approve 入库推进 scored/生成 sourcing 任务/跳过已有与死亡品/只处理勾选子集。',
  ['test', 'selection', 'filtering', 'deduplication'], 'moderate'));
N.push(fn('tests/test_select_from_pool.py', 'rec', 17, 25,
  '夹具辅助：构造合法基线商品 record（可覆盖 weight/price/类目路径等字段）。',
  ['test', 'fixture'], 'simple'));
N.push(fn('tests/test_select_from_pool.py', 'db', 29, 34,
  '夹具：隔离 pipeline.db 并初始化 schema。',
  ['test', 'fixture'], 'simple'));
N.push(fn('tests/test_select_from_pool.py', 'test_build_body_pushes_filters_down', 37, 44,
  '断言请求体将 weight/price/reviewCount/categoryIds 全部下推服务端。',
  ['test', 'filtering'], 'simple'));
N.push(fn('tests/test_select_from_pool.py', 'test_batches_split', 47, 48,
  '断言叶子类目按 50 个一批切分。',
  ['test', 'batching'], 'simple'));
N.push(fn('tests/test_select_from_pool.py', 'test_filter_records_policy_and_run_dedup', 51, 55,
  '断言 filter_records 应用策略过滤并在 run 内去重。',
  ['test', 'filtering'], 'simple'));
N.push(fn('tests/test_select_from_pool.py', 'test_to_candidate_contract', 58, 70,
  '断言 record → candidate 的字段契约（ozonId/价格/类目路径/图片等）。',
  ['test', 'data-model'], 'moderate'));
N.push(fn('tests/test_select_from_pool.py', 'test_run_dedups_existing_products_and_writes_run_dir', 73, 97,
  '断言 run 跳过 DB 已有 ozon_id、写 Run 目录 candidates.json/shortlist.md 等产物。',
  ['test', 'deduplication'], 'complex'));
N.push(fn('tests/test_select_from_pool.py', 'test_run_respects_max_calls', 100, 110,
  '断言 run 尊重 max_run_calls 上限，超限停止拉取。',
  ['test', 'cost-control'], 'moderate'));
N.push(fn('tests/test_select_from_pool.py', 'test_approve_inserts_and_advances_to_scored', 120, 133,
  '断言 approve 将入选品入库并推进 scored。',
  ['test', 'state-machine'], 'moderate'));
N.push(fn('tests/test_select_from_pool.py', 'test_approve_skips_existing_active_and_dead', 136, 149,
  '断言 approve 跳过已存在活跃与死亡品，不重复入库。',
  ['test', 'deduplication'], 'moderate'));
N.push(fn('tests/test_select_from_pool.py', 'test_approve_generates_sourcing_tasks_for_inserted', 152, 157,
  '断言 approve 为新入库品生成 sourcing 任务文件。',
  ['test', 'task-generation'], 'simple'));
N.push(fn('tests/test_select_from_pool.py', 'test_approve_only_inserts_checked_subset', 160, 171,
  '断言 approve 只入库/推进用户勾选的子集。',
  ['test', 'review'], 'moderate'));
N.push(fn('tests/test_select_from_pool.py', 'test_build_body_pushes_margin_and_return_filters', 174, 179,
  '断言设置毛利润率/退货率过滤时正确下推请求体。',
  ['test', 'filtering'], 'simple'));
N.push(fn('tests/test_select_from_pool.py', 'test_build_body_omits_margin_and_return_when_unset', 182, 186,
  '断言未设置过滤时请求体不含相应字段。',
  ['test', 'filtering'], 'simple'));

// ===== tests/test_selection_flow.py =====
N.push(file('tests/test_selection_flow.py',
  '端到端选品流程契约测试（Seerfar Mock）：验证用户自定义过滤条件进入现有 run 流程并生效候选上限，以及同一商品跨类目批次去重。',
  ['test', 'selection', 'e2e', 'deduplication'], 'simple'));
N.push(fn('tests/test_selection_flow.py', 'test_run_applies_custom_filters_and_candidate_limit', 22, 50,
  '断言自定义价格/重量过滤与候选上限在完整 run 流程中生效。',
  ['test', 'filtering'], 'moderate'));
N.push(fn('tests/test_selection_flow.py', 'test_run_deduplicates_same_product_across_category_batches', 53, 66,
  '断言同一商品出现在多个类目批次时只保留一条候选。',
  ['test', 'deduplication'], 'moderate'));

// ===== tests/test_selection_policy.py =====
N.push(file('tests/test_selection_policy.py',
  'selection_policy 边界契约测试：fixture 对齐 Seerfar productReport/search/ozon 实测形状，覆盖重量/价格/上架天数/评论数/跨境必选/退货率缺失按通过等边界，以及八大禁售组逐项断言（含服装子类目、运动营养、活体与数字商品）与美容白名单。',
  ['test', 'validation', 'business-rules', 'filtering'], 'moderate'));
N.push(fn('tests/test_selection_policy.py', 'rec', 13, 22,
  '夹具辅助：构造轻件、跨境可售、价格/上架天数/评论数全部达标的合法基线 record。',
  ['test', 'fixture'], 'simple'));
N.push(fn('tests/test_selection_policy.py', 'cat', 25, 27,
  '夹具辅助：按中文类目路径构造 categoryInfo。',
  ['test', 'fixture'], 'simple'));
N.push(fn('tests/test_selection_policy.py', 'test_weight_boundary', 32, 35, '断言重量 500g 边界（≤ 通过、> 拒绝）。', ['test'], 'simple'));
N.push(fn('tests/test_selection_policy.py', 'test_price_boundary', 38, 43, '断言 300–5000₽ 价格边界。', ['test'], 'simple'));
N.push(fn('tests/test_selection_policy.py', 'test_updays_and_reviewcount', 46, 50, '断言上架天数≥30 与评论数≥10 边界。', ['test'], 'simple'));
N.push(fn('tests/test_selection_policy.py', 'test_cross_border_required', 53, 58, '断言 crossBorderSellable 必须为 True。', ['test'], 'simple'));
N.push(fn('tests/test_selection_policy.py', 'test_return_rate_missing_passes', 61, 62, '断言 returnCancellationRate 缺失按通过（user-decided Q11）。', ['test'], 'simple'));
N.push(fn('tests/test_selection_policy.py', 'test_banned_supplements', 67, 69, '断言膳食补充剂禁售。', ['test'], 'simple'));
N.push(fn('tests/test_selection_policy.py', 'test_banned_sports_nutrition', 72, 73, '断言运动营养/补剂禁售（组七）。', ['test'], 'simple'));
N.push(fn('tests/test_selection_policy.py', 'test_banned_tobacco', 76, 77, '断言烟草/电子烟禁售。', ['test'], 'simple'));
N.push(fn('tests/test_selection_policy.py', 'test_banned_weapon', 80, 81, '断言武器/刀具类禁售。', ['test'], 'simple'));
N.push(fn('tests/test_selection_policy.py', 'test_banned_battery', 84, 85, '断言锂电池/电池类禁售（物流高风险）。', ['test'], 'simple'));
N.push(fn('tests/test_selection_policy.py', 'test_banned_liquid_perfume', 88, 89, '断言液体/香水类禁售。', ['test'], 'simple'));
N.push(fn('tests/test_selection_policy.py', 'test_banned_infant_food', 92, 93, '断言婴幼儿食品禁售（需资质）。', ['test'], 'simple'));
N.push(fn('tests/test_selection_policy.py', 'test_banned_fireworks', 96, 97, '断言烟花/烟火禁售。', ['test'], 'simple'));
N.push(fn('tests/test_selection_policy.py', 'test_banned_live_and_digital', 100, 102, '断言活体动植物与数字商品禁售。', ['test'], 'simple'));
N.push(fn('tests/test_selection_policy.py', 'test_banned_apparel_with_subcategories', 107, 111, '断言服装一级类目全禁且前缀匹配覆盖全部子类目。', ['test'], 'simple'));
N.push(fn('tests/test_selection_policy.py', 'test_allowed_beauty', 114, 116, '断言美容卫生保健类（如面膜）未被误杀，允许通过。', ['test'], 'simple'));
N.push(fn('tests/test_selection_policy.py', 'test_banned_top_level_with_subcategories', 119, 135, '断言各一级禁售类目（电子产品/食品/药店等）连同深层子类目路径一并拒绝。', ['test'], 'moderate'));
N.push(fn('tests/test_selection_policy.py', 'test_reasons_empty_on_pass_nonempty_on_fail', 138, 140, '断言 Decision.reasons 通过时为空、拒绝时非空。', ['test', 'contract'], 'simple'));

// ===== tests/test_source_research.py =====
N.push(file('tests/test_source_research.py',
  '单品重搜用户边界测试：覆盖确认后保留兄弟节点并要求重新选源、失败保留原选源并报告、禁止回拽下游/生图占用品、中断搜索刷新不重复外呼、已完成图搜批次不遮蔽新选品、终态结果在 worker 释放前不能重复启动。',
  ['test', 'search', 'concurrency', 'state-machine'], 'complex'));
N.push(fn('tests/test_source_research.py', 'source_run', 16, 41,
  '夹具：隔离 DB/data 目录并搭起 review_server 环境，构造带选源结果的 scored 商品。',
  ['test', 'fixture'], 'moderate'));
N.push(fn('tests/test_source_research.py', 'request', 44, 55,
  '夹具辅助：向 review_server Handler 发起编码后的 POST 请求并返回响应。',
  ['test', 'fixture', 'http'], 'moderate'));
N.push(fn('tests/test_source_research.py', 'test_confirmed_research_keeps_siblings_and_requires_new_source_choice', 58, 108,
  '断言确认重搜后兄弟节点保留、原选源被清空且必须重新选源才能继续下游。',
  ['test', 'search'], 'complex'));
N.push(fn('tests/test_source_research.py', 'test_failed_research_preserves_original_choices_and_reports_failure', 111, 132,
  '断言重搜失败保留原选源记录并向用户报告失败原因。',
  ['test', 'error-handling'], 'moderate'));
N.push(fn('tests/test_source_research.py', 'test_research_cannot_rewind_downstream_or_imaging_reserved_product', 135, 146,
  '断言下游已推进或生图占用（IQ._IN_FLIGHT）的商品拒绝重搜。',
  ['test', 'concurrency'], 'moderate'));
N.push(fn('tests/test_source_research.py', 'test_refresh_reports_interrupted_search_without_repeating_external_requests', 149, 161,
  '断言搜索中断后刷新页面如实报告状态且不重复发起外部请求。',
  ['test', 'recovery'], 'moderate'));
N.push(fn('tests/test_source_research.py', 'test_completed_image_batch_does_not_hide_newly_reselected_product', 165, 175,
  '断言已完成图搜批次不会遮蔽重新选源后的商品状态。',
  ['test', 'state-machine'], 'moderate'));
N.push(fn('tests/test_source_research.py', 'test_terminal_result_cannot_start_again_before_previous_worker_releases', 178, 189,
  '断言上一 worker 未释放 _ACTIVE 前，终态结果不能再次启动重搜。',
  ['test', 'concurrency'], 'moderate'));

// ---------- edges ----------
const E = [];
const ids = new Set(N.map(n => n.id));
const subNodes = N.filter(n => n.type === 'function' || n.type === 'class');

// contains: file → every sub-node
for (const n of subNodes) E.push({ source: `file:${n.filePath}`, target: n.id, type: 'contains', direction: 'forward', weight: 1.0 });

// exports: file → public (non-underscore) symbols, production files only
for (const n of subNodes) {
  const isPublic = !n.name.startsWith('_');
  const isProduction = !n.filePath.startsWith('tests/');
  if (isPublic && isProduction) E.push({ source: `file:${n.filePath}`, target: n.id, type: 'exports', direction: 'forward', weight: 0.8 });
}

// imports: 1:1 from batchImportData
for (const [src, targets] of Object.entries(importData)) {
  for (const t of targets) E.push({ source: `file:${src}`, target: `file:${t}`, type: 'imports', direction: 'forward', weight: 0.7 });
}

// tested_by: production → test (test imports the production module)
const testedBy = [
  ['imaging_queue.py', ['tests/test_image_progress_http.py', 'tests/test_imaging_queue.py', 'tests/test_source_research.py']],
  ['pipeline.py', ['tests/test_image_progress_http.py', 'tests/test_imaging_queue.py', 'tests/test_seerfar_client.py', 'tests/test_select_from_pool.py', 'tests/test_selection_flow.py', 'tests/test_source_research.py']],
  ['seerfar_client.py', ['tests/test_seerfar_client.py']],
  ['select_from_pool.py', ['tests/test_select_from_pool.py', 'tests/test_selection_flow.py']],
  ['selection_policy.py', ['tests/test_selection_policy.py']],
  ['source_research.py', ['tests/test_source_research.py']],
];
for (const [prod, tests] of testedBy) for (const t of tests) E.push({ source: `file:${prod}`, target: `file:${t}`, type: 'tested_by', direction: 'forward', weight: 0.5 });

// calls: grounded cross-file calls (verified in source / neighborMap symbols)
E.push({ source: 'function:imaging_queue.py:_work', target: 'function:image_worker.py:generate_slots', type: 'calls', direction: 'forward', weight: 0.8 });
E.push({ source: 'function:select_from_pool.py:run', target: 'function:seerfar_client.py:product_report', type: 'calls', direction: 'forward', weight: 0.8 });
E.push({ source: 'function:select_from_pool.py:run', target: 'function:ranking.py:rank_candidates', type: 'calls', direction: 'forward', weight: 0.8 });
E.push({ source: 'function:source_research.py:_search', target: 'function:sourcing_agent.py:search_trace', type: 'calls', direction: 'forward', weight: 0.8 });

// ---------- tag normalization (spec: 3-5 tags) ----------
for (const n of N) {
  if (n.tags.length >= 3) continue;
  const pad = n.filePath.startsWith('tests/') ? ['contract', 'verification'] : ['implementation', 'core-logic'];
  for (const t of pad) { if (n.tags.length >= 3) break; if (!n.tags.includes(t)) n.tags.push(t); }
}

// ---------- self-checks ----------
const importSum = Object.values(importData).reduce((a, v) => a + v.length, 0);
const emittedImports = E.filter(e => e.type === 'imports').length;
if (importSum !== emittedImports) throw new Error(`imports mismatch: expected ${importSum}, emitted ${emittedImports}`);
const dup = ids.size !== N.length;
if (dup) throw new Error('duplicate node ids');
for (const e of E) if (e.source === e.target) throw new Error(`self edge: ${e.source}`);
for (const n of N) {
  if (!n.id || !n.type || !n.name || !n.summary || !Array.isArray(n.tags) || n.tags.length < 3 || !n.complexity) throw new Error(`bad node: ${n.id}`);
}

// ---------- partition (alphabetical, ceil(13/3)=5 per part) ----------
const paths = [...new Set(N.map(n => n.filePath))].sort();
const parts = 3;
const perPart = Math.ceil(paths.length / parts);
const groups = [];
for (let i = 0; i < parts; i++) groups.push(new Set(paths.slice(i * perPart, (i + 1) * perPart)));
groups.forEach((g, i) => {
  const nodes = N.filter(n => g.has(n.filePath));
  const nodeIds = new Set(nodes.map(n => n.id));
  const knownPaths = new Set([...Object.keys(importData), ...Object.values(importData).flat(),
    ...batch.neighborMap ? Object.entries(batch.neighborMap).flatMap(([k, ns]) => [k, ...ns.map(n => n.path)]) : []]);
  const neighborSyms = new Map();
  for (const [, ns] of Object.entries(batch.neighborMap || {})) for (const nb of ns) neighborSyms.set(nb.path, new Set(nb.symbols));
  const edges = E.filter(e => nodeIds.has(e.source));
  for (const e of edges) {
    const okT = nodeIds.has(e.target)
      || (e.target.startsWith('file:') && knownPaths.has(e.target.slice(5)))
      || ((e.target.startsWith('function:') || e.target.startsWith('class:'))
        && (() => { const rest = e.target.split(':')[1]; const sym = e.target.split(':').slice(2).join(':'); return neighborSyms.get(rest)?.has(sym); })());
    if (!okT) throw new Error(`edge target unresolved: ${e.source} -> ${e.target}`);
  }
  fs.writeFileSync(`.ua/intermediate/batch-3-part-${i + 1}.json`, JSON.stringify({ nodes, edges }, null, 1));
  console.log(`part ${i + 1}: files=[${[...g].join(', ')}] nodes=${nodes.length} edges=${edges.length}`);
});
console.log(`TOTAL nodes=${N.length} edges=${E.length} (imports=${emittedImports}/${importSum})`);
