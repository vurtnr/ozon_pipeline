# Handoff：生图 calm 转向 + seerfar 规格机械落卡（取代 style-v1 电影感）

> 伞文档：`docs/handoffs/2026-11-16-ozon-manual-selection-imaging-handoff.md`。
> linkpix 反哺清单：`docs/research/ozon-linkpix-skills-techniques.md`（待用户拍板采纳项）。
> 契约研究：`docs/research/ozon-qwen-vl-style-prompt-optimization.md`（VL 契约仍有效，但本转向后不再用 VL 风格方向）。

## Current State（2026-11-16 17:40，易过期）

- [user-decided] 用户否决电影感：「商品原始主图和雨夜电影没有任何关系，产品就是产品…不再追求复杂的提示词。参考 linkpix 生图逻辑和规则再重新测试一版。缺失的规格、尺寸等从 seerfar 返回的数据中获取。」
- **已移除**：style_optimizer 的 VL optimize/inject/机械闸、image_worker 的 art/scene 合并 seam（style-v1 全链路删净）。`prompts/style-refs/` 两张参考图存档不再进提示词。
- **已生效**：9 卡模板风格句改 linkpix calm 规则（产品主体~65%、干净浅色、软统一光、沉稳实用、无强行戏剧）；构图留白/零文字不变量保留。
- **seerfar 规格机械落卡4**：`content_agent.seerfar_specs_text/apply_seerfar_specs`（weight→г、dimension→мм；**volume 不落**——单位口径仅蒸汽机算术自证，未知留空）；`_meta.seerfar_specs` 进 9card 卡4 溯源 sources；`imaging_queue._work` 经 `--seerfar` 传 cand.source_metrics → **真实队列自动带规格，无需额外 rollout**。
- pilot：`data/gen/pilot-5980454127/` 7/9（卡4 首次出真实规格表），calm 成品待用户目检。
- [user-decided] 姿态不变量：「遵循原始主图的商品内容不要擅自篡改其外形」。根因=保真子句漏 orientation/pose + card1/4 "standing" 置姿措辞。修：DESIGNER_PREAMBLE 单 seam 加朝向/倾斜/姿态锁定（多视角卡显式例外）；card1/2/4 去 standing 改 "orientation and pose of reference image 1"。重渲染 slot1/4 姿态回归原图（斜头下喷蒸汽）。
- pytest 277 全绿（含 test_prompt_fidelity 2 条锁不变量）；定点突变 3/3 杀伤（dimension 行/weight 行/卡4 sources）。
- 本轮成本 ≈$0.30 图 + qwen-plus×1（无 VL 调用）。
- 残留：I2I 生成式漂移仍在（手柄角度略异于源图），人工图审兜底；卡1 左下角偶现模型填平的米色块（留白区被画成色块），待观察不属本轮。

## 稳定事实

- seerfar `dimension`="220×120×90" 字符串、`weight` 克；mm 口径由 dimension×volume 算术自证（220×120×90 mm³=2.376 L=volume 字段）。
- linkpix 规则要点（T2/T7）：首图产品 65% 干净浅色、统一光向、每卡一个信息点、未知留空+待确认、部分失败保留成功项、俄区沉稳实用。其 8% 文字安全区/禁绝对化/占位纪律三小条**尚未落地**（待拍板）。
- Ozon 主图系统性带字 инфографика；pilot 无 1688 源时需裁切去字（wc300→wc1000 升分辨率）。
- 烟草类能过 check_record——禁售政策缺口仍待用户拍板。

## Next Steps

1. 用户目检 calm pilot（slot1/4 已验：产品忠实+规格真实）→ 满意则此版即生产版。
2. linkpix 零成本三小条（8% 安全区/禁绝对化/占位纪律）+ T1/T6 参考列文案 → 待拍板。
3. 烟草禁售缺口 → 待拍板。