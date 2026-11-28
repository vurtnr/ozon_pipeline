// Generator for batch-16.json — ozon_pipeline Phase 2, Chinese content, self-validating.
import fs from "fs";

const EXTRACT = ".ua/tmp/ua-file-extract-results-16.json";
const INPUT = ".ua/tmp/ua-file-analyzer-input-16.json";
const OUT = ".ua/intermediate/batch-16.json";
const SCAN = ".ua/intermediate/scan-result.json";

const ex = JSON.parse(fs.readFileSync(EXTRACT, "utf8"));
const inp = JSON.parse(fs.readFileSync(INPUT, "utf8"));
const scan = JSON.parse(fs.readFileSync(SCAN, "utf8"));
const scanFiles = (scan.files || scan).map(f => (typeof f === "string" ? f : f.path));
const inScan = p => scanFiles.includes(p);

const ranges = {}; // path -> {name: [start,end]}
for (const f of ex.results) ranges[f.path] = {};
for (const f of ex.results)
  for (const fn of f.functions || []) ranges[f.path][fn.name] = [fn.startLine, fn.endLine];

// ---------- file-level metadata ----------
const F = {}; // path -> {type,name,summary,tags,complexity,languageNotes?}
const addFile = (p, type, summary, tags, complexity, ln) =>
  (F[p] = { type, summary, tags, complexity, ...(ln ? { languageNotes: ln } : {}) });

addFile("build_whitelist.py", "file",
  "离线构建选品白名单：从 data/categories-leaf.json（Ozon 官方类目树 7363 个叶子）剔除用户禁售一级类目、烟草一级与 disabled 项，零积分输出 data/selection-whitelist.json，供 Seerfar productReport/search/ozon 的 categoryIds 下推使用。",
  ["选品", "白名单", "类目过滤", "离线脚本", "utility"], "moderate",
  "禁售一级类目用 frozenset 存放俄语官方名，运行期不可变；细粒度中文禁售词因离线树只有俄语 pathRu 而留给运行时 selection_policy 兜底。");

addFile("category_tree.py", "file",
  "调用 Ozon seller API /v1/description-category/tree 拉取俄语类目树并递归展开为末级类目表，输出 data/category-tree-ru.json（原始树）与 data/categories-leaf.json（叶子表），供 Nexscope 热销接口与选品白名单构建使用。",
  ["ozon-api", "类目树", "数据采集", "utility"], "moderate",
  "仅用标准库 urllib 发起请求，依赖 OZON_CLIENT_ID/OZON_API_KEY 环境变量注入凭据。");

addFile("spec_normalization.py", "file",
  "Ozon 与 1688 商品规格的确定性归一化模块：属性名与常见颜色词的俄/英/中映射表、尺寸单位统一（см→cm）、包装数量文本抽取（如“2个装”）；未知值只做 casefold 与空白清洗，不翻译、不猜测。",
  ["归一化", "规格处理", "数据清洗", "utility"], "moderate",
  "纯映射表 + 正则的确定性实现，无 LLM 参与；冲突归一键整体返回 None 以拒绝歧义数据。");

addFile("style_optimizer.py", "file",
  "单品重测 pilot 工具：从 seerfar 缓存中选取首个通过闸门（evaluate_records）的候选，经 content_agent 卖点分析链生成 spec 并机械填充品类词/徽章，再调用 image_worker.generate_slots 按 packy-v1 规则全槽生图，支持指定候选序号与 I2I 源图覆盖。",
  ["pilot", "生图", "调试工具", "cli"], "moderate",
  "content_agent/image_worker/select_from_pool 均在 _pilot 内延迟导入，避免脚本加载即触发重依赖。");

addFile("text_overlay.py", "file",
  "PIL 本地贴字模块（文字双轨制的本地轨，根因是 qwen 渲染西里尔字母有字母级错误）：在商品图上叠加俄语大标题、数字徽章、利益点芯片、场景标签、说明带与规格表，使用 Manrope/Inter 字体保证西里尔零错误，并提供 --selftest 渲染自检。",
  ["PIL", "图像处理", "文字叠加", "utility", "selftest"], "complex",
  "全部绘制在独立 RGBA 图层完成后经 alpha_composite 合成，避免半透明芯片直接污染底图；字号统一从大到小自适应收缩直至排版放得下。");

