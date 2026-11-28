# Research: qwen3-vl-plus multi-image contract for a per-product image-prompt optimizer

Date: 2026-11-16
Purpose: Primary-source (Aliyun Model Studio / DashScope docs) contract needed to build a per-product optimizer that sends ~3 reference images + text and gets back a ~2K-token JSON generation prompt. Secondary cross-check: existing local calls in this repo.
All API keys redacted as `<REDACTED>`. No code was modified.

---

## Summary

`qwen3-vl-plus` accepts multiple images per request via the OpenAI-compatible `/chat/completions` endpoint — each image is a `{"type":"image_url","image_url":{"url":...}}` item in the user-message `content` array, with either a public URL or a `data:image/jpeg;base64,...` data URI. There is no fixed per-request image cap for this model; the bound is the input token budget (max input 260,096 tokens; each image costs `h*w/1024 + 2` tokens at default `max_pixels=2,621,440` ≈ 2,562 tokens/image, or up to 16,384/image with `vl_high_resolution_images=true`). Structured output via `response_format={"type":"json_object"}` is officially supported for the Qwen3-VL-Plus series **in non-thinking mode only** (this model's default), and the prompt must contain the word "JSON". One call ≈ ¥0.03 (~US$0.004) at default resolution.

---

## Findings

### 1. Multi-image input contract (qwen3-vl-plus)

**Claim:** Qwen vision models are called through the OpenAI-compatible Chat Completions API. China (Beijing) base URL: `https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1` (migrated from legacy `https://dashscope.aliyuncs.com`, which "remains fully functional"); auth header `Authorization: Bearer $DASHSCOPE_API_KEY`; endpoint `/chat/completions`.
**Sources:** [OpenAI-compatible - Vision (help.aliyun.com)](https://help.aliyun.com/en/model-studio/qwen-vl-compatible-with-openai) — shows the Beijing/Singapore/Tokyo/Virginia base URLs and full curl examples.
**Support:** direct evidence. **Confidence:** high.

**Claim:** Message format — user message `content` is an array mixing `image_url` and `text` items; multiple `image_url` items go in the same user message ("Visual understanding models support passing multiple images in a single request, which can be used for tasks such as **product comparison** and multi-page document processing. To do this, simply include multiple image objects in the `content` array of the `user message`."). Official curl example passes 2 images (dog_and_girl.jpeg + tiger.png) and the model answers "Image 1 shows … Image 2 is …".
**Sources:** [Image and video understanding (help.aliyun.com)](https://help.aliyun.com/en/model-studio/vision) (Multiple image inputs section); [OpenAI-compatible - Vision](https://help.aliyun.com/en/model-studio/qwen-vl-compatible-with-openai) (two-image curl example + response).
**Support:** direct evidence. **Confidence:** high.

**Claim:** Image URL forms — a publicly downloadable URL **or** a Base64 data URI. Official doc: "Pass a local file (Base64 encoding or file path) — Visual understanding models support two methods for uploading local files: Base64 encoding and direct file path upload." The `data:image/jpeg;base64,{b64}` URI form appears in official help.aliyun.com examples (e.g., the Batch API doc's multiline JSONL example for multimodal models: `"data:image/jpeg;base64,{base64_image1}"`). The `detail`/`max_pixels` options can also ride on the image_url object.
**Sources:** [Image and video understanding](https://help.aliyun.com/en/model-studio/vision) (Pass a local file section); [OpenAI Batch API (help.aliyun.com)](https://help.aliyun.com/en/model-studio/batch-interfaces-compatible-with-openai); [OpenAI-compatible - Chat (help.aliyun.com)](https://help.aliyun.com/en/model-studio/qwen-api-via-openai-chat-completions).
**Support:** direct evidence for base64 support; data-URI syntax verified via official-doc excerpts in search results and corroborated by working code in this repo (sourcing_agent.py). **Confidence:** high.

**Claim:** Token/size limits (qwen3-vl-plus) — Context window 262,144; **max input 260,096 tokens**; **max output 32,768** (both thinking and non-thinking); max chain-of-thought 81,920. Image rules: width and height must both be **>10 px**; image tokens = `h_bar * w_bar / token_pixels + 2` where Qwen3-VL uses **32×32 px per token**; default `max_pixels` **2,621,440** → ~2,562 tokens/image, maximum 16,777,216 px; `vl_high_resolution_images=true` (non-standard param, `extra_body` in Python SDK) ignores `max_pixels` and fixes the cap at **16,384 tokens/image** (16,777,216 px). Downscaled automatically if over the pixel limit.
**Sources:** [qwen3-vl-plus Model Info (help.aliyun.com)](https://help.aliyun.com/en/model-studio/qwen3-vl-plus) (Context Limits table); [Image and video understanding](https://help.aliyun.com/en/model-studio/vision) (Image limits, Process high-resolution images, Calculate tokens sections).
**Support:** direct evidence. **Confidence:** high.

**Claim:** Max number of images per request — for `qwen3-vl-plus` the official docs give **no numeric cap**; "The number of images is limited by the model's total token limit for images and text. The total token count for all images and text must not exceed the model's maximum input." The newer unified models do list explicit caps: `qwen4-max` / `qwen3.8-flash` / `qwen3.7-plus` → Max images **2048**; `qwen3.7-flash` / `qwen3.6-plus/flash` / `qwen3.5-plus/flash` → **256**.
**Sources:** [Image and video understanding](https://help.aliyun.com/en/model-studio/vision); [视觉理解模型列表 (help.aliyun.com/zh/model-studio/vision-model)](https://help.aliyun.com/zh/model-studio/vision-model) and its EN twin [Text Generation and Visual Understanding](https://www.alibabacloud.com/help/en/model-studio/text-generation-model/).
**Support:** direct evidence (absence of a numeric cap for qwen3-vl-plus is a negative finding — treat 3 images as trivially safe). **Confidence:** high.

**Claim:** Thinking mode — "The `qwen3.8`, `qwen3.7`, `qwen3.6`, `qwen3.5`, and `qwen3-vl-plus` series models are hybrid thinking models… Use the `enable_thinking` parameter… **`false`: Disables thinking mode. The default value for the `qwen3-vl-plus` series models is `false`.**" Non-standard param passed via `extra_body` (Python OpenAI SDK).
**Sources:** [Image and video understanding](https://help.aliyun.com/en/model-studio/vision) (Enable or disable thinking mode).
**Support:** direct evidence. **Confidence:** high.

### 2. Officially recommended newer tiers

**Claim:** Current Model Studio guidance recommends the unified multimodal models instead of dedicated VL tiers: "**Start here**: `qwen3.7-plus` balances capability and cost. **Prioritize quality**: `qwen4-max`. **Prioritize cost**: `qwen3.8-flash`." The model-list page states "Qwen Plus, Max, and Flash accept text, images, and video and respond with text… Image or video input alone does not require switching to a VL model." `qwen3-vl-plus` remains a supported, listed VL model (structured outputs: Supported; batch supported in Beijing).
**Sources:** [Text Generation and Visual Understanding (alibabacloud.com)](https://www.alibabacloud.com/help/en/model-studio/text-generation-model/); [qwen3-vl-plus Model Info](https://help.aliyun.com/en/model-studio/qwen3-vl-plus); [视觉理解模型列表 (zh)](https://help.aliyun.com/zh/model-studio/vision-model).
**Support:** direct evidence. **Confidence:** high. (Researcher note: for this pipeline, staying on `qwen3-vl-plus` matches the two existing call sites and its cheaper ≤32K tier; a swap to `qwen3.7-plus` is possible later — same base URL, but its pricing tier starts at ≤128K input bands.)

### 3. Official pricing (China Beijing, list price, CNY per 1M tokens)

**Claim — qwen3-vl-plus** (tiered by total input tokens per request):
| Tier | Input | Output | Input implicit cache |
|---|---|---|---|
| ≤32K | 1 | 10 | 0.2 |
| 32K<input≤128K | 1.5 | 15 | 0.3 |
| 128K<input≤256K | 3 | 30 | 0.6 |

**Source:** [qwen3-vl-plus Model Info](https://help.aliyun.com/en/model-studio/qwen3-vl-plus) (Pricing tables; page notes these are original prices excluding promos — check the Model Studio console for discounts).
**Support:** direct evidence. **Confidence:** high.

**Claim — qwen-plus** (tiered): ≤128K: input 0.8 / output 2 (output-thinking 8); 128–256K: 2.4 / 20 (thinking 24); 256K–1M: 4.8 / 48 (thinking 64). Context 1,000,000; max output 32,768; Structured Outputs: Supported.
**Source:** [qwen-plus Model Info (help.aliyun.com)](https://help.aliyun.com/en/model-studio/qwen-plus).
**Support:** direct evidence. **Confidence:** high.

**Claim — per-product cost estimate (3 input images + ~2K output, qwen3-vl-plus):**
- Default resolution: 3 × 2,562 = 7,686 image tokens + ~500 text ≈ **8.2K input** (≤32K tier). Cost ≈ 8.2K × ¥1/1M + 2K × ¥10/1M = **≈ ¥0.008 + ¥0.020 = ¥0.028/call** ≈ **US$0.004** (FX 7.1 CNY/USD — researcher's assumption; Alibaba quotes CNY only).
- High-res mode (`vl_high_resolution_images=true`): 3 × 16,386 ≈ 49.2K input → ≈ ¥0.049 + ¥0.020 = **≈ ¥0.07/call** (~US$0.010). Still comfortably in the ≤128K price tier.
- `qwen-plus` is **not usable for the image path** (see Contradictions): it is text-only per its model page; a text-only fallback path (prompt rewrite without images) would cost ≈ ¥0.006/call at 2K in / 2K out.
**Support:** direct evidence for unit prices; arithmetic and FX are researcher inference. **Confidence:** medium (unit prices high; totals depend on actual image sizes).

### 4. Structured JSON output (officially supported)

**Claim:** `response_format={"type": "json_object"}` is officially supported for "**Qwen-VL (non-thinking mode): Qwen3-VL-Plus series, Qwen3-VL-Flash series**, Qwen-VL-Max series (excluding latest/snapshot), Qwen-VL-Plus series (excluding latest/snapshot)". Two hard requirements: (1) set `response_format` in the request body; (2) the system or user message **must contain the word "JSON"** (case-insensitive), otherwise the API returns 400: `'messages' must contain the word 'json' in some form, to use 'response_format' of type 'json_object'`. JSON Object mode guarantees valid JSON but **not** key names/types. The `qwen3-vl-plus` model-info page lists "Structured Outputs: Supported" in all regions.
**Sources:** [Structured output (help.aliyun.com)](https://help.aliyun.com/en/model-studio/qwen-structured-output); [qwen3-vl-plus Model Info](https://help.aliyun.com/en/model-studio/qwen3-vl-plus).
**Support:** direct evidence. **Confidence:** high.

**Claim:** `qwen3-vl-plus` defaults to non-thinking mode (see Finding 1, `enable_thinking` default `false`), so JSON mode works out of the box; if thinking is enabled, structured output is not supported for this series.
**Sources:** [Image and video understanding](https://help.aliyun.com/en/model-studio/vision) + [Structured output](https://help.aliyun.com/en/model-studio/qwen-structured-output) ("Models labeled 'non-thinking mode' support structured output only in non-thinking mode").
**Support:** direct evidence; combination is researcher inference from two official statements. **Confidence:** high.

**Claim:** JSON **Schema** mode (`{"type":"json_schema","json_schema":{...,"strict":true}}`) is **not** available for Qwen3-VL — the supported list covers qwen4-max, Qwen3.7-Plus, Qwen3.8/3.7-Flash/Max series and DeepSeek only. For strict schemas on a VL task, `qwen3.7-plus` (JSON Object + JSON Schema capable) is the migration path.
**Source:** [Structured output (help.aliyun.com)](https://help.aliyun.com/en/model-studio/qwen-structured-output) (JSON Schema supported models).
**Support:** direct evidence. **Confidence:** high.

**Claim:** Official multimodal JSON example exists: image_url + text asking for structured extraction + `response_format={"type":"json_object"}` (example uses `qwen4-max`, same contract).
**Source:** [Structured output](https://help.aliyun.com/en/model-studio/qwen-structured-output) (Image and video data processing section).
**Support:** direct evidence. **Confidence:** high.

### 5. Reference/style images to condition generation prompts (not image generation)

**Claim:** No official Model Studio document prescribes how to feed "style/reference" images to condition a *text-generation* (prompt-optimization) task. UNVERIFIED as an official pattern — none exists in the docs reviewed. Closest official anchors:
- The multi-image section explicitly names **product comparison** as the intended multi-image use case and the official example shows the model referencing "Image 1 / Image 2" by order — so ordinal instructions ("第1张是风格参考图…") are consistent with documented behavior. [Image and video understanding](https://help.aliyun.com/en/model-studio/vision).
- For the downstream generator: [文生图提示词Prompt指南 (zh)](https://help.aliyun.com/zh/model-studio/text-to-image-prompt) is Alibaba's official prompt-writing guide for text-to-image (prompt formula, style/light/composition vocabulary) — useful as the *output* vocabulary of an optimizer, not as VL conditioning guidance.
- `help.aliyun.com/zh/marketplace/image-prompt-guide` covers reference-image ("垫图") techniques but for the **YouChuan marketplace product** (image generation), a different product — not applicable.
**Support:** direct evidence for the three anchors; the overall conclusion (no official VL style-conditioning guide) is a negative finding. **Confidence:** medium.
Researcher inference for implementation: pass the 3 images as ordinary `image_url` items and describe each one's role in the text ("图1=商品主图, 图2=卖点图, 图3=风格参考"); docs neither promise nor forbid style transfer conditioning — treat the style image as descriptive evidence only.

### 6. Local call shape (SECONDARY — repo evidence, no doc claim)

**Claim:** Both existing call sites use the same endpoint and auth shape; new code can reuse them unchanged:
- `config.py` exports `BAILIAN_API_KEY` / `BAILIAN_BASE_URL` loaded from `.env`.
- `.env` (keys redacted): `BAILIAN_API_KEY=<REDACTED>`, `BAILIAN_BASE_URL=https://<WorkspaceId>.cn-beijing.maas.aliyuncs.com/compatible-mode/v1（同 .env BAILIAN_BASE_URL，域名单独脱敏）` — a workspace-specific China (Beijing) domain in the documented `{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1` form.
- `sourcing_agent.py` (~L177, `vl_same_product`): `POST BAILIAN_BASE_URL + "/chat/completions"`, model `qwen3-vl-plus`, **2 base64 data-URI images + 1 text item** in one user message; header `Authorization: Bearer <REDACTED>`.
- `image_worker.py` (~L146, `_vl_has_text`): same endpoint/model, **1 base64 image + text**.
**Sources:** repo files (read 2026-11-16): `config.py`, `.env`, `sourcing_agent.py`, `image_worker.py`. **Support:** direct evidence (local). **Confidence:** high.

---

## Contradictions

1. **Is `qwen-plus` vision-capable?** The model-list page says "Qwen Plus, Max, and Flash accept text, images, and video" ([Text Generation and Visual Understanding](https://www.alibabacloud.com/help/en/model-studio/text-generation-model/)), but the [`qwen-plus` model page](https://help.aliyun.com/en/model-studio/qwen-plus) lists **Input Modality: Text** only for the `qwen-plus` model ID (Beijing: Text/Text). Interpretation (researcher): the vision statement covers the *newer generation* (`qwen3.7-plus`, `qwen3.8-*`, `qwen4-max`), while the legacy `qwen-plus` ID remains text-only. **Do not send images to `qwen-plus`.** Unresolved which exact snapshot changes this.
2. **Stale header on the OpenAI-compatible vision page:** "Supported models: Qwen-VL, QVQ, Qwen-OCR" ([qwen-vl-compatible-with-openai](https://help.aliyun.com/en/model-studio/qwen-vl-compatible-with-openai)) conflicts with its own examples calling `qwen3-vl-plus`. Treat the examples + model-info page as authoritative.
3. **Regional price divergence:** `qwen3-vl-plus` Singapore/Germany-EU pages list different CNY prices (e.g., Singapore input ¥1.468/1M) than Beijing (¥1/1M). This repo's workspace is cn-beijing, so the Beijing table applies ([qwen3-vl-plus Model Info](https://help.aliyun.com/en/model-studio/qwen3-vl-plus)).

## Missing evidence

- **No official USD price list** for qwen3-vl-plus/qwen-plus on help.aliyun.com model pages (CNY only); third-party USD figures ($0.20/$1.60 per 1M for qwen3-vl-plus, model-prices.com) were seen but are not primary — UNVERIFIED, not used.
- **No numeric max-image count** published for `qwen3-vl-plus` (only the token-budget rule). A hard cap could exist server-side; 3 images (≈24K input tokens worst case high-res) is far inside all documented budgets.
- **Exact data-URI prefix table** (e.g., allowed MIME types) not enumerated in the retrieved primary text; base64 support itself is documented and repo code works with `data:image/jpeg;base64,`.
- **Official VL "style-image conditioning" guidance**: absent (see Finding 5). Whether deliberately ordered reference images measurably improve prompt style fidelity is untested — needs an A/B, not a doc.
- Console promotional discounts (console-only) not captured; list prices may overstate real cost.

## Sources

Kept:
- qwen3-vl-plus Model Info — limits, pricing, structured outputs, rate limits (RPM 3000 / TPM 5M Beijing): https://help.aliyun.com/en/model-studio/qwen3-vl-plus
- Image and video understanding (EN) — multi-image rule, base64, image limits, token formula, thinking mode: https://help.aliyun.com/en/model-studio/vision
- OpenAI-compatible - Vision — base URLs, auth, two-image curl example: https://help.aliyun.com/en/model-studio/qwen-vl-compatible-with-openai
- Structured output — json_object/json_schema modes, model support matrix, multimodal JSON example: https://help.aliyun.com/en/model-studio/qwen-structured-output
- qwen-plus Model Info — pricing, text-only modality: https://help.aliyun.com/en/model-studio/qwen-plus
- 视觉理解/文本生成模型列表 (zh) — current model recommendations, Max images table: https://help.aliyun.com/zh/model-studio/vision-model
- Text Generation and Visual Understanding (EN twin): https://www.alibabacloud.com/help/en/model-studio/text-generation-model/
- 文生图提示词Prompt指南 — official image-gen prompt vocabulary: https://help.aliyun.com/zh/model-studio/text-to-image-prompt
- OpenAI Batch API — official base64 data-URI example for multimodal models: https://help.aliyun.com/en/model-studio/batch-interfaces-compatible-with-openai
- Local (secondary): `config.py`, `.env`, `sourcing_agent.py`, `image_worker.py` — live endpoint/auth/model shape.

Rejected/deprioritized:
- model-prices.com, ai.gotry.io, TypingMind, modelschemas.com, aiapbot.com, docs.nen.com.tw — third-party aggregators; stale or non-primary.
- github.com/QwenLM/Qwen3-VL issues (#1989, #610), qianwen-ai/qwencloud skill docs — community/derivative, not official Aliyun docs.
- help.aliyun.com/zh/marketplace/image-prompt-guide — different product (YouChuan image generation).
- Hologres/DTS/AgentOne billing pages — same numbers second-hand through other products.

## Next steps

- A/B 3 images default vs `vl_high_resolution_images=true` on 20 products to check whether extra visual tokens (8K vs 49K) improve prompt fidelity enough to justify ~2.5× cost.
- If JSON Schema strictness becomes necessary, evaluate `qwen3.7-plus` (supports json_schema strict + images) on the same base URL.
- Confirm actual billed cost from one real call's `usage.prompt_tokens` (verify the ~2,562 tokens/image estimate) before committing per-product budget math.
