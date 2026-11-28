# Ozon 自动化工具 · 产品框架迭代计划

> 版本：v1.0 · 2026-11-08
> 定位：**数据驱动铺货工具**（不是经典跟卖——realFBS 时效决定我们在 buy box 中只能拼特定窗口）
> 边界：选品 → 找货 → 素材 → 上架 → 库存价格同步 → 素材迭代。售后/客服/采购下单不在范围内。
> 人工只有两处：图审（上架前）、视频审（上架后，仅爆款）。

---

## V0 现状盘点（已完成）

| 资产 | 状态 |
|---|---|
| Ozon Seller API（Client ID 4101758） | ✅ key 可用，上架 8 endpoint 实测存在 |
| 官方类目树 | ✅ 7,363 末级类目落表（`data/categories-leaf.json`） |
| Nexscope 选品链路 | ✅ 关键词漏斗（`select_products.py`）+ 类目热销接口实测 |
| 1688 图搜（官方 Ocean Gateway skill） | ✅ `sourcing_agent.py` 实测 5/6 出货源；销量排序有效；compare 补 SKU/库存 |
| 方法论 | ✅ 选品漏斗 v2（10 项修正）+ 双视角评审（3 个红色缺口） |
| 流程文档 | ✅ `pipeline.html` v1.0（含 §8–11 架构决策） |

**唯一硬阻塞**：阿里云百炼 key（AI 生图+视频）。

---

## V1 —— 流程跑通（当前迭代）

**最终目标**：一条命令从候选词跑出"已上架商品卡"，全程只有图审一次人工。
**验收标准（Definition of Done）**：
1. 输入种子词 → 产出 ≥3 张真实上架卡（含 AI 主图，过图审）；
2. 每张卡有完整 trace（为何入选/每道闸门的值/LLM 输出/prompt 版本）；
3. 三张红色缺口问题在 V1 内关闭（见下）；
4. 跑通后输出《V1 复盘》：各环节真实成本、通过率、耗时。

### V1 任务分解

| # | 任务 | 类型 | 验收 |
|---|---|---|---|
| 1 | 开通百炼 key + 生图 worker（qwen-image-3.0，3:4，OSS 转存） | 👤用户开通 + agent 实现 | 1688 原图 → 合规白底图，人工目检通过 |
| 2 | `pipeline.db` 状态机 + 串联 select→source→(trend)→econ | agent | 崩溃可续跑，重复运行不产生重复候选 |
| 3 | `trend_check.py`（ozon-product-trend，防促销脉冲） | agent | 对一个已知促销品能正确拦截 |
| 4 | `unit_econ.py`（含**推广准备金**，初期按售价 8–10% 预留） | agent | 皂液器案例能正确判负（¥23 vs 350₽） |
| 5 | 俄语文案 worker（标题/描述/属性映射，LLM + 竞品卡反查） | agent | 单类目属性映射准确率 ≥90%（人工抽 20 条） |
| 6 | 图审台 v1（本地 Web：过/打回重生/毙品；**每次点击存为 eval 标签**） | agent | 审核记录含 prompt 版本+输入，形成 golden set |
| 7 | `listing_worker.py` v1（单类目、单 SKU、限流退避） | agent | 10 张卡批量上架无 429，图片全量上传 |
| 8 | PoC 实拍：皂液器/水槽收纳 3 张卡上架 | 联合 | 卡过审上线，记录媒体步骤视频挂点实况 |

### V1 必须关闭的三个红色缺口（来自双视角评审）

| 缺口 | V1 对策 |
|---|---|
| ① 单位经济缺推广费 | 任务 4：推广准备金参数化（8–10%），真实广告数据出来后替换 |
| ② realFBS 跟卖时效劣势 | 定位改为"数据驱动铺货"；跟卖仅在"现 offer 更慢/缺货"窗口启用（trend_check 增加 offer 时效判据）；winning 品登记 FBP 候选清单 |
| ③ 无 eval 闭环 | 任务 6：审核台即 eval 采集器，prompt 进 git 版本管理 |

### V1 明确不做

多变体、视频自动化、库存自动同步、阈值自动校准、review 抽审模式、售后任何功能。

### V1 节奏

- 新店保护：**首批 ≤20 张卡**（账户健康指标 > 铺货速度）；
- 取消率/迟发率/审核驳回率任一异常 → 手动暂停，不进自动化（V2 才做保险丝）。

---

## V2 —— 无人值守

**目标**：cron 每日自动跑，人只看审核台（每天 10 分钟）。
- 审核台 v2：批量过堂 + 类目首验队列 + `review_mode: full|sample` 开关
- 保险丝：日 100 卡硬顶、429 退避、每日费用熔断、账户健康分监控（取消率/迟发率超阈自动暂停上新）
- 库存价格同步：货源断货自动清零、回货恢复；价格监控 4 次/日（应对竞对小时级改价）
- 凭证健康检查 + 异常通知（Telegram/邮件）
- 多供应商 adapter（大吉/万邦作 Ocean skill 备胎）
- 出口标准：连续 7 天无人干预运行，审核台是唯一人工触点

## V3 —— 自优化与规模化

- 阈值自动校准：候选→上架→出单命中率回归，500 词样本滚动重估
- 数据反哺：analytics/product-queries 回灌词库（需评估 Premium 4,990₽ 档）
- 多变体上架（top 1–3 动销变体，LLM 映射+审核台确认）
- 视频自动化：wan3.0-video 批量生成 + 视频审 + 挂卡（先确认媒体步骤 API）
- **FBP 路径**：winning 品转海外仓的成本/时效模型（解决 buy box 时效劣势的根本方案）
- 现金流模型：回款周期 × 预付采购的垫资测算，决定放量上限

---

## 风险登记（跨版本）

| 风险 | 等级 | 缓解 |
|---|---|---|
| Nexscope 销量数据是估算（误差 2.8–6.3×） | 高 | 只作序数；V1 内做后台真值回归标定误差带 |
| Ocean skill 免费额度收紧/停服 | 中 | V2 多供应商 adapter；保留开放平台入驻排查（登录死循环） |
| Ozon 政策变更（限流/跟卖规则） | 中 | 每周复核官方 TG 频道；保险丝可一键暂停 |
| AI 图侵权/被判信息不实 | 中 | 图审全检起步；供应商图片授权留档 |
| EAC 类目误闯 | 高 | Layer 0 黑名单 + 选品个案复核 |

---

## 当前行动（本周）

1. 👤 开通阿里云百炼，发我 key → 当天打通生图 worker（任务 1）
2. agent：pipeline.db + trend_check + unit_econ（任务 2–4，不依赖外部条件）
3. 👤 1688 控制台死循环三项自查（Chrome cookie / 支付宝主体 / 认证状态）——不阻塞 V1，但影响备胎厚度


## 配置信息
```
ALI_1688_AK=dFg3TmtvbFgzc2VvZWd3WXNBQU9yUDR6eXc5Tk1ObEZDUzA1NTFhMTEyYjAwZTMwMDA=
BAILIAN_API_KEY=your_bailian_api_key
SEERFAR_API_KEY=your_seerfar_api_key
OSS_ACCESS_KEY_ID=your_oss_access_key_id
OSS_ACCESS_KEY_SECRET=your_oss_access_key_secret
OSS_BUCKET=ozon-pipeline-img
OSS_ENDPOINT=oss-eu-central-1.aliyuncs.com
OZON_SELLER_API_KEY=your_ozon_api_key

```