addFile("tests/test_config_startup.py", "file",
  "审核台启动配置测试：在子进程内伪造最小必需环境变量、屏蔽真实 .env 读取与 urlopen，断言未配置的集成（Seerfar/Packy）不阻止 config/review_server/image_worker/seerfar_client 导入，且其调用在访问网络前即以含“未配置”的 RuntimeError 拒绝。",
  ["test", "启动配置", "集成防护", "subprocess"], "simple",
  "用 unittest.mock 的 patch.dict/patch.object 仅在子进程内生效，不触碰真实凭据与网络。");

addFile("tests/test_spec_normalization.py", "file",
  "spec_normalization 的归一化契约测试：覆盖颜色词与尺寸单位归一、俄语变体拼写、seerfar/供应商包装数量文本、未知值不翻译不猜测、冲突归一键拒绝五种行为契约。",
  ["test", "契约", "归一化"], "simple");

addFile("tests/test_whitelist.py", "file",
  "build_whitelist 的离线白名单测试：用构造的叶子类目数据验证禁售一级类目排除、disabled 排除、禁售集合完整覆盖与允许类目（美容/个人护理）保留，全程零积分。",
  ["test", "白名单", "选品"], "simple");

addFile("docs/adr/0001-packy-gpt-image-2-direct-text.md", "document",
  "ADR-0001（accepted，2026-11-16）：生图后端切换 packy gpt-image-2（/v1/images/edits，俄语文案由模型直接渲染）并退役 PIL 本地贴字双轨制；记录根因（qwen 西里尔字母级错误）、成本（约 $0.5/张、9 张 ≈ $4.5/品）、接口限制与打回重跑等后续策略。",
  ["documentation", "adr", "生图", "决策记录"], "simple");

addFile("docs/adr/0002-qwen-v2-dynamic-set-competitor-reference.md", "document",
  "ADR-0002（accepted，2026-11-16）：因成本从 packy gpt-image-2 切回 qwen-image-3.0（¥0.18/张），套图改为动态构成 + 竞品主图参考 + 中文专用模板，确立外形绝对锁、功能不虚构、场景姿态豁免等硬约束，并修复 slot2–9 极简英文模板与 1688 脏参考图的根因。",
  ["documentation", "adr", "生图", "qwen"], "simple");

addFile("docs/m.docx", "document",
  "Word 文档《Ozon 跨境禁售及限制销售商品类目清单》：按七组（武器军事、烟草电子烟、药品保健、酒精危化、隐蔽监控、特殊商品、需资质类目）罗列禁售与限售类目，是选品白名单构建（烟草一级）与运行时 selection_policy 中文禁售词兜底的数据来源。",
  ["documentation", "禁售清单", "选品", "合规"], "moderate");

addFile("docs/ozon-harness-execution-plan.md", "document",
  "Ozon robot 向 deepseek-harness 原生 TypeScript 迁移的执行切片计划：S1 原生只读/定价工具（ozon_pipeline_status、ozon_calculate_price，公共接口 evaluateSourcing）、1688 浏览器采集约束的逐轮确认记录与后续切片依赖；明确 Python 代码只作行为参考、不使用 bridge/SDK 主控。",
  ["documentation", "迁移计划", "执行切片", "harness"], "complex");

addFile("docs/ozon-user-driven-selection-workflow-plan.md", "document",
  "用户驱动的选品、过程可视化与可售控制功能规划：默认入口简化（单选中文大类 + 可改默认参数即启动）、已确认产品决策与目标/非目标、核心用户旅程及 F1 选品计划页等功能切片；以 [user-decided]/[planned] 标记区分事实与规划建议。",
  ["documentation", "产品规划", "选品", "workflow"], "complex");

