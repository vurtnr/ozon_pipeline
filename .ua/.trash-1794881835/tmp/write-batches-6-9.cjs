const fs = require('fs');
const ua = '/Users/jiaoyumin/ozon-workflow/ozon-pipeline/.ua/intermediate';
const nodes = [], edges = [];
const E = (source, target, type, weight) => edges.push({ source, target, type, direction: 'forward', weight });
const fileNode = (id, type, name, filePath, summary, tags, complexity) => nodes.push({ id, type, name, filePath, summary, tags, complexity });

// ── Batch 6 ──
fileNode('document:AGENTS.md','document','AGENTS.md','AGENTS.md','仓库级协作约定：所有回答必须使用中文，约束 agent 与维护者的沟通语言。',['文档','协作规范','agent'],'simple');
fileNode('document:GLOSSARY.md','document','GLOSSARY.md','GLOSSARY.md','领域术语表：统一选品条件、候选、选源、图搜轨迹、闸门、待审、打回、姿态锁等术语，避免实现层黑话泄漏到运营界面。',['文档','术语表','领域语言','产品语言'],'moderate');
fileNode('document:PRODUCT.md','document','PRODUCT.md','PRODUCT.md','产品定义：面向普通 Ozon 运营人员，默认入口只要求期望售价/重量上限/候选数量，明确自动化与人工确认边界。',['文档','产品定义','用户旅程','约束'],'moderate');
fileNode('document:README.md','document','README.md','README.md','项目标题占位 README，仅一行项目名 ozon_pipeline。',['文档','入口','占位'],'simple');
fileNode('document:ROADMAP.md','document','ROADMAP.md','ROADMAP.md','V0→V1→V2 路线图：当前迭代目标、必须关闭的三个红色缺口、明确不做项与节奏。',['文档','路线图','迭代计划'],'moderate');
fileNode('file:pipeline.html','file','pipeline.html','pipeline.html','全流程说明文档（单页 HTML）：总览、环节详解、AI 生图规则、三条数据纪律、成本预算、红线与架构决策。',['文档','流程说明','html','架构决策'],'complex');
fileNode('document:seeds.txt','document','seeds.txt','seeds.txt','俄语种子词清单（5 个常见跟卖类目），供选品 PoC 拉取相关词。',['数据','种子词','俄语','选品'],'simple');
fileNode('file:ui-sketch.html','file','ui-sketch.html','ui-sketch.html','审核台与流水线视图的线框设计稿：四 tab、单品 trace、每次点击=一条 eval 标签。',['设计稿','ui','html','审核台'],'moderate');
E('file:pipeline.html','file:pipeline.py','documents',0.5);
E('file:pipeline.html','file:image_worker.py','documents',0.5);
E('file:pipeline.html','file:text_overlay.py','documents',0.5);
E('file:ui-sketch.html','file:review_server.py','documents',0.5);
E('document:GLOSSARY.md','file:selection_runner.py','documents',0.5);
E('document:GLOSSARY.md','file:source_selection.py','documents',0.5);
E('document:PRODUCT.md','file:selection_input.py','documents',0.5);
E('document:PRODUCT.md','file:review_server.py','documents',0.5);
E('document:PRODUCT.md','file:run_view.py','documents',0.5);
E('document:ROADMAP.md','file:pipeline.py','documents',0.5);
E('document:README.md','document:PRODUCT.md','related',0.5);
E('document:AGENTS.md','document:README.md','related',0.5);
E('document:seeds.txt','file:sourcing_agent.py','related',0.5);

