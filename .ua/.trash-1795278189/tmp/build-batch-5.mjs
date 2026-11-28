import fs from "node:fs";

const F = (path, name, summary, tags, complexity, languageNotes) => {
  const n = { id: `file:${path}`, type: "file", name, filePath: path, summary, tags, complexity };
  if (languageNotes) n.languageNotes = languageNotes;
  return n;
};
const FN = (path, name, s, e, summary, tags, complexity) =>
  ({ id: `function:${path}:${name}`, type: "function", name, filePath: path, lineRange: [s, e], summary, tags, complexity });
const CL = (path, name, s, e, summary, tags, complexity) =>
  ({ id: `class:${path}:${name}`, type: "class", name, filePath: path, lineRange: [s, e], summary, tags, complexity });
const E = (source, target, type, weight) => ({ source, target, type, direction: "forward", weight });

const nodes = [];
const edges = [];

// ---------- file nodes ----------
nodes.push(
F("config.py","config.py","统一配置模块：启动时从项目根目录的 .env 读取全部外部凭证与端点（阿里百炼、Ozon API、SeerFar、阿里云 OSS、packy/seedream 生图服务），以模块级常量暴露给全项目，.env 不进 git。",["configuration","credentials","environment","utility"],"simple","用 os.environ.setdefault 保证真实环境变量优先于 .env 文件，可选键以 .get 提供默认值。"),
F("content_agent.py","content_agent.py","内容 agent：单次调用阿里百炼 LLM（qwen-plus）将商品信息分析为 Ozon 商品卡内容规格（content spec JSON），含四段分析链、俄语标题/描述/hashtag 与 8 个出图方向；配禁忌词与数字溯源机械校验闸（validate），品类词与徽章数字机械填充不经 LLM 想象。",["service","llm","content-generation","validation","pipeline"],"complex","系统提示词以长字符串内嵌领域规则并强制严格 JSON 输出；禁忌词用词边界正则做机械校验，不依赖 LLM 自觉。"),
F("dimensions.py","dimensions.py","从 1688 供应商营销图 OCR 提取真实尺寸标注（qwen3-vl-plus 视觉模型），作为 slot7 尺寸图数字溯源闸的采信来源（商家自填级别）；失败或无标注返回空串供调用方降级。",["utility","ocr","vision-llm","data-extraction"],"moderate"),
F("image_worker.py","image_worker.py","AI 生图 worker：以 1688 货源主图为参考，按 content spec 生成 9 张 Ozon 套图（slot1 信息图主图 + slot2–9 方向图），支持 packy(gpt-image-2 edits)/seedream/qwen 三后端与 qwen-v2 中文硬约束模板，含 600s 超时、瞬时错误重试与 slots-report 成本报告。",["service","image-generation","api-client","retry-logic","worker"],"complex","姿态锁（IDENTITY_LOCK/POSE_LOCK）保证产品外形与姿态跟随参考图；文字直渲规则要求只渲染给定俄语文案并清除参考图上的水印文字。"),
F("tests/test_imaging_progress.py","test_imaging_progress.py","imaging_queue 进度与批次恢复的单元测试：验证 progress/batch_progress 对旧格式、损坏 JSON、零分母、中断批次的容错，以及 generate_slots 回调计数（含失败 slot、回调异常不被吞成模型错误）。",["test","progress-tracking","fault-tolerance"],"moderate"),
F("tests/test_packy_content.py","test_packy_content.py","content_agent（packy-v1 规格）的单元测试：validate 的禁忌词/数字溯源/八方向/主图卡数/十六进制颜色/描述长度等机械闸，apply_mechanical 的品类词与徽章填充，及 llm_spec 单次调用结构化输出。",["test","validation","llm","content-spec"],"moderate"),
F("tests/test_packy_image.py","test_packy_image.py","image_worker HTTP 层与提示词构建的单元测试：拦截 urllib 验证 packy edits multipart、seedream 与 qwen JSON 载荷、b64 解码、瞬时错误重试一次而 4xx 永久错误不重试，及 generate_slots 部分失败、--only 合并报告与旧版 spec 拒绝。",["test","api-client","retry-logic","http-mock"],"moderate"),
F("tests/test_qwen_v2.py","test_qwen_v2.py","qwen-v2 新模板路径的单元测试：parse_dims 解析、动态方向 spec 校验（size_slot_reserved 时产 8 方向、场景≥3）、数字溯源闸、apply_mechanical 自动补尺寸槽、ensure_intro 回退及中文姿态锁/负向提示词等生图约束。",["test","prompt-template","validation","image-generation"],"moderate"),
F("tests/test_review_copy_model.py","test_review_copy_model.py","content_agent 文案链路的模型行为测试：拦截 HTTP 验证 tags/description/rich copy 各自的单次调用、真实像素输入与来源上下文注入，确保 LLM 输出无效或编造数字时抛错且不泄漏原始响应、不伪造文案。",["test","llm","anti-hallucination","http-mock"],"moderate")
);