addFile("prompts/slot_scene_qwen_v1.txt", "document",
  "场景槽 qwen-v1 中文生图提示词模板：约束竖版 3:4 单张连续商业摄影、产品就地真实交互、唯一主光源与全画面影子同向，通过 {{SCENE}}/{{TITLE_RU}}/{{CARDS_BLOCK}}/{{APPEARANCE_LOCK}} 等占位符供运行时填充，图上文字限定俄语标题与卡片短句。",
  ["prompt-template", "生图", "qwen", "场景图"], "simple");

addFile("prompts/slot_size_qwen_v1.txt", "document",
  "尺寸槽 qwen-v1 中文生图提示词模板：纯色无缝暖白背景影棚摄影、产品正面立姿占高约 60%、外形绝对锁，通过 {{DIM_COUNT}}/{{DIMS_BLOCK}} 占位符渲染标注线与俄语绑定标签，禁止出现模板之外的任何文字或图标。",
  ["prompt-template", "生图", "qwen", "尺寸图"], "simple");

const webp = (p, what) => addFile(p, "document",
  `风格参考图（v1 存档）：${what}，存于 prompts/style_ref/，供图片提示词工作流对齐对应槽位的版式与视觉风格（按 ADR 决策参考图不再直接进入提示词）。`,
  ["style-ref", "参考图", "生图", "图像资产"], "simple");
webp("prompts/style_ref/detail_strips_v1.webp", "细节条版式的成品样例");
webp("prompts/style_ref/main_headline_v1.webp", "主图大标题版式的成品样例");
webp("prompts/style_ref/scenarios_circle_v1.webp", "圆形场景格版式的成品样例");
webp("prompts/style_ref/selling_point_v1.webp", "卖点卡版式的成品样例");
webp("prompts/style_ref/size_arrows_v1.webp", "尺寸标注线版式的成品样例");
webp("prompts/style_ref/usage_grid_v1.webp", "使用场景网格版式的成品样例");

// ---------- function-level metadata ----------
const FN = {}; // path::name -> {summary,tags,complexity}
const addFn = (p, n, summary, tags, complexity = "simple") => (FN[`${p}::${n}`] = { summary, tags, complexity });

addFn("build_whitelist.py", "build",
  "过滤叶子类目列表：剔除禁售一级类目（按 pathRu 一级名精确匹配）与 disabled 项，返回允许售卖的叶子 categoryId 列表。",
  ["过滤", "选品", "utility"], "simple");
addFn("build_whitelist.py", "main",
  "读取 data/categories-leaf.json，调用 build 生成白名单并写入 data/selection-whitelist.json（含 built_at、excluded_top_ru、count 元数据）。",
  ["cli", "entry-point", "serialization"], "simple");

addFn("category_tree.py", "fetch_tree",
  "向 Ozon seller API 发起 POST 请求（language=RU）并解析返回的类目树 JSON，凭据取自 OZON_CLIENT_ID/OZON_API_KEY 环境变量。",
  ["ozon-api", "http-client", "data-pipeline"], "simple");
addFn("category_tree.py", "flatten",
  "递归遍历类目树节点，拼接俄语路径 pathRu 并按深度收集末级类目（categoryId/pathRu/depth），展开为扁平叶子表。",
  ["递归", "tree-walk", "utility"], "moderate");
addFn("category_tree.py", "main",
  "组装输出：写入 data/category-tree-ru.json（原始俄语树，Nexscope 需要）与 data/categories-leaf.json（末级类目表）。",
  ["cli", "entry-point"], "simple");

addFn("spec_normalization.py", "_pack_quantity",
  "用正则 PACK_QUANTITY 从“2个装”“3шт”等文本中抽取包装数量，返回数字字符串或 None。",
  ["regex", "数量抽取", "utility"], "simple");
addFn("spec_normalization.py", "normalize_value",
  "单值归一化：属性名映射到中文规范名，颜色词查表翻译（俄/英/中及俄语变体拼写），尺寸单位统一为 cm，未知值仅做 casefold 与空白规整。",
  ["归一化", "映射表", "数据清洗"], "moderate");
addFn("spec_normalization.py", "normalize_specs",
  "批量归一化规格字典：逐键调用 normalize_value，同一规范属性出现冲突值时整体返回 None（拒绝歧义数据）。",
  ["契约", "validation", "归一化"], "moderate");

