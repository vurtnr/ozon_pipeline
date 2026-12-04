#!/usr/bin/env python3
"""普通运营用户的简单中文选品页。

/select 表单 → 启动后跳转 /selection/<run_id> 热销榜单页（前端筛选 + 人工挑选确认）。
"""
import html
import json

from selection_input import MAX_CANDIDATE_COUNT

ESC = html.escape
SELECTION_IMAGE_HOSTS = frozenset({"ir.ozone.ru", "ir-20.ozone.ru"})

STYLE = """
<style>
[hidden]{display:none !important}
.selection-shell{max-width:960px;margin:0 auto;padding:30px 34px 28px}
.selection-shell.wide{max-width:1080px}
.selection-intro{padding-bottom:18px;border-bottom:1px solid var(--border)}
.selection-intro h1{font-size:30px;line-height:1.2;letter-spacing:-.02em;margin-bottom:8px;text-wrap:balance}
.selection-intro p{color:var(--dim);font-size:14px;line-height:1.55;max-width:65ch}
.selection-form{margin-top:20px;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px 16px}
.selection-field{display:grid;gap:5px;align-content:start;min-width:0;min-height:74px}
.selection-field label{font-size:13px;font-weight:600;line-height:1.3}
.selection-field input,.selection-field select{width:100%;height:42px;min-height:42px;padding:8px 11px;
border:1px solid #48505e;border-radius:8px;background:var(--card2);color:var(--text);font:inherit;transition:border-color .18s,box-shadow .18s}
.selection-field input:hover,.selection-field select:hover{border-color:#657084}
.selection-field input::placeholder{color:var(--dim)}
.selection-field input:focus,.selection-field select:focus{outline:3px solid rgba(79,140,255,.35);outline-offset:2px;border-color:var(--accent)}
.selection-field-range{grid-column:span 2}
.selection-range{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.selection-hint{color:var(--dim);font-size:11px;line-height:1.35;min-height:15px}
.selection-form .btn{grid-column:1/-1;min-height:46px;margin-top:2px;font-size:16px}
.selection-feedback{grid-column:1/-1;min-height:22px;color:var(--dim);font-size:14px;margin-top:-6px}
.selection-feedback[data-kind="error"]{color:var(--red)}
.selection-progress{grid-column:1/-1;width:100%;height:10px;accent-color:var(--accent)}
.selection-run{padding:16px 0;border-bottom:1px solid var(--border);display:grid;gap:8px}
.selection-run-actions{display:flex;gap:16px}.selection-log li{margin:10px 0}
.filter-bar{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px;margin:20px 0}
.filter-bar .selection-field{gap:4px}
.filter-bar .selection-field label{font-size:12px;color:var(--dim);font-weight:500}
.filter-bar input,.filter-bar select{width:100%;min-height:38px;padding:6px 10px;
border:1px solid var(--border);border-radius:8px;background:var(--card2);color:var(--text);font:inherit;font-size:13px}
.hot-table img{width:48px;height:48px;object-fit:cover;border-radius:6px;background:var(--card2);cursor:zoom-in}
.hot-title{max-width:280px}
.hot-cat{max-width:180px;color:var(--dim);font-size:12px}
.hot-actions{display:flex;align-items:center;gap:16px;margin-top:16px}
.hot-key-form{display:grid;gap:12px;max-width:360px;margin-top:16px}
.hot-key-form .selection-field{min-height:0}
.hot-actions .btn{grid-column:auto;margin-top:0;min-width:180px}
@media(max-width:760px){.selection-shell{padding:26px 22px 28px}
.selection-form{grid-template-columns:1fr;gap:13px}
.selection-field,.selection-field-range{grid-column:1;min-height:0}
.selection-form .btn,.selection-feedback{grid-column:1}.selection-intro h1{font-size:27px}}
</style>
"""