// ---------- function/class nodes ----------
const sub = [];
// config.py
sub.push({ n: FN("config.py","_load",5,11,"逐行解析项目根目录 .env（跳过注释与空行），用 setdefault 注入环境变量，真实环境变量优先于文件值。",["configuration","parser"],"simple"), exp: false });
// content_agent.py
sub.push({ n: FN("content_agent.py","banned_in",35,43,"扫描俄语文本中的 Ozon 过审禁忌词（绝对化/价格/折扣/联系方式等），топ 按词边界匹配避免误伤 Автоподача 等词；命中返回该词，无则 None。",["validation","banned-words","utility"],"simple"), exp: true });
sub.push({ n: FN("content_agent.py","_bailian_chat",84,106,"调用阿里百炼 chat completions 接口发送消息并解析严格 JSON 输出，是内容 agent 所有 LLM 调用的统一入口。",["llm","api-client","utility"],"moderate"), exp: false });
sub.push({ n: FN("content_agent.py","_norm_hashtags",109,126,"清洗 LLM 产出的俄语 hashtag：补 # 前缀、小写化、空格转下划线、去重并限制 3–5 个，不符合规则的垃圾标签直接剔除。",["normalization","hashtags","validation"],"moderate"), exp: false });
sub.push({ n: FN("content_agent.py","llm_spec",129,153,"单次调用 LLM 产出完整 content spec（分析链 + 标题/描述/hashtag + slots），失败时抛出带上下文的异常，不做多次重试。",["llm","content-spec","api-client"],"moderate"), exp: true });
sub.push({ n: FN("content_agent.py","_jpeg_b64",176,189,"把任意来源图片统一转为 JPEG base64（Pillow 缩放限边、转 RGB），供多模态 LLM 调用复用。",["image-processing","encoding","utility"],"moderate"), exp: false });
sub.push({ n: FN("content_agent.py","suggest_listing_copy",192,276,"文案总入口：按 kind（tags/description/rich copy 等）组装系统与用户消息，注入真实商品上下文与参考图真实像素，校验 LLM 输出并拦截编造数字，HTTP 失败包装为可操作异常而不回显原始响应。",["llm","copywriting","anti-hallucination","api-client"],"complex"), exp: true });
sub.push({ n: FN("content_agent.py","parse_dims",289,299,"解析 OCR 尺寸标注原文（如 36-60cm、300ml）为结构化数字数组，供尺寸槽机械填充与数字溯源。",["parsing","dimensions","utility"],"moderate"), exp: true });
sub.push({ n: FN("content_agent.py","ensure_intro",302,309,"确保产品介绍非空：为空时调用视觉模型（sourcing_agent.vl_describe）从货源图生成中文介绍，仍失败则留空降级。",["fallback","vision-llm","utility"],"simple"), exp: true });
sub.push({ n: FN("content_agent.py","apply_mechanical",312,334,"对 LLM spec 做机械后处理：填官方类目末级词、徽章数字与 seerfar 规格尺寸（size_slot_reserved 时机械补 slot9 尺寸图），不经 LLM 想象。",["post-processing","data-model","validation"],"moderate"), exp: true });
sub.push({ n: FN("content_agent.py","validate",337,441,"spec 机械校验闸：禁忌词、数字溯源（所有数字必须出自真实来源）、方向类型/数量、主图卡数、颜色格式、标题/描述长度等，违规即抛错，是上架内容质量的最后防线。",["validation","traceability","banned-words"],"complex"), exp: true });
sub.push({ n: FN("content_agent.py","main",444,490,"命令行入口：解析 --query/--title1688/--category-id/--out 参数，跑通 商品信息 → llm_spec → apply_mechanical → validate → 写 spec JSON 全流程。",["entry-point","cli","pipeline"],"moderate"), exp: true });
// dimensions.py
sub.push({ n: FN("dimensions.py","extract_dimensions",27,57,"将图片（URL 或本地路径）交给 qwen3-vl-plus 做尺寸标注 OCR，原样返回标注行文本；无标注返回 NONE 语义、异常返回空串，调用方按无数据降级。",["ocr","vision-llm","data-extraction"],"moderate"), exp: true });
// image_worker.py
sub.push({ n: FN("image_worker.py","_multipart",86,97,"构造 packy Images/edits 所需的 multipart/form-data 请求体（图与掩码字节 + 参数字段）。",["http","multipart","encoding"],"moderate"), exp: false });
sub.push({ n: FN("image_worker.py","_post_with_retry",100,121,"统一 HTTP POST：600s 超时，瞬时错误（超时/5xx/429）延迟重试 1 次，4xx 视为永久错误并把响应体带入异常信息。",["retry-logic","http","error-handling"],"moderate"), exp: false });
sub.push({ n: FN("image_worker.py","_save_result",124,135,"把单张生成结果（url 或 b64_json 双形态）落盘为 slotN.png 并登记到 slots-report，记录成本与失败原因。",["persistence","reporting","utility"],"moderate"), exp: false });
sub.push({ n: FN("image_worker.py","_call_packy",138,153,"调用 packy gpt-image-2 edits 接口生成单图（n=1、无 negative_prompt、禁 input_fidelity），默认后端。",["image-generation","api-client"],"moderate"), exp: false });
sub.push({ n: FN("image_worker.py","_call_seedream",156,174,"调用豆包 seedream 模型 JSON 接口生成单图，作为可选对比后端（IMAGE_BACKEND=seedream）。",["image-generation","api-client"],"moderate"), exp: false });
sub.push({ n: FN("image_worker.py","_call_qwen",177,194,"调用通义万相 qwen-image JSON 接口生成单图，支持负向提示词，旧轨对比后端。",["image-generation","api-client"],"moderate"), exp: false });
sub.push({ n: FN("image_worker.py","call_api",197,202,"按 IMAGE_BACKEND 环境变量在 packy/seedream/qwen 三个后端间分发的单图生成入口。",["dispatcher","backend-selection","facade"],"simple"), exp: true });
sub.push({ n: FN("image_worker.py","build_main_prompt",214,245,"用 spec 喂料（用途短句/场景/卖点卡/icon 条）渲染 slot1 信息图主图提示词，主图豁免姿态锁但保留外形锁定与俄语文字直渲规则。",["prompt-template","infographic"],"moderate"), exp: true });
sub.push({ n: FN("image_worker.py","build_direction_prompt",255,306,"为 slot2–9 各方向构建生图提示词：按 direction_type 选模板，套姿态锁或 qwen-v2 中文硬约束、负面提示词与俄语文字规则，并支持 spec 覆盖项。",["prompt-template","pose-lock"],"moderate"), exp: true });
sub.push({ n: FN("image_worker.py","generate_slots",309,366,"整套生成编排：逐 slot 调 call_api，经 on_slot 回调上报进度，单 slot 失败不中断并记入报告；--only 时只重生指定 slot 且合并既有报告。",["orchestration","fault-tolerance","batch"],"complex"), exp: true });
sub.push({ n: FN("image_worker.py","main",369,378,"命令行入口：解析 --spec/--image/--out-dir/--only 参数，读取 spec 后调用 generate_slots 出整套 9 图。",["entry-point","cli"],"moderate"), exp: true });
// tests/test_imaging_progress.py
sub.push({ n: FN("tests/test_imaging_progress.py","test_progress_legacy_and_interrupted",20,43,"验证 progress 兼容旧进度格式并能正确标记中断批次。",["test","progress"],"simple"), exp: false });
sub.push({ n: FN("tests/test_imaging_progress.py","test_progress_safe_on_corrupt_and_zero_denominator",46,57,"验证 progress 对损坏 JSON 与零分母的安全降级，不抛异常。",["test","fault-tolerance"],"simple"), exp: false });
sub.push({ n: FN("tests/test_imaging_progress.py","test_batch_progress_recovery_mix",60,73,"验证 batch_progress 对混合恢复状态（成功/失败/排队）的统计正确性。",["test","progress"],"moderate"), exp: false });
sub.push({ n: FN("tests/test_imaging_progress.py","test_batch_progress_empty_failed_and_queued",76,91,"验证 batch_progress 对空批次、失败与排队项的边界处理。",["test","edge-cases"],"moderate"), exp: false });
sub.push({ n: FN("tests/test_imaging_progress.py","gen_env",103,117,"构造临时 data 目录与环境的测试夹具，隔离进度文件读写。",["fixture","test-setup"],"moderate"), exp: false });
sub.push({ n: FN("tests/test_imaging_progress.py","test_callback_only_and_missing_slot",128,141,"验证 generate_slots 在 --only 模式与缺失 slot 时的回调计数正确。",["test","callbacks"],"moderate"), exp: false });
// tests/test_packy_content.py
sub.push({ n: FN("tests/test_packy_content.py","_spec",13,41,"构造合规 packy-v1 content spec 的测试工厂函数，各用例在其上做变异。",["fixture","test-data"],"moderate"), exp: false });
sub.push({ n: FN("tests/test_packy_content.py","test_llm_spec_single_call_structured",127,155,"验证 llm_spec 只发一次 LLM 调用且返回严格结构化 spec。",["test","llm"],"moderate"), exp: false });
// tests/test_packy_image.py
sub.push({ n: CL("tests/test_packy_image.py","Resp",24,35,"可上下文管理的假 HTTP 响应对象（read/status/headers），用于拦截并模拟生图 API 应答。",["test-double","http-mock"],"simple"), exp: false });
sub.push({ n: FN("tests/test_packy_image.py","_capture",53,65,"捕获发往生图 API 的请求（URL/头/体）并按预设响应回放的测试工具函数。",["http-mock","test"],"moderate"), exp: false });
sub.push({ n: FN("tests/test_packy_image.py","test_edits_multipart_payload",68,84,"验证 packy edits 路径发送的 multipart 载荷字段正确。",["test","http"],"moderate"), exp: false });
sub.push({ n: FN("tests/test_packy_image.py","test_seedream_json_payload",87,103,"验证 seedream 后端的 JSON 请求载荷正确。",["test","http"],"moderate"), exp: false });
sub.push({ n: FN("tests/test_packy_image.py","test_qwen_json_payload",106,118,"验证 qwen 后端的 JSON 请求载荷（含负向提示词）正确。",["test","http"],"moderate"), exp: false });
sub.push({ n: FN("tests/test_packy_image.py","_spec",154,172,"构造生图测试用 content spec 的工厂函数。",["fixture","test-data"],"moderate"), exp: false });
sub.push({ n: FN("tests/test_packy_image.py","test_generate_slots_partial_failure",194,212,"验证单 slot 失败不中断整套生成且失败原因写入报告。",["test","fault-tolerance"],"moderate"), exp: false });
sub.push({ n: FN("tests/test_packy_image.py","test_only_merges_report",215,226,"验证 --only 重生指定 slot 时仅合并更新报告而非覆盖。",["test","reporting"],"moderate"), exp: false });
sub.push({ n: FN("tests/test_packy_image.py","test_extra_prompt_appended",229,239,"验证 extra prompt 被正确追加到方向提示词。",["test","prompt-template"],"simple"), exp: false });
// tests/test_qwen_v2.py
sub.push({ n: FN("tests/test_qwen_v2.py","_spec",40,59,"构造 qwen-v2 动态方向 spec 的测试工厂函数。",["fixture","test-data"],"moderate"), exp: false });
sub.push({ n: FN("tests/test_qwen_v2.py","test_llm_spec_feeds_intro_and_reserved",135,160,"验证 llm_spec 消费 intro_cn 上下文并遵守 size_slot_reserved 的槽位约束。",["test","llm"],"moderate"), exp: false });
sub.push({ n: FN("tests/test_qwen_v2.py","test_qwen_negative_prompt",198,221,"验证 qwen 路径注入的中文负向提示词内容完整（坐标纸/拼贴/乱码等约束）。",["test","negative-prompt"],"moderate"), exp: false });
sub.push({ n: FN("tests/test_qwen_v2.py","test_generate_slots_competitor_reference",230,247,"验证竞品参考图在 generate_slots 中的传递与使用。",["test","orchestration"],"moderate"), exp: false });
// tests/test_review_copy_model.py
sub.push({ n: CL("tests/test_review_copy_model.py","Resp",24,35,"模拟 HTTP 响应的测试替身（read/status），支撑文案链路的拦截测试。",["test-double","http-mock"],"simple"), exp: false });
sub.push({ n: FN("tests/test_review_copy_model.py","_intercept",38,49,"拦截 urllib 请求并按调用序回放预设响应的测试工具。",["http-mock","test"],"moderate"), exp: false });
sub.push({ n: FN("tests/test_review_copy_model.py","test_tags_single_call_sends_context",66,80,"验证 tags 文案单次调用即发送完整商品上下文。",["test","llm"],"moderate"), exp: false });
sub.push({ n: FN("tests/test_review_copy_model.py","test_description_real_pixels_and_context",114,132,"验证 description 路径发送真实图片像素与来源上下文，而非占位数据。",["test","anti-hallucination"],"moderate"), exp: false });
sub.push({ n: FN("tests/test_review_copy_model.py","test_rich_copy_uses_flash_and_only_product_text",214,224,"验证 rich copy 使用指定 flash 模型且只注入商品自有文本。",["test","llm"],"moderate"), exp: false });