addFn("style_optimizer.py", "_pilot",
  "单品全槽生图重测流程：从 seerfar_cache 按序号取首个过闸候选，经 CA.lookup_category/llm_spec/apply_mechanical/validate 生成并校验 spec，写 spec.json 后调用 IW.generate_slots 全槽生图。",
  ["pilot", "orchestration", "生图"], "moderate");

addFn("text_overlay.py", "_font",
  "加载 Manrope 变量字体并尝试设为 Bold 命名实例，字体缺失时回退 Inter。",
  ["字体", "utility"], "simple");
addFn("text_overlay.py", "_wrap",
  "对标题词序列做贪心折行，超过 MAX_LINES 行数时返回 None，交给更小字号重试。",
  ["排版", "text-wrap"], "simple");
addFn("text_overlay.py", "_adaptive_color",
  "按标题区平均亮度自适应选字色：亮底用深字、暗底用浅字。",
  ["自适应", "颜色"], "simple");
addFn("text_overlay.py", "overlay_title",
  "在图片顶部 22% 区域居中叠加俄语大标题：字号从大到小自适应收缩，贪心折行且不超过 2 行，排不进时抛 ValueError。",
  ["文字叠加", "主图", "排版"], "moderate");
addFn("text_overlay.py", "_fit_single",
  "单行文本自适应缩小字号（从 start 递减），放不下 max_w 时返回 None。",
  ["排版", "utility"], "simple");
addFn("text_overlay.py", "overlay_badge",
  "在底部 18% 预留区内绘制圆角胶囊数字徽章（如“300 мл”）+ 白粗字，文字过长时抛 ValueError。",
  ["徽章", "文字叠加"], "simple");
addFn("text_overlay.py", "_uniform_fit",
  "多条文本统一字号：从起始字号向下收缩，直到所有文本都放得进给定宽度。",
  ["排版", "utility"], "simple");
addFn("text_overlay.py", "_draw_chip",
  "以给定点为中心绘制圆角芯片（半透明深底或 vivid 亮色）+ 白粗字，返回芯片高度供竖排布局推进。",
  ["芯片", "绘制"], "simple");
addFn("text_overlay.py", "_composite",
  "在独立 RGBA 透明图层上执行绘制函数并与底图 alpha 合成，保持底图不被直接修改。",
  ["图层合成", "PIL"], "simple");
addFn("text_overlay.py", "overlay_chips",
  "左中带竖排利益点芯片列：统一字号自适应，9card-v1 卡 1/卡 9 传入 vivid 亮色以高对比抓眼球。",
  ["芯片", "文字叠加"], "moderate");
addFn("text_overlay.py", "overlay_chips_bottom",
  "底部 30% 预留区内 n 枚论据芯片水平均分排布（与 slot3 v3 版式对齐）。",
  ["芯片", "排版"], "simple");
addFn("text_overlay.py", "overlay_icon_labels",
  "slot8 场景格：在每列中心正下方贴俄语场景标签（与 slot8 v3 的 3 列网格对齐）。",
  ["场景标签", "排版"], "simple");
addFn("text_overlay.py", "overlay_caption",
  "底部说明带单行自适应字号叠加俄语适用场景说明（如“Подходит для: Кухня / Ванная / Офис”）。",
  ["说明文字", "排版"], "simple");
addFn("text_overlay.py", "overlay_spec_rows",
  "半透明白底圆角规格表：标签行深色左对齐、值用 vivid 蓝色，整体行高按内容自适应收缩。",
  ["规格表", "文字叠加"], "moderate");
addFn("text_overlay.py", "_selftest",
  "渲染含 й/ж/ю 的西里尔测试卡，逐一验证标题、徽章、说明、芯片（竖列/底行/vivid）、场景标签与规格表接口，并断言标题区像素确实被写入。",
  ["selftest", "测试"], "moderate");

addFn("tests/test_config_startup.py", "test_review_imports_without_unused_integrations_and_fails_before_network",
  "子进程内以 mock 环境导入 config/review_server/image_worker/seerfar_client，断言审核台可无未配置集成启动，且 quota/call_api 在访问网络前抛出含“未配置”的 RuntimeError。",
  ["test", "subprocess", "mock", "集成防护"], "moderate");