FORM_SCRIPT = """<script>
(() => {
  const form = document.getElementById("selection-form");
  const button = document.getElementById("selection-submit");
  const feedback = document.getElementById("selection-feedback");
  function show(message, kind) {
    feedback.textContent = message || "";
    feedback.dataset.kind = kind || "progress";
  }
  form.addEventListener("submit", async event => {
    event.preventDefault();
    button.disabled = true;
    button.textContent = "正在启动";
    show("正在准备选品", "progress");
    try {
      const response = await fetch("/api/selection-runs", {
        method: "POST", body: new URLSearchParams(new FormData(form))
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.message || "操作未完成，请稍后重试");
      location.href = "/selection/" + encodeURIComponent(payload.run_id);
    } catch (error) {
      show(error.message, "error");
      button.disabled = false;
      button.textContent = "开始选品";
    }
  });
})();
</script>"""

HOT_SCRIPT = """<script>
(() => {
  const runId = __RUN_ID__;
  const enc = encodeURIComponent;
  const statusEl = document.getElementById("hot-status");
  const progress = document.getElementById("hot-progress");
  const retryBtn = document.getElementById("hot-retry");
  const keyForm = document.getElementById("seerfar-key-form");
  const keyButton = keyForm.querySelector("button");
  const guide = document.getElementById("hot-guide");
  const filterBar = document.getElementById("filter-bar");
  const listSection = document.getElementById("list-section");
  const hotBody = document.getElementById("hot-body");
  const emptyNote = document.getElementById("hot-empty");
  const hotConfirm = document.getElementById("hot-confirm");
  const hotBack = document.getElementById("hot-back");
  const hotCount = document.getElementById("hot-count");
  const hotFeedback = document.getElementById("hot-feedback");
  const fKeyword = document.getElementById("f-keyword");
  const fCategory = document.getElementById("f-category");
  const fPriceMin = document.getElementById("f-price-min");
  const fPriceMax = document.getElementById("f-price-max");
  const fSalesMin = document.getElementById("f-sales-min");
  const fMarginMin = document.getElementById("f-margin-min");
  const fReturnMax = document.getElementById("f-return-max");
  let all = [];
  let loaded = false;
  const checked = new Set();
  function esc(s) {
    return String(s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  }
  function pct(v) { return v == null ? "—" : esc(v) + "%"; }
  function num(v) { const n = parseFloat(v); return isNaN(n) ? null : n; }
  function show(message, kind) {
    hotFeedback.textContent = message || "";
    hotFeedback.dataset.kind = kind || "progress";
  }
  async function request(url, options) {
    const response = await fetch(url, options);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.message || "操作未完成，请稍后重试");
    return payload;
  }
  function filters() {
    return {kw: fKeyword.value.trim().toLowerCase(), cat: fCategory.value,
            pmin: num(fPriceMin.value), pmax: num(fPriceMax.value),
            smin: num(fSalesMin.value), mmin: num(fMarginMin.value),
            rmax: num(fReturnMax.value)};
  }
  function matches(c, f) {
    const m = c.source_metrics || {};
    if (f.kw && !String(c.title || "").toLowerCase().includes(f.kw)) return false;
    if (f.cat && (c.categoryPath || "") !== f.cat) return false;
    if (f.pmin != null && (c.price == null || c.price < f.pmin)) return false;
    if (f.pmax != null && (c.price == null || c.price > f.pmax)) return false;
    if (f.smin != null && (c.sales == null || c.sales < f.smin)) return false;
    if (f.mmin != null && (m.grossMargin == null || m.grossMargin < f.mmin)) return false;
    if (f.rmax != null && (m.returnCancellationRate == null || m.returnCancellationRate > f.rmax)) return false;
    return true;
  }
  function imageProxyUrl(source, retry = 0) {
    if (!source) return "";
    let target = source;
    if (retry) {
      const url = new URL(source);
      if (url.hostname === "ir.ozone.ru" || url.hostname === "ir-20.ozone.ru") {
        url.hostname = retry % 2 ? "ir-20.ozone.ru" : "ir.ozone.ru";
        target = url.toString();
      }
    }
    const suffix = retry ? "&retry=" + retry : "";
    return "/api/selection-image?url=" + enc(target) + suffix;
  }
  function retryHotImage(img) {
    const attempt = Number(img.dataset.retry || 0);
    const source = img.dataset.source || "";
    if (attempt >= 3 || !source) return;
    img.dataset.retry = String(attempt + 1);
    const url = imageProxyUrl(source, attempt + 1);
    img.dataset.full = url;
    setTimeout(() => { img.src = url; }, 500 * (attempt + 1));
  }
  function rowHtml(c) {
    const m = c.source_metrics || {};
    const source = c.imageUrl || "";
    const imageUrl = imageProxyUrl(source);
    const isChecked = checked.has(String(c.ozonId)) ? " checked" : "";
    const title = esc(c.title || c.ozonId || "商品");
    const product = c.productUrl
      ? "<a href='" + esc(c.productUrl) + "' data-product-link target='_blank' rel='noopener noreferrer'>" + title + " ↗</a>"
      : title;
    return "<tr><td><input type='checkbox' name='ozon_ids' value='" + esc(c.ozonId) + "'" + isChecked
      + " aria-label='选择 " + esc(c.title || c.ozonId) + "'></td>"
      + "<td><img src='" + esc(imageUrl) + "' data-source='" + esc(source) + "' data-full='" + esc(imageUrl)
      + "' alt='" + esc(c.title || "商品图片") + "' loading='lazy'></td>"
      + "<td class='hot-title'>" + product + "</td>"
      + "<td class='hot-cat'>" + esc(c.categoryPath || "—") + "</td>"
      + "<td>" + esc(c.price ?? "—") + "</td>"
      + "<td>" + esc(c.sales ?? "—") + "</td>"
      + "<td>" + pct(m.grossMargin) + "</td>"
      + "<td>" + pct(m.returnCancellationRate) + "</td>"
      + "<td>" + esc(c.reviewRating ?? "—") + "</td>"
      + "<td>" + esc(c.score_total ?? "—") + "</td></tr>"
  }
  function renderRows() {
    const f = filters();
    const rows = all.filter(c => matches(c, f));
    hotBody.innerHTML = rows.map(rowHtml).join("");
    emptyNote.hidden = rows.length > 0;
  }
  function updateCount() { hotCount.textContent = checked.size; }
  hotBody.addEventListener("error", event => {
    if (event.target.matches("img[data-full]")) retryHotImage(event.target);
  }, true);
  hotBody.addEventListener("change", event => {
    const input = event.target;
    if (!input.matches("input[name=ozon_ids]")) return;
    if (input.checked) checked.add(input.value); else checked.delete(input.value);
    updateCount();
  });
  hotBody.addEventListener("click", event => {
    const img = event.target.closest("img[data-full]");
    if (img && img.dataset.full) openLightbox([img.dataset.full], 0);
  });
  [fKeyword, fCategory, fPriceMin, fPriceMax, fSalesMin, fMarginMin, fReturnMax]
    .forEach(el => el.addEventListener("input", renderRows));
  async function loadList() {
    const payload = await request("/api/selection-runs/" + enc(runId) + "/candidates");
    all = payload.candidates;
    const cats = [...new Set(all.map(c => c.categoryPath).filter(Boolean))].sort();
    fCategory.innerHTML = "<option value=''>全部类目</option>"
      + cats.map(c => "<option value='" + esc(c) + "'>" + esc(c) + "</option>").join("");
    filterBar.hidden = false;
    listSection.hidden = false;
    guide.hidden = false;
    renderRows();
    updateCount();
  }
  async function poll() {
    try {
      const result = await request("/api/selection-runs/" + enc(runId));
      if (result.state === "succeeded" || result.state === "sourcing_failed") {
        location.href = "/run/" + enc(runId);
        return;
      }
      if (result.state === "failed") {
        progress.hidden = true;
        statusEl.textContent = result.message;
        keyForm.hidden = !result.needs_seerfar_key;
        retryBtn.hidden = Boolean(result.needs_seerfar_key);
        return;
      }
      keyForm.hidden = true;
      retryBtn.hidden = true;
      if (result.state === "awaiting_selection") {
        progress.hidden = true;
        statusEl.textContent = result.message;
        if (!loaded) { loaded = true; await loadList(); }
        return;
      }
      statusEl.textContent = result.message;
      progress.hidden = false;
      setTimeout(poll, 1000);
    } catch (error) {
      if (loaded) { show("榜单加载失败，请刷新页面重试", "error"); return; }
      statusEl.textContent = error.message || "进度暂时无法更新，请稍后重试";
      retryBtn.hidden = false;
    }
  }
  keyForm.addEventListener("submit", async event => {
    event.preventDefault();
    keyButton.disabled = true;
    show("正在保存 Seerfar API Key", "progress");
    try {
      await request("/api/setup/seerfar", {
        method: "POST", headers: {"X-Review-Action": "configure-seerfar"},
        body: new URLSearchParams(new FormData(keyForm)),
      });
      keyForm.reset();
      show("", "");
      await poll();
      if (!retryBtn.hidden) retryBtn.focus();
    } catch (error) {
      show(error.message, "error");
    } finally {
      keyButton.disabled = false;
    }
  });
  retryBtn.addEventListener("click", async () => {
    retryBtn.hidden = true;
    try {
      await request("/api/selection-runs/" + enc(runId) + "/retry", {method: "POST"});
      poll();
    } catch (error) {
      statusEl.textContent = error.message;
      retryBtn.hidden = false;
    }
  });
  hotConfirm.addEventListener("click", async () => {
    const ids = [...checked];
    if (!ids.length) {
      show("请先勾选需要找货的商品", "error");
      return;
    }
    if (!await ozonConfirm("已选 " + ids.length + " 个候选，预计消耗 " + ids.length
        + " 次图搜。\\n请核对所选候选符合目标店铺和配送方案的限制。\\n点击「确定」表示已完成核对，并开始找货。")) return;
    hotConfirm.disabled = true;
    try {
      const body = new URLSearchParams({restrictions_checked: "1"});
      ids.forEach(id => body.append("ozon_ids", id));
      await request("/api/selection-runs/" + enc(runId) + "/approve", {
        method: "POST", headers: {"X-Review-Action": "confirm-sourcing"}, body,
      });
      filterBar.hidden = true;
      listSection.hidden = true;
      guide.hidden = true;
      statusEl.textContent = "正在匹配货源";
      progress.hidden = false;
      show("", "");
      poll();
    } catch (error) {
      show(error.message, "error");
      hotConfirm.disabled = false;
    }
  });
  hotBack.addEventListener("click", () => { location.href = "/select"; });
  poll();
})();
</script>"""