// ── Batch 7 ──
fileNode('config:data/categories-leaf.json','config','categories-leaf.json','data/categories-leaf.json','Ozon 全量叶子类目表（含 categoryId/typeId/俄语路径），选品、文案与套图的类目来源。',['配置','类目数据','ozon','只读数据'],'complex');
fileNode('config:data/category-tree-ru.json','config','category-tree-ru.json','data/category-tree-ru.json','Ozon 俄语类目树原始 API 响应（result 根节点），由 category_tree.py 抓取并派生叶子表。',['配置','类目树','原始响应','俄罗斯站'],'simple');
fileNode('config:data/ozon-commission.json','config','ozon-commission.json','data/ozon-commission.json','Ozon 类目佣金率三档表（≤1500₽ / 1500–5000₽ / >5000₽），定价与审核台佣金档读取。',['配置','佣金','定价','ozon'],'complex');
fileNode('config:data/ozon-logistics.json','config','ozon-logistics.json','data/ozon-logistics.json','Ozon 物流运费档位表：按货值档位给出 base 运费 + 每克单价，区分取货点与送上门。',['配置','物流','运费','定价'],'complex');
fileNode('config:data/selection-whitelist.json','config','selection-whitelist.json','data/selection-whitelist.json','选品白名单：从叶子类目剔除 9 个顶级类目后的 6144 个 leaf_ids，带构建时间与来源。',['配置','选品','白名单','类目过滤'],'complex');
E('config:data/categories-leaf.json','file:content_agent.py','configures',0.6);
E('config:data/categories-leaf.json','file:selection_input.py','configures',0.6);
E('config:data/categories-leaf.json','file:imaging_queue.py','configures',0.6);
E('config:data/categories-leaf.json','file:category_tree.py','configures',0.6);
E('config:data/categories-leaf.json','file:build_whitelist.py','configures',0.6);
E('config:data/category-tree-ru.json','file:category_tree.py','configures',0.6);
E('config:data/ozon-commission.json','file:pricing.py','configures',0.6);
E('config:data/ozon-commission.json','file:review_server.py','configures',0.6);
E('config:data/ozon-logistics.json','file:pricing.py','configures',0.6);
E('config:data/selection-whitelist.json','file:select_from_pool.py','configures',0.6);
E('config:data/selection-whitelist.json','file:build_whitelist.py','configures',0.6);

// ── Batch 8: prompt templates ──
const prompts = [
 ['card1_cover_vivid.txt','9 卡套图第 1 卡：封面钩子，产品置于场景、顶部/左侧/左下留白供 PIL 贴字，AI 禁字。',['提示词','9卡','封面','留白构图']],
 ['card2_scene.txt','9 卡套图第 2 卡：家居/户外/通勤使用场景，无文字。',['提示词','9卡','场景','使用情境']],
 ['card3_structure.txt','9 卡套图第 3 卡：结构特写，短卖点由 PIL 贴片，禁止百分比与材质声明。',['提示词','9卡','特写','卖点']],
 ['card4_specs.txt','9 卡套图第 4 卡：规格图，真实规格表由 PIL 排版，AI 零数字；无规格则跳过留痕。',['提示词','9卡','规格','零数字']],
 ['card5_detail_triplet.txt','9 卡套图第 5 卡：细节三联（本卡专属允许拼版），使用圆圈/箭头图形标注、无文字。',['提示词','9卡','细节','三联拼版']],
 ['card6_closing_collage.txt','9 卡套图第 6 卡：双场景拼接收束，底部 20% 留白供后期促销信息。',['提示词','9卡','双场景','促销留白']],
 ['card7_multi_angle.txt','9 卡套图第 7 卡：同一画面内 45° 斜侧 + 俯视并排，无文字。',['提示词','9卡','多角度','同框']],
 ['card8_colors.txt','9 卡套图第 8 卡：多色号并排，仅在≥2 个真实色号参考图时生成，禁止 AI 猜色。',['提示词','9卡','配色','条件生成']],
 ['card9_kit.txt','9 卡套图第 9 卡：组合套装平铺，需 kit_confirmed 且配件清单来自用户确认。',['提示词','9卡','套装','条件生成']],
 ['main_cover_packy_v1.txt','packy 主图模板（俄文大字品类词 + 用途短句 + 卖点芯片 + 图标条），image_worker 直接读取。',['提示词','主图','packy','俄语','image-worker']],
 ['slot1_cover_hook_v3.txt','旧 8-slot 封面钩子 v3：争取点击，文字全走 PIL，左下留空避开平台角标。',['提示词','8-slot','封面','v3']],
 ['slot1_payoff_v4.txt','封面钩子 v4「兑现时刻」：产品交付核心价值的瞬间，并约束与 slot4 动作不同。',['提示词','8-slot','封面','情绪钩子']],
 ['slot2_white_bg_v1.txt','Ozon 白底合规主图：中文指令、去文字水印、商品居中占 80%。',['提示词','白底','合规','中文指令']],
 ['slot3_arguments_v3.txt','核心卖点图 v3：AI 只出产品英雄照，3 条数字化论据由 text_overlay 贴。',['提示词','8-slot','卖点','text-overlay']],
 ['slot4_usage_v3.txt','使用演示图 v3：真实使用动作 + 尺度感，手部畸形换无手动作重试。',['提示词','8-slot','使用演示','尺度']],
 ['slot5_scene_v3.txt','场景延伸图 v3：第二使用场景，必须与封面场景不同。',['提示词','8-slot','场景','差异化']],
 ['slot6_detail_v3.txt','细节/材质特写 v3：质量信任，底部 12% 留白贴材质关键词。',['提示词','8-slot','材质','特写']],
 ['slot7_size_v3.txt','规格/尺寸标注图 v3：AI 渲染俄语数字标注，数字溯源闸在 image_worker。',['提示词','8-slot','尺寸','数字溯源']],
 ['slot8_scenarios_v3.txt','适用场景图 v3：3 列无字场景格 + PIL 正下方俄语标签。',['提示词','8-slot','场景覆盖','网格']],
 ['slot_other_qwen_v1.txt','qwen-v2 通用模板：单张连续照片、禁止拼贴，中文硬约束（外观锁/姿态/文字规则）。',['提示词','qwen-v2','通用模板','中文指令']],
];
for (const [name, summary, tags] of prompts) {
  fileNode(`document:prompts/${name}`,'document',name,`prompts/${name}`,summary,tags,'moderate');
  E(`document:prompts/${name}`,'file:image_worker.py','related',0.5);
}