addFn("tests/test_spec_normalization.py", "test_normalizes_known_color_and_dimension_units",
  "断言 Ozon（Черный/см）与 1688（黑色/cm）两侧样本归一化后得到完全相同的结果。",
  ["test", "归一化"], "simple");
addFn("tests/test_spec_normalization.py", "test_normalizes_common_russian_color_spellings",
  "断言 Чёрный/черные/серая/белые 等俄语变体拼写（含 ё 与词尾性数变化）均归一到中文颜色名。",
  ["test", "颜色映射"], "simple");
addFn("tests/test_spec_normalization.py", "test_normalizes_quantity_from_seerfar_and_supplier_pack_text",
  "断言 seerfar 数量字段与“2个装”“单只装”等供应商包装文本均正确抽取为规范数量值。",
  ["test", "数量抽取"], "simple");
addFn("tests/test_spec_normalization.py", "test_unknown_values_are_not_translated_or_guessed",
  "断言未知属性值只做空白与 casefold 清洗，不做翻译或猜测（保守策略契约）。",
  ["test", "保守策略"], "simple");
addFn("tests/test_spec_normalization.py", "test_conflicting_normalized_keys_are_rejected",
  "断言同一规范属性（Цвет 与 颜色）出现冲突值时 normalize_specs 返回 None。",
  ["test", "validation"], "simple");

addFn("tests/test_whitelist.py", "test_excludes_banned_top_level",
  "断言服装/电子产品/鞋类/药店等禁售一级下的叶子被剔除，美容与个人护理叶子保留。",
  ["test", "类目过滤"], "simple");
addFn("tests/test_whitelist.py", "test_excludes_all_user_banned_top_level",
  "断言用户禁售的全部一级类目（含 Ozon Fresh、烟草相关）下的叶子全部被排除。",
  ["test", "类目过滤"], "simple");
addFn("tests/test_whitelist.py", "test_excludes_disabled",
  "断言 disabled=True 的叶子类目即使路径合法也被排除。",
  ["test", "类目过滤"], "simple");
addFn("tests/test_whitelist.py", "test_banned_set_covers_expected",
  "断言 BANNED_TOP_RU 禁售集合覆盖服装、电子产品、鞋类等预期一级类目俄语官方名。",
  ["test", "白名单"], "simple");
addFn("tests/test_whitelist.py", "test_keeps_allowed_beauty",
  "断言美容与个人护理（Красота и гигиена）类目在禁售一级之外时被正确保留。",
  ["test", "类目过滤"], "simple");

// ---------- assemble nodes ----------
const nodes = [], edges = [];
const nodeIds = new Set();
const push = n => { if (nodeIds.has(n.id)) throw new Error("dup node " + n.id); nodeIds.add(n.id); nodes.push(n); };

for (const f of inp.batchFiles) {
  const m = F[f.path];
  if (!m) throw new Error("missing file meta " + f.path);
  push({
    id: `${m.type}:${f.path}`, type: m.type, name: f.path.split("/").pop(),
    filePath: f.path, summary: m.summary, tags: m.tags, complexity: m.complexity,
    ...(m.languageNotes ? { languageNotes: m.languageNotes } : {}),
  });
}
for (const [key, m] of Object.entries(FN)) {
  const [p, name] = key.split("::");
  const r = ranges[p] && ranges[p][name];
  if (!r) throw new Error("no line range for " + key);
  push({
    id: `function:${p}:${name}`, type: "function", name, filePath: p,
    lineRange: r, summary: m.summary, tags: m.tags, complexity: m.complexity,
  });
}

// ---------- edges ----------
const E = (source, target, type, weight) => edges.push({ source, target, type, direction: "forward", weight });
const has = id => nodeIds.has(id);
const expectNode = id => { if (!has(id)) throw new Error("edge references unknown in-batch node " + id); };