def render() -> str:
    return STYLE + f"""
<section class="selection-shell">
<div class="selection-intro"><h1>Ozon 选品助手</h1>
<p>确认条件后生成热销榜单，由你挑选商品，系统自动匹配货源；生图由你在结果页选源后批量启动。</p></div>
<form id="selection-form" class="selection-form">
<div class="selection-field"><label for="price-min">最低期望售价（元）</label>
<input id="price-min" name="price_min_cny" value="25" type="number" min="0.01" step="0.01" required></div>
<div class="selection-field"><label for="price-max">最高期望售价（元）</label>
<input id="price-max" name="price_max_cny" value="400" type="number" min="0.01" step="0.01" required></div>
<div class="selection-field"><label for="weight-max">重量上限（克）</label>
<input id="weight-max" name="weight_max_g" value="500" type="number" min="1" step="1" required></div>
<div class="selection-field"><label for="candidate-count">榜单条数</label>
<input id="candidate-count" name="candidate_count" value="20" type="number" min="1" max="{MAX_CANDIDATE_COUNT}" step="1" required>
<span class="selection-hint">热销榜单最多返回 {MAX_CANDIDATE_COUNT} 条，人工挑选后进入找货</span></div>
<div class="selection-field"><label for="gross-margin-min">毛利率下限（%）</label>
<input id="gross-margin-min" name="gross_margin_min" type="number" min="0" max="100" step="0.1" placeholder="留空不限">
<span class="selection-hint">平台估算毛利率，仅作竞品参考</span></div>
<div class="selection-field"><label for="return-rate-max">退货率上限（%）</label>
<input id="return-rate-max" name="return_rate_max" type="number" min="0" max="100" step="0.1" placeholder="留空不限">
<span class="selection-hint">平台估算退货/取消率，仅作竞品参考</span></div>
<div class="selection-field"><label for="listing-months">热销品上架时间</label>
<select id="listing-months" name="listing_months">
<option value="0">不限</option><option value="1">近 30 天</option><option value="3" selected>近 90 天</option>
<option value="6">近 180 天</option><option value="12">近 1 年</option><option value="24">近 2 年</option>
</select><span class="selection-hint">Seerfar 原生时间范围，默认近 90 天</span></div>
<div class="selection-field"><label for="seller-type">卖家类型</label>
<select id="seller-type" name="seller_type">
<option value="cross_border" selected>跨境卖家</option><option value="local">本土卖家</option>
<option value="any">不限</option>
</select><span class="selection-hint">默认只保留跨境卖家，客户端按需翻页</span></div>
<div class="selection-field"><label for="fulfillment">发货方式</label>
<select id="fulfillment" name="fulfillment">
<option value="RFBS" selected>RFBS</option><option value="FBO">FBO</option><option value="FBS">FBS</option>
<option value="FBP">FBP</option><option value="OZON">OZON</option><option value="">不限</option>
</select><span class="selection-hint">默认 RFBS，由 Seerfar 服务端筛选</span></div>
<div class="selection-field selection-field-range"><label>销量增长率（%）</label>
<div class="selection-range"><input id="sales-growth-min" name="sales_growth_min" type="number" step="any" placeholder="最低，留空不限" aria-label="销量增长率下限">
<input id="sales-growth-max" name="sales_growth_max" type="number" step="any" placeholder="最高，留空不限" aria-label="销量增长率上限"></div>
<span class="selection-hint">Seerfar 销量增长率，比较周期由平台定义</span></div>
<button class="btn" id="selection-submit" type="submit">开始选品</button>
<p class="selection-feedback" id="selection-feedback" role="status" aria-live="polite"></p>
</form></section>
""" + FORM_SCRIPT


