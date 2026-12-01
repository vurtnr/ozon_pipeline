"""桌面连接配置和独立 Web 入口的百炼连接页。"""


def render() -> str:
    return """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>连接百炼 · Ozon 运营助手</title>
<style>
:root{color-scheme:dark;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;background:#0f1115;color:#e6e8ec}
*{box-sizing:border-box}body{margin:0}.setup{min-height:100vh;display:grid;place-items:center;padding:32px}.panel{width:min(520px,100%);padding:32px;border:1px solid #2e3440;border-radius:16px;background:#1a1d24;box-shadow:0 18px 50px rgba(0,0,0,.24)}
h1{margin:0 0 12px;font-size:26px}.status{min-height:24px;margin:0 0 18px;color:#9aa3b2}.status[data-kind=error]{color:#ff5f57}.status[data-kind=success]{color:#34c759}.track{height:3px;margin-bottom:20px;overflow:hidden;border-radius:2px;background:#22262f}.track span{display:block;width:42%;height:100%;background:#4f8cff;animation:loading 1.4s ease-in-out infinite alternate}.hint{margin:0;color:#9aa3b2;font-size:13px;line-height:1.7}.key-form{display:grid;gap:10px;margin-top:20px;text-align:left}.key-form label{font-size:14px;font-weight:600}.key-form input{width:100%;padding:10px;border:1px solid #48505e;border-radius:8px;background:#22262f;color:#e6e8ec;font:inherit}.key-form button{min-height:44px;border:0;border-radius:8px;background:#4f8cff;color:#fff;font:inherit;font-weight:600;cursor:pointer}.key-form button:disabled{opacity:.6;cursor:wait}[hidden]{display:none!important}@keyframes loading{from{transform:translateX(-10%)}to{transform:translateX(150%)}}
</style>
</head>
<body>
<main class="setup"><section class="panel" aria-labelledby="title">
<h1 id="title">正在连接百炼</h1>
<p class="status" id="status" role="status" aria-live="polite">正在测试 API Key，请稍候…</p>
<div class="track" id="track" aria-hidden="true"><span></span></div>
<p class="hint" id="hint">连接成功后会自动进入有条件选品页面。</p>
<form class="key-form" id="key-form" hidden>
<label for="api-key">重新输入百炼 API Key</label>
<input id="api-key" type="password" autocomplete="off" spellcheck="false" required>
<button type="submit">保存并重新测试</button>
</form>
</section></main>
<script>
(async () => {
  const status = document.getElementById("status");
  const track = document.getElementById("track");
  const hint = document.getElementById("hint");
  const keyForm = document.getElementById("key-form");
  const keyInput = document.getElementById("api-key");
  const keyButton = keyForm.querySelector("button");
  async function test() {
    try {
      const response = await fetch("/api/setup/test", {method: "POST"});
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.message || "连接测试失败，请稍后重试");
      status.textContent = "连接成功，正在进入有条件选品…";
      status.dataset.kind = "success";
      hint.hidden = true;
      track.hidden = true;
      keyForm.hidden = true;
      location.replace("/select");
    } catch (error) {
      status.textContent = error.message || "连接测试失败，请稍后重试";
      status.dataset.kind = "error";
      track.hidden = true;
      hint.textContent = "请重新输入百炼 API Key 后再次测试。";
      keyForm.hidden = false;
    }
  }
  keyForm.addEventListener("submit", async event => {
    event.preventDefault();
    const apiKey = keyInput.value.trim();
    if (!apiKey) return;
    keyButton.disabled = true;
    status.textContent = "正在保存 Key 并重新测试…";
    try {
      const response = await fetch("/api/setup/configure", {
        method: "POST",
        headers: {"Content-Type": "application/x-www-form-urlencoded"},
        body: new URLSearchParams({api_key: apiKey}),
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.message || "保存失败，请重试");
      keyInput.value = "";
      await test();
    } catch (error) {
      status.textContent = error.message || "保存失败，请重试";
      status.dataset.kind = "error";
      keyButton.disabled = false;
    }
  });
  await test();
})();
</script>
</body>
</html>"""