// contains (all function nodes) + exports (judged public API / pytest entry points)
const EXPORTS = new Set([
  "build_whitelist.py:build", "build_whitelist.py:main",
  "category_tree.py:fetch_tree", "category_tree.py:flatten", "category_tree.py:main",
  "spec_normalization.py:normalize_value", "spec_normalization.py:normalize_specs",
  "style_optimizer.py:_pilot",
  "text_overlay.py:overlay_title", "text_overlay.py:overlay_badge", "text_overlay.py:overlay_chips",
  "text_overlay.py:overlay_chips_bottom", "text_overlay.py:overlay_icon_labels",
  "text_overlay.py:overlay_caption", "text_overlay.py:overlay_spec_rows",
  "tests/test_config_startup.py:test_review_imports_without_unused_integrations_and_fails_before_network",
  ...["test_normalizes_known_color_and_dimension_units", "test_normalizes_common_russian_color_spellings",
      "test_normalizes_quantity_from_seerfar_and_supplier_pack_text", "test_unknown_values_are_not_translated_or_guessed",
      "test_conflicting_normalized_keys_are_rejected"].map(n => `tests/test_spec_normalization.py:${n}`),
  ...["test_excludes_banned_top_level", "test_excludes_all_user_banned_top_level", "test_excludes_disabled",
      "test_banned_set_covers_expected", "test_keeps_allowed_beauty"].map(n => `tests/test_whitelist.py:${n}`),
]);
for (const n of nodes.filter(n => n.type === "function")) {
  E(`file:${n.filePath}`, n.id, "contains", 1.0);
  const key = `${n.filePath}:${n.name}`;
  if (EXPORTS.has(key)) E(`file:${n.filePath}`, n.id, "exports", 0.8);
}

// imports — 1:1 from batchImportData
let importCount = 0;
for (const [filePath, targets] of Object.entries(inp.batchImportData)) {
  for (const t of targets) {
    E(`file:${filePath}`, `file:${t}`, "imports", 0.7);
    importCount++;
  }
}

// tested_by (production → test)
E("file:spec_normalization.py", "file:tests/test_spec_normalization.py", "tested_by", 0.5);
E("file:build_whitelist.py", "file:tests/test_whitelist.py", "tested_by", 0.5);
for (const prod of ["image_worker.py", "seerfar_client.py", "review_server.py", "config.py"])
  E(`file:${prod}`, "file:tests/test_config_startup.py", "tested_by", 0.5);

// depends_on — style_optimizer._pilot lazy imports (runtime deps)
for (const dep of ["content_agent.py", "image_worker.py", "select_from_pool.py"])
  E("file:style_optimizer.py", `file:${dep}`, "depends_on", 0.6);

// calls — in-batch, grounded in extraction callGraph
for (const t of ["test_normalizes_known_color_and_dimension_units", "test_normalizes_common_russian_color_spellings",
                 "test_normalizes_quantity_from_seerfar_and_supplier_pack_text", "test_unknown_values_are_not_translated_or_guessed",
                 "test_conflicting_normalized_keys_are_rejected"])
  E(`function:tests/test_spec_normalization.py:${t}`, "function:spec_normalization.py:normalize_specs", "calls", 0.8);
for (const t of ["test_excludes_banned_top_level", "test_excludes_all_user_banned_top_level",
                 "test_excludes_disabled", "test_keeps_allowed_beauty"])
  E(`function:tests/test_whitelist.py:${t}`, "function:build_whitelist.py:build", "calls", 0.8);

// documents — doc files → code components they describe
E("document:docs/adr/0001-packy-gpt-image-2-direct-text.md", "file:text_overlay.py", "documents", 0.5);
E("document:docs/adr/0001-packy-gpt-image-2-direct-text.md", "file:image_worker.py", "documents", 0.5);
E("document:docs/adr/0002-qwen-v2-dynamic-set-competitor-reference.md", "file:image_worker.py", "documents", 0.5);
E("document:docs/adr/0002-qwen-v2-dynamic-set-competitor-reference.md", "file:content_agent.py", "documents", 0.5);
E("document:docs/m.docx", "file:build_whitelist.py", "documents", 0.5);
E("document:docs/ozon-harness-execution-plan.md", "file:select_from_pool.py", "documents", 0.5);
E("document:docs/ozon-harness-execution-plan.md", "file:content_agent.py", "documents", 0.5);
E("document:docs/ozon-harness-execution-plan.md", "file:image_worker.py", "documents", 0.5);
E("document:docs/ozon-user-driven-selection-workflow-plan.md", "file:select_from_pool.py", "documents", 0.5);
E("document:docs/ozon-user-driven-selection-workflow-plan.md", "file:selection_policy.py", "documents", 0.5);
E("document:docs/ozon-user-driven-selection-workflow-plan.md", "file:image_worker.py", "documents", 0.5);