def render_hot_page(run_id: str) -> str:
    rid = ESC(str(run_id), quote=True)
    return STYLE + f"""
<section class="selection-shell wide">
<div class="selection-intro"><h1>热销榜单</h1>
<p id="hot-status" role="status" aria-live="polite">正在加载任务状态</p>
<p class="selection-hint">任务：{rid}</p>
<p class="selection-hint" id="hot-guide" hidden>勾选需要找货的商品；已选 <span id="hot-count">0</span> 个（预计消耗相同次数图搜）。
毛利率/退货率为平台估算，仅作参考。点击商品标题查看原商品，点击主图可放大。</p></div>
<progress class="selection-progress" id="hot-progress" max="100" value="30" aria-label="选品阶段进度"></progress>
<form class="hot-key-form" id="seerfar-key-form" method="post" hidden>
<div class="selection-field"><label for="seerfar-key">Seerfar API Key</label>
<input id="seerfar-key" name="api_key" type="password" maxlength="4096" autocomplete="off" spellcheck="false" required></div>
<button class="btn" type="submit">保存 Seerfar API Key</button>
</form>
<div class="hot-actions"><button class="btn btn-ghost" id="hot-retry" type="button" hidden>重新尝试</button></div>
<div id="filter-bar" class="filter-bar" hidden>
<div class="selection-field"><label for="f-keyword">关键词</label>
<input id="f-keyword" type="search" placeholder="标题包含"></div>
<div class="selection-field"><label for="f-category">类目</label>
<select id="f-category"><option value="">全部类目</option></select></div>
<div class="selection-field"><label for="f-price-min">最低价（₽）</label>
<input id="f-price-min" type="number" min="0" step="1" placeholder="不限"></div>
<div class="selection-field"><label for="f-price-max">最高价（₽）</label>
<input id="f-price-max" type="number" min="0" step="1" placeholder="不限"></div>
<div class="selection-field"><label for="f-sales-min">最低月销量</label>
<input id="f-sales-min" type="number" min="0" step="1" placeholder="不限"></div>
<div class="selection-field"><label for="f-margin-min">毛利率 ≥（%）</label>
<input id="f-margin-min" type="number" min="0" max="100" step="0.1" placeholder="不限"></div>
<div class="selection-field"><label for="f-return-max">退货率 ≤（%）</label>
<input id="f-return-max" type="number" min="0" max="100" step="0.1" placeholder="不限"></div>
</div>
<section id="list-section" aria-label="热销商品列表" hidden>
<div style="overflow-x:auto"><table class="hot-table">
<thead><tr><th></th><th>主图</th><th>标题</th><th>类目</th><th>价格</th><th>月销量</th><th>毛利率</th><th>退货率</th><th>评价星级</th><th>选品参考分</th></tr></thead>
<tbody id="hot-body"></tbody></table></div>
<p class="selection-hint" id="hot-empty" hidden>没有符合筛选条件的商品</p>
<div class="hot-actions"><button class="btn" id="hot-confirm" type="button">确认找货</button>
<button class="btn btn-ghost" id="hot-back" type="button">返回修改条件</button></div>
</section>
<p class="selection-feedback" id="hot-feedback" role="status" aria-live="polite"></p>
</section>
""" + HOT_SCRIPT.replace("__RUN_ID__", json.dumps(str(run_id), ensure_ascii=False))