def render_connections(*, editing: bool) -> str:
    return """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>连接配置 · Ozon 运营助手</title>
<style>
:root {
  color-scheme: dark;
  font: 15px/1.55 -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
  --canvas: #11151d;
  --surface: #1a212c;
  --ink: #edf1f8;
  --muted: #afbdcf;
  --rule: #374353;
  --input-rule: #65758c;
  --accent: #b3d2ff;
  --success: #95e0b8;
  --error: #ffb8af;
  background: var(--canvas);
  color: var(--ink);
  accent-color: var(--accent);
}
* { box-sizing: border-box; }
body, h1, h2, h3, p { margin: 0; }
[hidden] { display: none !important; }
::selection { background: var(--accent); color: var(--canvas); }
:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; }
a { color: var(--accent); text-underline-offset: 4px; }
.masthead { padding: 8px 32px; background: var(--surface); border-bottom: 1px solid var(--rule); }
.masthead-inner, main { max-width: 1100px; margin-inline: auto; }
.masthead-inner { min-height: 38px; display: flex; justify-content: space-between; align-items: center; gap: 16px; }
.masthead strong, .masthead a { font-size: .875rem; }
main { width: calc(100% - 64px); padding-top: 38px; }
h1 { font-size: 2rem; line-height: 1.25; letter-spacing: -.025em; }
#setup-intro { margin-top: 9px; color: var(--muted); }
.layout { margin-top: 32px; display: grid; grid-template-columns: minmax(170px, 206px) minmax(0, 1fr); gap: 36px; align-items: start; }
.overview { position: sticky; top: 24px; padding: 16px 18px 18px; background: var(--surface); border: 1px solid var(--rule); border-radius: 12px; }
#config-count { font-size: .875rem; font-weight: 600; font-variant-numeric: tabular-nums; }
progress { display: block; width: 100%; height: 5px; margin: 12px 0 18px; border: 0; border-radius: 4px; overflow: hidden; background: var(--rule); }
progress::-webkit-progress-bar { background: var(--rule); }
progress::-webkit-progress-value { background: var(--accent); }
progress::-moz-progress-bar { background: var(--accent); }
.overview nav { display: grid; gap: 4px; }
.overview nav a { padding: 7px 8px; margin-inline: -8px; color: var(--muted); font-size: .875rem; text-decoration: none; border-radius: 6px; }
.overview nav a:hover { color: var(--ink); background: var(--rule); }
.groups { min-width: 0; }
.group { scroll-margin-top: 24px; }
.group + .group { margin-top: 28px; }
h2 { margin-bottom: 10px; font-size: .875rem; color: var(--muted); font-weight: 600; }
h3 { font-size: 1rem; font-weight: 650; }
.connections { border-block: 1px solid var(--rule); }
.group:last-child .connections { border-bottom: 0; }
.connection { display: grid; grid-template-columns: minmax(164px, .85fr) minmax(0, 1.55fr); gap: 22px; padding: 18px 0; }
.connection + .connection { border-top: 1px solid var(--rule); }
.connection p { max-width: 30ch; margin-top: 5px; font-size: .8125rem; color: var(--muted); overflow-wrap: anywhere; }
.section-title { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 12px; }
.state { display: inline-flex; align-items: center; gap: 6px; color: var(--muted); font-size: .75rem; white-space: nowrap; }
.state::before { content: ""; width: 6px; height: 6px; border: 1px solid currentColor; border-radius: 50%; }
.state[data-ready="true"] { color: var(--success); }
.state[data-ready="true"]::before { background: currentColor; }
.fields { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 11px 12px; }
.fields-single { grid-template-columns: minmax(0, 1fr); }
.field { display: grid; gap: 5px; font-size: .8125rem; font-weight: 500; min-width: 0; }
.field input { min-height: 40px; width: 100%; padding: 8px 10px; border-radius: 7px; border: 1px solid var(--input-rule); background: var(--surface); color: var(--ink); font: inherit; font-weight: 400; caret-color: var(--accent); scroll-margin-bottom: 110px; }
.field input::placeholder { color: var(--muted); }
.auth-controls { display: flex; align-items: start; flex-wrap: wrap; gap: 8px; }
.connection .auth-note { max-width: 46ch; margin-top: 8px; }
.actions { position: sticky; bottom: 0; margin-top: 20px; min-height: 70px; padding: 12px 0; display: flex; align-items: center; justify-content: space-between; gap: 12px 18px; border-top: 1px solid var(--rule); background: var(--canvas); }
.feedback { min-width: 0; font-size: .875rem; color: var(--muted); overflow-wrap: anywhere; }
.feedback button { margin-top: 8px; }
#setup-status[data-error="true"], .connection .auth-note[data-error="true"] { color: var(--error); }
button { min-height: 40px; padding: 7px 14px; border: 1px solid transparent; border-radius: 7px; font: inherit; font-size: .875rem; font-weight: 650; background: var(--accent); color: #101b2a; cursor: pointer; white-space: nowrap; }
button:hover:not(:disabled) { background: #cce0ff; }
button:active:not(:disabled) { background: #9fc3f7; }
button:disabled { opacity: .55; cursor: default; }
.secondary { background: var(--surface); color: var(--ink); border-color: var(--input-rule); }
.secondary:hover:not(:disabled), .secondary:active:not(:disabled) { background: var(--rule); }
@media (max-width: 850px) {
  .layout { grid-template-columns: 1fr; gap: 22px; }
  .overview { position: static; display: grid; grid-template-columns: minmax(0, 160px) 1fr; gap: 0 18px; align-items: center; padding: 12px 14px; }
  progress { margin: 0; }
  .overview nav { grid-column: 1 / -1; display: flex; flex-wrap: wrap; gap: 4px 22px; margin-top: 6px; }
}
@media (max-width: 590px) {
  .masthead { padding-inline: 16px; }
  main { width: calc(100% - 32px); padding-top: 25px; }
  .layout { margin-top: 22px; }
  .connection { grid-template-columns: 1fr; gap: 10px; padding-block: 16px; }
  .connection p { max-width: 46ch; }
}
@media (max-width: 420px) {
  .fields { grid-template-columns: 1fr; }
  .actions { margin-top: 14px; flex-wrap: wrap; justify-content: end; }
  .feedback { display: none; }
  .feedback:has(> :not([hidden])) { display: block; flex: 1 0 100%; }
}
</style>
</head>
<body data-setup-mode="__MODE__">
<div class="masthead"><div class="masthead-inner">
  <strong>Ozon 运营助手</strong>
  <a id="back" href="/select" hidden>返回选品</a>
</div></div>
<main aria-labelledby="title">
  <header>
    <h1 id="title">连接配置</h1>
    <p id="setup-intro">配置选品所需的服务。店铺 API 可在上架前补齐。</p>
  </header>
  <div class="layout">
    <aside class="overview" id="overview" aria-label="配置进度" hidden>
      <p id="config-count"></p>
      <progress id="config-progress" value="0" max="5" aria-label="已配置服务"></progress>
      <nav aria-label="配置分组">
        <a href="#selection-setup">选品与找货</a>
        <a href="#listing-setup">店铺与上架</a>
      </nav>
    </aside>
    <div class="groups">
      <form id="connections" method="post" hidden>
        <section class="group" id="selection-setup" aria-labelledby="selection-title">
          <h2 id="selection-title">选品与找货</h2>
          <div class="connections">
            <section class="connection" aria-labelledby="seerfar-title">
              <div><div class="section-title"><h3 id="seerfar-title">Seerfar</h3><span class="state" data-integration="seerfar"></span></div>
              <p>提供商品热销榜单。</p></div>
              <div class="fields fields-single"><label class="field">Seerfar API Key<input type="password" name="SEERFAR_API_KEY" maxlength="4096" autocomplete="off" spellcheck="false"></label></div>
            </section>
            <section class="connection" aria-labelledby="bailian-title">
              <div><div class="section-title"><h3 id="bailian-title">百炼</h3><span class="state" data-integration="bailian"></span></div>
              <p>用于视觉识别、文案和生图。</p></div>
              <div class="fields fields-single"><label class="field">百炼 API Key<input type="password" name="BAILIAN_API_KEY" maxlength="4096" autocomplete="off" spellcheck="false"></label></div>
            </section>
            <section class="connection" aria-labelledby="sourcing-title">
              <div><div class="section-title"><h3 id="sourcing-title">1688 找货授权</h3><span class="state" data-integration="ali1688"></span></div>
              <p>在系统浏览器完成 1688 官方登录后，授权自动保存。</p></div>
              <div>
                <div class="auth-controls">
                  <button class="secondary" id="authorize" type="button">登录并授权</button>
                  <button class="secondary" id="cancel-auth" type="button" hidden>取消授权</button>
                </div>
                <p class="auth-note" id="auth-status" role="status" hidden></p>
              </div>
            </section>
          </div>
        </section>
        <section class="group" id="listing-setup" aria-labelledby="listing-title">
          <h2 id="listing-title">店铺与上架</h2>
          <div class="connections">
            <section class="connection" aria-labelledby="ozon-title" data-optional>
              <div><div class="section-title"><h3 id="ozon-title">Ozon 店铺 API</h3><span class="state" data-integration="ozon"></span></div>
              <p>在 Ozon 卖家后台的 API 密钥设置中获取凭据。连接同一店铺的电脑由同一服务分配货号，准备上架时才占号。</p></div>
              <div class="fields">
                <label class="field">Client ID<input name="OZON_CLIENT_ID" inputmode="numeric" maxlength="20" autocomplete="off" spellcheck="false"></label>
                <label class="field">API Key<input type="password" name="OZON_API_KEY" maxlength="4096" autocomplete="off" spellcheck="false"></label>
              </div>
            </section>
            <section class="connection" aria-labelledby="oss-title">
              <div><div class="section-title"><h3 id="oss-title">阿里云 OSS</h3><span class="state" data-integration="oss"></span></div>
              <p>存放上架图片。Endpoint 填写 Bucket 的公网域名。</p></div>
              <div class="fields">
                <label class="field">AccessKey ID<input type="password" name="OSS_ACCESS_KEY_ID" maxlength="4096" autocomplete="off" spellcheck="false"></label>
                <label class="field">AccessKey Secret<input type="password" name="OSS_ACCESS_KEY_SECRET" maxlength="4096" autocomplete="off" spellcheck="false"></label>
                <label class="field">Bucket<input name="OSS_BUCKET" maxlength="63" autocomplete="off" spellcheck="false"></label>
                <label class="field">Endpoint<input name="OSS_ENDPOINT" maxlength="253" autocomplete="off" spellcheck="false" data-example="oss-eu-central-1.aliyuncs.com"></label>
              </div>
            </section>
          </div>
        </section>
      </form>
      <footer class="actions">
        <div class="feedback">
          <p id="setup-status" role="status">正在读取配置…</p>
          <button id="reload-status" type="button" class="secondary" hidden>重新读取配置</button>
        </div>
        <button id="save" type="submit" form="connections" hidden>保存并进入选品</button>
      </footer>
    </div>
  </div>
</main>
<script>
(() => {
  const path = "/api/setup/connections";
  const editing = document.body.dataset.setupMode === "settings";
  const form = document.getElementById("connections");
  const inputs = Array.from(form.querySelectorAll("input[name]"));
  const states = form.querySelectorAll("[data-integration]");
  const notice = document.getElementById("setup-status");
  const authorize = document.getElementById("authorize");
  const cancel = document.getElementById("cancel-auth");
  const authNote = document.getElementById("auth-status");
  const save = document.getElementById("save");
  const reload = document.getElementById("reload-status");
  const overview = document.getElementById("overview");
  const progress = document.getElementById("config-progress");
  const count = document.getElementById("config-count");
  let authGeneration = 0;

  if (editing) {
    document.getElementById("setup-intro").textContent = "填写要替换的配置，留空保留已保存的值。";
    document.getElementById("back").hidden = false;
    save.textContent = "保存配置";
  }

  function announce(text, error = false) {
    notice.textContent = text;
    notice.hidden = !text;
    notice.dataset.error = String(error);
  }

  async function request(action, updates = new URLSearchParams()) {
    const options = action ? {
      method: "POST", headers: {"X-Review-Action": "configure-connections"}, body: updates,
    } : {cache: "no-store"};
    const response = await fetch(action ? `${path}/${action}` : path, options);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.message || "操作失败，请重试。");
    return payload;
  }

  function displayAuth(auth) {
    const pending = auth.state === "pending";
    authorize.disabled = pending;
    cancel.hidden = !pending;
    authNote.textContent = auth.message || (pending ? "请在系统浏览器完成 1688 登录。" : "");
    authNote.hidden = !authNote.textContent;
    authNote.dataset.error = String(auth.state === "failed");
  }

  function displayConfig(data) {
    const fields = new Set(data.fields);
    for (const input of inputs) {
      const configured = fields.has(input.name);
      input.placeholder = configured ? "已保存，填写以替换" : (input.dataset.example || "");
      input.required = !editing && !configured && !input.closest("[data-optional]");
    }
    let configuredCount = 0;
    for (const state of states) {
      const integration = state.dataset.integration;
      const ready = data.integrations[integration];
      configuredCount += Number(ready);
      state.dataset.ready = String(ready);
      state.textContent = ready ? (integration === "ali1688" ? "已授权" : "已保存") : "待配置";
    }
    progress.value = configuredCount;
    count.textContent = `已配置 ${configuredCount} / ${states.length} 项`;
    authorize.textContent = data.integrations.ali1688 ? "重新授权" : "登录并授权";
    displayAuth(data.auth);
  }

  function pollAuthorization(generation) {
    setTimeout(async () => {
      if (generation !== authGeneration) return;
      try {
        const data = await request();
        if (generation !== authGeneration) return;
        displayConfig(data);
        if (data.auth.state === "pending") pollAuthorization(generation);
      } catch (error) {
        if (generation === authGeneration) {
          displayAuth({state: "failed", message: "暂时无法读取授权状态，请重试。"});
        }
      }
    }, 900);
  }

  authorize.addEventListener("click", async () => {
    const generation = ++authGeneration;
    displayAuth({state: "pending", message: "正在打开 1688 官方登录页…"});
    cancel.disabled = true;
    try {
      await request("authorize");
      pollAuthorization(generation);
    } catch (error) {
      displayAuth({state: "failed", message: error.message});
    } finally {
      cancel.disabled = false;
    }
  });

  cancel.addEventListener("click", async () => {
    const generation = ++authGeneration;
    cancel.disabled = true;
    try {
      await request("cancel");
      displayConfig(await request());
    } catch (error) {
      authNote.textContent = error.message;
      pollAuthorization(generation);
    } finally {
      cancel.disabled = false;
    }
  });

  function saved(data) {
    displayConfig(data);
    const ledger = data.offer_ledger;
    if (ledger && !ledger.enabled) {
      announce(`配置已保存，同店共享发号尚未启用。${ledger.error}。核对后重新保存配置。`, true);
      if (!editing) {
        const back = document.getElementById("back");
        back.textContent = "继续选品";
        back.hidden = false;
      }
      return false;
    }
    if (editing) {
      announce(ledger ? "配置已保存，同店共享发号已启用。" : "配置已保存。");
    } else {
      location.replace("/select");
    }
    return true;
  }

  form.addEventListener("submit", async event => {
    event.preventDefault();
    save.disabled = true;
    announce("正在保存配置并检查上架准备…");
    const updates = new URLSearchParams();
    for (const input of inputs) {
      if (!input.disabled && input.value.trim()) updates.set(input.name, input.value.trim());
    }
    try {
      const data = await request(editing ? "save" : "enter", updates);
      for (const input of inputs) {
        if (updates.get(input.name) === input.value.trim()) input.value = "";
      }
      saved(data);
    } catch (error) {
      announce(error.message, true);
    } finally {
      save.disabled = false;
    }
  });

  async function load() {
    reload.hidden = true;
    announce("正在读取配置…");
    try {
      const data = await request();
      displayConfig(data);
      if (data.auth.state === "pending") pollAuthorization(++authGeneration);
      if (!editing && data.ready) {
        announce("正在检查连接配置…");
        try { if (saved(await request("enter"))) return; }
        catch (error) { announce(error.message, true); }
      } else {
        announce("");
      }
      overview.hidden = false;
      form.hidden = false;
      save.hidden = false;
    } catch (error) {
      announce(error.message, true);
      reload.hidden = false;
    }
  }

  reload.addEventListener("click", load);
  load();
})();
</script>
</body>
</html>""".replace("__MODE__", "settings" if editing else "startup")