for (const s of sub) {
  nodes.push(s.n);
  edges.push(E(`file:${s.n.filePath}`, s.n.id, "contains", 1.0));
  if (s.exp) edges.push(E(`file:${s.n.filePath}`, s.n.id, "exports", 0.8));
}

// ---------- imports edges (1:1 with batchImportData; total must be 10) ----------
const imports = [
  ["content_agent.py","config.py"],
  ["dimensions.py","config.py"],
  ["image_worker.py","config.py"],
  ["tests/test_imaging_progress.py","image_worker.py"],
  ["tests/test_imaging_progress.py","imaging_queue.py"],
  ["tests/test_packy_content.py","content_agent.py"],
  ["tests/test_packy_image.py","image_worker.py"],
  ["tests/test_qwen_v2.py","content_agent.py"],
  ["tests/test_qwen_v2.py","image_worker.py"],
  ["tests/test_review_copy_model.py","content_agent.py"],
];
for (const [a,b] of imports) edges.push(E(`file:${a}`, `file:${b}`, "imports", 0.7));

// ---------- tested_by (production -> test) ----------
const testedBy = [
  ["content_agent.py","tests/test_packy_content.py"],
  ["content_agent.py","tests/test_qwen_v2.py"],
  ["content_agent.py","tests/test_review_copy_model.py"],
  ["image_worker.py","tests/test_packy_image.py"],
  ["image_worker.py","tests/test_qwen_v2.py"],
  ["image_worker.py","tests/test_imaging_progress.py"],
  ["imaging_queue.py","tests/test_imaging_progress.py"],
];
for (const [a,b] of testedBy) edges.push(E(`file:${a}`, `file:${b}`, "tested_by", 0.5));