// ── Batch 9: test fixtures ──
const fixtures = [
 ['1688_offer_detail.md','1688 详情页夹具：完整 SKU 表（颜色/尺码/销售规格/价格/库存 双 SKU）。','完整 SKU 表'],
 ['1688_offer_detail_login.md','1688 详情页夹具：未登录提示页，用于测试抓取失败降级。','登录墙'],
 ['1688_offer_detail_missing.md','1688 详情页夹具：SKU 表缺尺码与价格字段。','缺字段'],
 ['1688_offer_detail_mixed.md','1688 详情页夹具：单只装与十只装混卖，用于起订量与单价选择测试。','混卖装'],
 ['1688_offer_detail_multi_table.md','1688 详情页夹具：多张表格混排，测试解析器只取目标 SKU 表。','多表'],
 ['1688_offer_detail_no_skus.md','1688 详情页夹具：无可识别 SKU 表，仅有包装/重量信息。','无 SKU'],
];
for (const [name, summary, tag] of fixtures) {
  fileNode(`document:tests/fixtures/${name}`,'document',name,`tests/fixtures/${name}`,summary,['测试夹具',tag,'1688'],'simple');
  E(`document:tests/fixtures/${name}`,'file:tests/test_offer_detail.py','related',0.5);
}

const batches = {6:[],7:[],8:[],9:[]};
const fileToBatch = p => {
  if (p.startsWith('prompts/')) return 8;
  if (p.startsWith('tests/fixtures/')) return 9;
  if (p.startsWith('data/')) return 7;
  return 6;
};
for (const n of nodes) batches[fileToBatch(n.filePath)].push(n);
for (const b of [6,7,8,9]) {
  const ids = new Set(batches[b].map(n => n.id));
  const out = { nodes: batches[b], edges: edges.filter(e => ids.has(e.source)) };
  fs.writeFileSync(`${ua}/batch-${b}.json`, JSON.stringify(out, null, 2));
  console.log(`batch-${b}: ${out.nodes.length} nodes, ${out.edges.length} edges`);
}