def render_runs(runs: list[dict]) -> str:
    items = []
    for run in runs:
        run_id = ESC(str(run["run_id"]), quote=True)
        if run.get("state") == "awaiting_selection":
            result = f'<a href="/selection/{run_id}">继续挑选</a>'
        elif run.get("state") == "failed" and not run.get("has_result"):
            result = f'<a href="/selection/{run_id}">处理失败任务</a>'
        elif run.get("has_result"):
            result = f'<a href="/run/{run_id}">查看结果</a>'
        else:
            result = '<span class="dim">结果尚未生成</span>'
        items.append(f"""<article class="selection-run">
<strong>{ESC(str(run.get('updated_at') or '时间未记录'))}</strong>
<span>{ESC(str(run.get('message') or '状态未知'))}</span>
<div class="selection-run-actions">{result}<a href="/runs/{run_id}/log">查看日志</a></div>
</article>""")
    return STYLE + f"""<section class="selection-shell">
<div class="selection-intro"><h1>选品记录</h1><p>查看每次选品的状态、结果和日志。</p></div>
{''.join(items) or '<p class="dim">还没有选品记录</p>'}</section>"""


def render_log(log: dict) -> str:
    events = "".join(
        f"<li><span class=\"dim\">{ESC(str(event.get('updated_at') or '时间未记录'))}</span> "
        f"{ESC(str(event.get('message') or '状态未知'))}</li>"
        for event in log.get("events") or [])
    failures = "".join(
        f"<li><strong>{ESC(str(item.get('query') or '未命名商品'))}</strong>"
        f"<br>{ESC(str(item.get('message') or '找货查询失败，请稍后重试'))}</li>"
        for item in log.get("failures") or [])
    run_id = ESC(str(log["run_id"]), quote=True)
    result = f'<a href="/run/{run_id}">查看结果</a>' if log.get("has_result") else ""
    failure_section = (f"<h2>货源失败明细（{len(log.get('failures') or [])}）</h2>"
                       f"<ol class=\"selection-log\">{failures}</ol>" if failures else "")
    return STYLE + f"""<section class="selection-shell">
<div class="selection-intro"><h1>选品日志</h1>
<p>当前状态：{ESC(str((log.get('status') or {}).get('message') or '状态未知'))}</p></div>
<div class="selection-run-actions"><a href="/runs">返回选品记录</a>{result}</div>
<h2>阶段记录</h2><ol class="selection-log">{events}</ol>{failure_section}</section>"""
