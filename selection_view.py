#!/usr/bin/env python3
"""普通运营用户的简单中文选品页。"""
import html
import json

ESC = html.escape

STYLE = """
<style>
.selection-shell{max-width:760px;margin:0 auto;padding:52px 28px}
.selection-intro h1{font-size:30px;line-height:1.25;margin-bottom:12px;text-wrap:balance}
.selection-intro p{color:var(--dim);font-size:15px;max-width:65ch}
.selection-form{margin-top:34px;display:grid;grid-template-columns:1fr 1fr;gap:22px 18px}
.selection-field{display:grid;gap:8px}.selection-field-full{grid-column:1/-1}
.selection-field label{font-size:14px;font-weight:600}
.selection-field input,.selection-field select{width:100%;min-height:46px;padding:10px 12px;
border:1px solid var(--border);border-radius:8px;background:var(--card2);color:var(--text);font:inherit}
.selection-field input::placeholder{color:var(--dim)}
.selection-field input:focus,.selection-field select:focus,.selection-submit:focus-visible{
outline:3px solid rgba(79,140,255,.35);outline-offset:2px;border-color:var(--accent)}
.selection-hint{color:var(--dim);font-size:12px}
.selection-submit{grid-column:1/-1;min-height:48px;margin-top:8px;border:0;border-radius:8px;
background:var(--accent);color:white;font-family:inherit;font-size:16px;font-weight:600;cursor:pointer}
.selection-submit:hover{filter:brightness(1.08)}.selection-submit:disabled{cursor:wait;opacity:.65}
.selection-feedback{grid-column:1/-1;min-height:26px;color:var(--dim);font-size:14px}
.selection-feedback[data-kind="error"]{color:var(--red)}
@media(max-width:600px){.selection-shell{padding:32px 18px}.selection-form{grid-template-columns:1fr}
.selection-field-full,.selection-submit,.selection-feedback{grid-column:1}.selection-intro h1{font-size:26px}}
</style>
"""


POLL_SCRIPT = """<script>
(() => {
  const form = document.getElementById("selection-form");
  const button = document.getElementById("selection-submit");
  const feedback = document.getElementById("selection-feedback");
  let active = __ACTIVE_RUN__;
  let retry = "";
  function show(message, kind) {
    feedback.textContent = message || "";
    feedback.dataset.kind = kind || "progress";
  }
  async function request(url, options) {
    const response = await fetch(url, options);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.message || "操作未完成，请稍后重试");
    return payload;
  }
  function readyToRetry(runId) {
    active = "";
    retry = runId || "";
    button.disabled = false;
    button.textContent = "重新尝试";
  }
  async function poll(runId) {
    try {
      const result = await request("/api/selection-runs/" + encodeURIComponent(runId));
      if (result.state === "succeeded") {
        show("选品完成，正在打开结果", "progress");
        location.href = "/run/" + encodeURIComponent(runId);
        return;
      }
      if (result.state === "failed") {
        show(result.message, "error");
        readyToRetry(runId);
        return;
      }
      show(result.message, "progress");
      setTimeout(() => poll(runId), 1000);
    } catch (error) {
      show(error.message || "进度暂时无法更新，请稍后重试", "error");
      readyToRetry(runId);
    }
  }
  form.addEventListener("submit", async event => {
    event.preventDefault();
    button.disabled = true;
    button.textContent = "正在选品";
    show("正在准备选品", "progress");
    try {
      const url = retry ? "/api/selection-runs/" + encodeURIComponent(retry) + "/retry"
                        : "/api/selection-runs";
      const result = await request(url, {
        method: "POST", body: new URLSearchParams(new FormData(form))
      });
      retry = "";
      active = result.run_id;
      poll(active);
    } catch (error) {
      show(error.message, "error");
      readyToRetry("");
    }
  });
  if (active) {
    button.disabled = true;
    button.textContent = "正在选品";
    poll(active);
  }
})();
</script>"""


def render(active_run: str | None, categories: list[str]) -> str:
    options = "".join(f'<option value="{ESC(name, quote=True)}">{ESC(name)}</option>'
                      for name in categories)
    feedback = "选品任务正在进行，正在恢复进度" if active_run else ""
    return STYLE + f"""
<section class="selection-shell">
<div class="selection-intro"><h1>Ozon 选品助手</h1>
<p>选择类目，其他条件已为你填好。确认后，系统会自动分析商品并匹配货源。</p></div>
<form id="selection-form" class="selection-form">
<div class="selection-field selection-field-full"><label for="category">类目</label>
<select id="category" name="category" required>
<option value="" selected disabled>请选择类目</option>{options}</select></div>
<div class="selection-field"><label for="price-min">最低期望售价（元）</label>
<input id="price-min" name="price_min_cny" value="25" type="number" min="0.01" step="0.01" required></div>
<div class="selection-field"><label for="price-max">最高期望售价（元）</label>
<input id="price-max" name="price_max_cny" value="400" type="number" min="0.01" step="0.01" required></div>
<div class="selection-field"><label for="weight-max">重量上限（克）</label>
<input id="weight-max" name="weight_max_g" value="500" type="number" min="1" step="1" required></div>
<div class="selection-field"><label for="candidate-count">候选数量</label>
<input id="candidate-count" name="candidate_count" value="20" type="number" min="1" max="50" step="1" required>
<span class="selection-hint">评分后最多进入找货的商品数</span></div>
<button class="selection-submit" id="selection-submit" type="submit">开始选品</button>
<p class="selection-feedback" id="selection-feedback" role="status" aria-live="polite">{feedback}</p>
</form></section>
""" + POLL_SCRIPT.replace("__ACTIVE_RUN__", json.dumps(active_run or "", ensure_ascii=False))