// ---------- calls (confident, cross-file) ----------
const calls = [
  ["tests/test_imaging_progress.py","test_progress_legacy_and_interrupted","imaging_queue.py","progress"],
  ["tests/test_imaging_progress.py","test_batch_progress_recovery_mix","imaging_queue.py","batch_progress"],
  ["tests/test_imaging_progress.py","test_callback_only_and_missing_slot","image_worker.py","generate_slots"],
  ["tests/test_packy_content.py","test_llm_spec_single_call_structured","content_agent.py","llm_spec"],
  ["tests/test_packy_image.py","test_generate_slots_partial_failure","image_worker.py","generate_slots"],
  ["tests/test_qwen_v2.py","test_llm_spec_feeds_intro_and_reserved","content_agent.py","llm_spec"],
  ["tests/test_qwen_v2.py","test_generate_slots_competitor_reference","image_worker.py","generate_slots"],
  ["tests/test_review_copy_model.py","test_tags_single_call_sends_context","content_agent.py","suggest_listing_copy"],
  ["tests/test_review_copy_model.py","test_description_real_pixels_and_context","content_agent.py","suggest_listing_copy"],
  ["tests/test_review_copy_model.py","test_rich_copy_uses_flash_and_only_product_text","content_agent.py","suggest_listing_copy"],
];
for (const [ta,tf,pa,pf] of calls) edges.push(E(`function:${ta}:${tf}`, `function:${pa}:${pf}`, "calls", 0.8));