// related — webp style refs & prompt templates & ADR↔prompts (topical)
for (const w of ["detail_strips_v1", "main_headline_v1", "scenarios_circle_v1", "selling_point_v1", "size_arrows_v1", "usage_grid_v1"]) {
  E(`document:prompts/style_ref/${w}.webp`, "file:image_worker.py", "related", 0.5);
  E(`document:prompts/style_ref/${w}.webp`, "file:content_agent.py", "related", 0.5);
}
E("document:prompts/slot_scene_qwen_v1.txt", "file:content_agent.py", "related", 0.5);
E("document:prompts/slot_size_qwen_v1.txt", "file:content_agent.py", "related", 0.5);
E("document:docs/adr/0002-qwen-v2-dynamic-set-competitor-reference.md", "document:prompts/slot_scene_qwen_v1.txt", "related", 0.5);
E("document:docs/adr/0002-qwen-v2-dynamic-set-competitor-reference.md", "document:prompts/slot_size_qwen_v1.txt", "related", 0.5);

// ---------- validation ----------
const errs = [];
if (nodes.length > 60 || edges.length > 120) errs.push(`split threshold exceeded: nodes=${nodes.length} edges=${edges.length}`);
const extTargets = new Set(); // cross-batch file targets, must exist in scan
const checkEndpoint = (role, id) => {
  if (has(id)) return;
  const m = id.match(/^file:(.+)$/);
  if (!m) errs.push(`cross-batch ${role} must be file:<path>: ` + id);
  else if (!inScan(m[1])) errs.push(`cross-batch ${role} not in project scan: ` + id);
  else extTargets.add(id);
};
for (const e of edges) {
  if (e.source === e.target) errs.push("self edge " + e.source);
  checkEndpoint("source", e.source);
  checkEndpoint("target", e.target);
  if (!["contains","imports","calls","inherits","implements","exports","depends_on","tested_by",
        "configures","documents","deploys","migrates","triggers","defines_schema","serves","provisions","routes","related"]
      .includes(e.type)) errs.push("bad edge type " + e.type);
  if (typeof e.weight !== "number") errs.push("bad weight " + e.source);
}
for (const n of nodes) {
  if (!n.id || !n.type || !n.name || !n.summary || !n.tags?.length || !n.complexity) errs.push("missing required node field " + n.id);
  if (!/^file:|^function:|^class:|^config:|^document:|^service:|^table:|^endpoint:|^pipeline:|^schema:|^resource:/.test(n.id)) errs.push("bad id prefix " + n.id);
  if (["file","config","document","service","pipeline","schema","resource"].includes(n.type) && !n.filePath) errs.push("missing filePath " + n.id);
}
const expectImports = Object.values(inp.batchImportData).reduce((a, t) => a + t.length, 0);
if (importCount !== expectImports) errs.push(`imports count ${importCount} != batchImportData sum ${expectImports}`);
const containsPerFn = {};
for (const n of nodes.filter(n => n.type === "function")) containsPerFn[n.id] = 0;
for (const e of edges.filter(e => e.type === "contains")) containsPerFn[e.target]++;
for (const [id, c] of Object.entries(containsPerFn)) if (c !== 1) errs.push(`function ${id} has ${c} contains edges`);

if (errs.length) { console.error("VALIDATION FAILED:\n" + errs.join("\n")); process.exit(1); }

fs.writeFileSync(OUT, JSON.stringify({ nodes, edges }, null, 1));
console.log(`OK wrote ${OUT}: nodes=${nodes.length} edges=${edges.length} (imports=${importCount})`);
console.log("cross-batch targets (scan-verified):", [...extTargets].join(", "));