// ---------- depends_on (lazy import in test_qwen_v2 line 94) ----------
edges.push(E("file:tests/test_qwen_v2.py","file:sourcing_agent.py","depends_on",0.6));

// ---------- self-validation ----------
const importData = JSON.parse(fs.readFileSync(".ua/tmp/ua-file-analyzer-input-5.json","utf8")).batchImportData;
const expectedImports = Object.values(importData).reduce((a,v)=>a+v.length,0);
const actualImports = edges.filter(e=>e.type==="imports").length;
const ids = new Set(nodes.map(n=>n.id));
const errs = [];
if (actualImports !== expectedImports) errs.push(`imports ${actualImports} != expected ${expectedImports}`);
if (new Set(nodes.map(n=>n.id)).size !== nodes.length) errs.push("duplicate node ids");
for (const e of edges) {
  if (e.source === e.target) errs.push(`self edge ${e.source}`);
  const known = ids.has(e.source) || e.source.startsWith("file:imaging_queue") || e.source.startsWith("function:imaging_queue");
  if (!ids.has(e.source) && !/^(file|function):(imaging_queue|sourcing_agent)/.test(e.source)) errs.push(`unknown source ${e.source}`);
  const okTarget = ids.has(e.target) || /^(file|function):(imaging_queue|sourcing_agent)/.test(e.target);
  if (!okTarget) errs.push(`unknown target ${e.target}`);
}
if (errs.length) { console.error("VALIDATION FAILED:\n"+errs.join("\n")); process.exit(1); }

const out = ".ua/intermediate/batch-5.json";
fs.writeFileSync(out, JSON.stringify({ nodes, edges }, null, 1));
console.log(`written ${out}: nodes=${nodes.length} edges=${edges.length} imports=${actualImports}/${expectedImports} contains=${edges.filter(e=>e.type==="contains").length} exports=${edges.filter(e=>e.type==="exports").length} tested_by=${edges.filter(e=>e.type==="tested_by").length} calls=${edges.filter(e=>e.type==="calls").length} depends_on=${edges.filter(e=>e.type==="depends_on").length}`);
