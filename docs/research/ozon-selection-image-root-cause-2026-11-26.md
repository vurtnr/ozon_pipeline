# 热销榜单商品图片持续破图根因研究

研究日期：2026-11-26

## 摘要

当前破图不是单一的“Seerfar 没有图片”问题，而是两个独立故障叠加后表现为同一个 404。

1. **新代码路径存在，但上游网络失败被压成了 404。** Seerfar 返回的 `imageUrl` 已写入 `candidates.json`，前端也把它编码到同源 `/api/selection-image?url=...`。当前 `review_server.py` 的代理会校验地址，再用 Python `urllib.request.urlopen()` 访问 Ozon 图片。DNS 解析、连接或 TLS 失败属于 `OSError`，被 `do_GET()` 捕获后统一返回正文 `404` 和 HTTP 404。因此浏览器看到的 404 不能单独证明代理路由不存在或图片不存在。
2. **至少有一个旧进程确实没有新路由。** 本机 `127.0.0.1:8091` 的 Python 进程启动于 2026-11-14，而当前 `review_server.py` 修改时间为 2026-11-26。对 8091 的 `/selection/<run>`、`/api/selection-runs/.../candidates` 和 `/api/selection-image` 均得到正文为 `404` 的裸 404。若浏览器页面来自 8091，前端即使在源码中已经改为代理 URL，也不会使用新进程的处理器。
3. **临时为 Python 进程设置正确的 HTTPS HTTP 代理后，完全相同的代理代码可以拿到图片。** 对样本图片 `https://ir.ozone.ru/s3/multimedia-1-c/wc300/20710408116.jpg`，无代理时 DNS 返回 `gaierror`，处理器返回 `404`。设置 `https_proxy=http://127.0.0.1:7897` 后，处理器返回 HTTP 200、`image/webp`、21700 字节，WebP 解码为 225×300。

当前最高概率根因是 **后端进程的出站网络未使用可用代理，且错误映射丢失了真实异常**。若实际浏览器正在访问 8091，则还同时存在 **旧进程或错误端口**。浏览器同源策略本身不是当前证据支持的根因，因为页面和代理 URL 使用同一协议、主机和端口，且同一处理器在代理可用时成功返回图片。

## 现象和范围

现象是热销榜单的 `<img>` 显示破图，开发者工具或命令行请求 `/api/selection-image` 得到 404。研究范围是：

```text
Seerfar productReport/search/ozon
  → response.data.records[].imageUrl
  → select_from_pool.to_candidate()
  → data/runs/<run_id>/candidates.json
  → selection_runner.selection_candidates()
  → /api/selection-runs/<run_id>/candidates
  → selection_view.js rowHtml()
  → <img src="/api/selection-image?url=..."></img>
  → review_server.fetch_selection_image()
  → Python urllib.request.urlopen()
  → Ozon ir.ozone.ru / ir-20.ozone.ru
```

GLOSSARY 将 Candidate 定义为人工从热销榜单选出的 Ozon 热销商品，并将 `query + ozon_id` 作为唯一键。热销榜单图片属于候选记录的展示证据，不是生成图或 1688 货源图片。[GLOSSARY.md](../../GLOSSARY.md#31)

## 事实链

### 1. Seerfar 响应确实有图片字段

项目客户端调用 `POST https://api.seerfar.cn/open-api/productReport/search/ozon`，并设置授权请求头。授权值没有被读取、输出或写入本报告。[seerfar_client.py](../../seerfar_client.py#97-107) [seerfar_client.py](../../seerfar_client.py#177-179)

Seerfar 的官方 Open API 配置把该接口标为 `POST /open-api/productReport/search/ozon`，响应字段 `data.records.imageUrl` 的中文描述为“商品图片链接”，英文描述为 “Product image link”。官方响应示例中包含形如 `https://ir.ozone.ru/s3/multimedia-1-9/wc300/7599846609.jpg` 的 Ozon 图片地址。[Seerfar 官方 API 文档](http://doc.seerfar.cn/api-docs.html?lang=zh-CN) [官方文档配置及接口定义](http://doc.seerfar.cn/api-docs.config.json)

当前本地四个候选文件共 66 条记录。脱敏扫描只输出主机、数量和可公开的图片 ID，不输出任何凭证。结果是：

```text
run-20261126-120210-449256 total 6 host_counts {'ir.ozone.ru': 5, 'ir-20.ozone.ru': 1} allowlist_pass 6
run-20261126-125951-052767 total 20 host_counts {'ir.ozone.ru': 20} allowlist_pass 20
run-20261126-133652-694038 total 20 host_counts {'ir.ozone.ru': 20} allowlist_pass 20
run-20261126-141650-256275 total 20 host_counts {'ir.ozone.ru': 20} allowlist_pass 20
```

样本地址为 `https://ir.ozone.ru/s3/multimedia-1-c/wc300/20710408116.jpg`。它只包含允许保留的商品图片 ID，不包含凭证。

### 2. `imageUrl` 被原样落盘并通过候选 API 返回

`select_from_pool.to_candidate()` 将 Seerfar 记录的 `imageUrl` 原样放入候选契约，并把完整记录放入 `source_metrics`。之后 `run()` 将候选写入 `data/runs/<run_id>/candidates.json`。[select_from_pool.py](../../select_from_pool.py#66-84) [select_from_pool.py](../../select_from_pool.py#178-188)

`selection_runner.selection_candidates()` 直接读取该文件中的 `candidates` 数组并返回。它没有重写图片地址，也没有把图片下载到本地。[selection_runner.py](../../selection_runner.py#134-139)

对运行目录 `run-20261126-141650-256275` 做了磁盘与 HTTP 对照。当前能返回榜单数据的实例给出 HTTP 200、20 条候选，HTTP 返回的 `imageUrl` 序列与磁盘文件一致，并且每条记录的顶层 `imageUrl` 与 `source_metrics.imageUrl` 一致。这个结果排除了“候选 API 在返回时丢掉或改坏图片 URL”。

### 3. 浏览器并没有直接加载 Ozon 图片

前端 `imageProxyUrl()` 将每个非空源地址编码为相对 URL `/api/selection-image?url=`。重试时只在两个允许的 Ozon 主机之间切换，并增加 `retry` 查询参数。`rowHtml()` 生成的 `<img>` 的 `src`、`data-full` 都是该同源代理地址。[selection_view.py](../../selection_view.py#145-175)

图片加载错误事件最多触发三次延迟重试。它只改变 `img.src`，不会修正代理配置、重启后端或改变页面所在端口。[selection_view.py](../../selection_view.py#158-191)

这里的相对 URL 使用页面当前的协议、主机和端口。HTML 标准定义同源要求协议、主机和端口都相同。[WHATWG HTML Standard，Origins](https://html.spec.whatwg.org/multipage/browsers.html#concept-origin)

`<img>` 会根据 `src` 获取图片资源。未设置 `crossorigin` 时，浏览器发送非 CORS 图片请求，响应可用于显示，但不能把跨源图片数据读入 canvas。当前页面通过同源后端获取图片，不需要 Ozon CDN 返回 CORS 头才能显示。[MDN `<img>`](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/img)

### 4. 当前后端的允许列表和错误映射

`fetch_selection_image()` 只接受：

- `https` 协议
- 主机 `ir.ozone.ru` 或 `ir-20.ozone.ru`
- 以 `/s3/` 开始的路径
- 没有 URL 用户名和密码
- 上游 `Content-Type` 为 `image/jpeg`、`image/png` 或 `image/webp`
- 响应体不超过 5 MiB

通过地址校验后，代码构造 `urllib.request.Request`，只添加 `User-Agent: Mozilla/5.0`，然后调用 `urllib.request.urlopen(request, timeout=15)`。[review_server.py](../../review_server.py#55-72)

路由只在精确路径 `/api/selection-image` 上触发。任何 `OSError` 或 `ValueError` 都被吞掉，并返回 `self._send(b"404", code=404)`。因此以下各类不同故障会在浏览器看到同样的响应：

- 地址不符合允许列表
- DNS 解析失败
- 代理连接失败
- TCP 连接失败
- TLS 建立失败并以 `OSError` 传播
- 上游返回 HTTP 错误，因为 `urllib.error.HTTPError` 是 `URLError`/`OSError` 的子类
- 上游返回非图片 MIME 类型
- 图片超出 5 MiB

[review_server.py](../../review_server.py#1364-1370) [Python `urllib.error` 官方文档](https://docs.python.org/3.13/library/urllib.error.html)

HTTP 404 的标准语义是服务器没有找到目标资源，或者不愿透露它存在。但本项目的处理器主动把多个内部异常映射为 404，故外部状态码在这里没有足够诊断能力。[RFC 9110，404 Not Found](https://www.rfc-editor.org/rfc/rfc9110.html#name-404-not-found)

### 5. Python urllib 如何决定是否走代理

Python 官方文档说明，若检测到 `*_proxy` 环境变量，默认 opener 会安装 `ProxyHandler`，请求会通过代理。`getproxies()` 先扫描不区分大小写的环境变量，在 macOS 上没有环境变量配置时还会读取系统配置。若大小写变量同时存在且冲突，小写优先。[Python `urllib.request.urlopen()`](https://docs.python.org/3.13/library/urllib.request.html#urllib.request.urlopen) [Python `urllib.request.getproxies()`](https://docs.python.org/3.13/library/urllib.request.html#urllib.request.getproxies)

CPython 3.13.9 源码显示，`ProxyHandler` 从代理映射中读取协议键，检查 `proxy_bypass(req.host)`，然后把代理设置到 request。对 HTTPS 请求，默认 HTTP 代理由 HTTP CONNECT 建立隧道，之后再进行 TLS。[CPython `urllib.request.py`](https://github.com/python/cpython/blob/v3.13.9/Lib/urllib/request.py#L752-L790) [CPython `urllib.request.py`](https://github.com/python/cpython/blob/v3.13.9/Lib/urllib/request.py#L1270-L1325)

本机当时的脱敏检查结果如下：

```text
python3 3.13.9
http_proxy unset
https_proxy unset
all_proxy unset
no_proxy unset
HTTP_PROXY unset
HTTPS_PROXY unset
ALL_PROXY unset
NO_PROXY unset
scutil --proxy
HTTPEnable 0
HTTPSEnable 0
ProxyAutoConfigEnable 0
SOCKSEnable 0
```

这表示运行该命令的 shell 没有提供代理环境变量，macOS 系统代理开关也没有提供可供 `urllib` 自动发现的 HTTP/HTTPS 代理。后台进程的命令环境检查同样只输出代理键数量，结果为 0。不能据此证明所有用户启动方式都永远没有代理，但能证明被检查的当前后端进程没有继承这些环境变量。

`config.py` 只从 `.env` 加载应用凭证与业务端点，没有配置或安装 urllib 代理。[config.py](../../config.py#1-25)

### 6. DNS、代理和源站的分层探测

#### 无代理路径

对样本地址分别使用 Python `urllib`、`curl --noproxy '*'` 和系统 `socket.getaddrinfo()`，均在本机解析阶段失败：

```text
DNS ir.ozone.ru gaierror 8
urllib-direct ir.ozone.ru URLError gaierror 8
curl ir.ozone.ru exit=6 Could not resolve host
DNS ir-20.ozone.ru gaierror 8
urllib-direct ir-20.ozone.ru URLError gaierror 8
curl ir-20.ozone.ru exit=6 Could not resolve host
```

Python 官方文档规定，`socket.gaierror` 是 `getaddrinfo()` 等地址解析函数产生的地址相关错误，错误码对应 `EAI_*`。[Python `socket.gaierror`](https://docs.python.org/3.13/library/socket.html#socket.gaierror)

curl 官方错误码文档将 6 定义为无法解析远端主机，将 7 定义为无法连接主机或代理，将 28 定义为超时，将 35 定义为 TLS 握手问题。[curl 官方错误码](https://curl.se/libcurl/c/libcurl-errors.html)

同一探测中 `example.com` 和 `doc.seerfar.cn` 可由本机解析并访问，说明不是所有 DNS 都失败。通过 Google Public DNS 与 Cloudflare DoH 查询，两个 Ozon 图片主机都有真实 A 记录，`Status=0`。例如 `ir.ozone.ru` 返回 CNAME 链和 `185.73.*` 地址，`ir-20.ozone.ru` 返回 `148.222.*` 地址。本机系统的 `dig` 也报告 `NOERROR`，但本机 `getaddrinfo()` 返回 `EAI_NONAME`。DoH 是独立的 DNS 查询路径，不能替代后端实际连接，但它证明目标域名在公共 DNS 中存在。[Google Public DNS JSON API](https://developers.google.com/speed/public-dns/docs/doh/json) [Cloudflare DNS over HTTPS JSON](https://developers.cloudflare.com/1.1.1.1/encryption/dns-over-https/make-api-requests/dns-json/)

一个额外的环境线索是，本机 mihomo 配置使用 `enhanced-mode: fake-ip`、`fake-ip-range: 198.18.0.1/16`，混合代理端口为 7897，系统代理开关为关闭。mihomo 官方说明 fake-IP 模式和混合端口分别用于 DNS 返回和同时接受 HTTP/SOCKS5 代理协议。[mihomo DNS 文档](https://wiki.metacubex.one/en/config/dns/) [mihomo 端口文档](https://wiki.metacubex.one/en/config/inbound/port/)

因此“公共 DNS 有记录”与“当前 Python 进程直连能解析”可以同时成立。最直接的解释是，本机直连解析路径受网络环境影响，而可用的 mihomo 代理路径需要应用显式使用。

#### 代理路径

本机 7897 TCP 端口可连接。使用 HTTP 代理对 HTTPS 图片请求时，curl 输出：

```text
connect=200 http=200 mime=image/webp bytes=21700 tls_verify=0
```

通过 HTTP 代理的 curl 命令能够完成 CONNECT、TLS 和图片下载。使用 `https_proxy=http://127.0.0.1:7897` 启动一份只加载 `review_server.py` 图片函数和 Handler 的临时进程，对真实代理路由做了最小复现：

```text
default 404 text/html; charset=utf-8 3 image_signature False bare404 True upstream URLError gaierror 8
connect original local 200 image/webp 21700 image_signature True bare404 False upstream_http_connect True decoded WEBP (225, 300)
connect changed host local 200 image/webp 21700 image_signature True bare404 False upstream_http_connect True decoded WEBP (225, 300)
connect alternate original local 200 image/webp 18086 image_signature True bare404 False upstream_http_connect True decoded WEBP (225, 300)
```

测试只打印图片格式、尺寸、字节数和公共图片 ID，没有打印代理配置中的凭证。这个结果将“后端代理函数逻辑错误”与“未配置可用出站路径”区分开来。代理可用时，同一 allowlist、同一 `urllib.request.urlopen()`、同一响应 MIME 检查和同一 5 MiB 限制都能成功。

HTTP 代理规范要求客户端通过 CONNECT 请求建立到目标的隧道，之后在隧道中进行 TLS。RFC 9110 对 CONNECT 的定义和隧道状态作出说明。[RFC 9110，CONNECT](https://www.rfc-editor.org/rfc/rfc9110.html#name-connect)

### 7. 进程和端口证据

本机出现了三个相关监听端口状态：

```text
127.0.0.1:8091  python3 review_server.py  启动于 Nov 14 23:07:18
127.0.0.1:55704 python3 desktop_backend.py 启动于 Nov 26 13:36:16
127.0.0.1:1420  node Vite 开发服务器
```

当 55704 进程仍在运行时：

```text
55704 /api/selection-runs/run-20261126-141650-256275/candidates
200 application/json; charset=utf-8 70580 bytes

55704 /selection/run-20261126-141650-256275
200 text/html; charset=utf-8 48562 bytes
contains /api/selection-image, img[data-full], imageProxyUrl

55704 /api/selection-image?url=<encoded sample>
404 text/html; charset=utf-8 3 bytes, body=404
```

这三项同时成立，说明 55704 的新路由和榜单 API 存在，图片代理已被调用，但代理内部上游请求失败后返回了裸 404。

对 8091 的相同请求：

```text
8091 /selection/run-20261126-141650-256275 404 text/html; charset=utf-8 3 bytes, body=404
8091 /api/selection-runs/run-20261126-141650-256275/candidates 404 text/html; charset=utf-8 3 bytes, body=404
8091 /api/selection-image?url=<encoded sample> 404 text/html; charset=utf-8 3 bytes, body=404
```

当前源码中的 `/selection/<run_id>`、`/api/selection-runs/...` 和 `/api/selection-image` 路由都存在。[review_server.py](../../review_server.py#1241-1258) [review_server.py](../../review_server.py#1364-1391)

当前源码 `review_server.py` 修改时间为 2026-11-26 13:23:06，而 8091 对应 Python 进程启动于 2026-11-14。这个时间差与 8091 对新路径全部返回裸 404 的行为一致。它是旧进程或错误服务实例的直接证据，不能把它与 55704 的上游 DNS 404 混为一谈。

桌面入口会动态分配本地端口，启动 `desktop_backend.py`，通过 `OZON_RUNTIME_ROOT` 指向运行目录，然后把浏览器导航到动态端口的 `/setup`。[desktop/src-tauri/src/main.rs](../../desktop/src-tauri/src/main.rs#240-294) 前端启动成功后使用 `window.location.replace(url)` 跳转到该动态后端。[desktop/src/main.ts](../../desktop/src/main.ts#22-43)

如果页面地址栏是 `http://127.0.0.1:8091/...`，相对的 `/api/selection-image` 会请求 8091。如果页面地址栏是 `http://127.0.0.1:55704/...`，则会请求 55704。如果页面仍停留在 `1420`，相对请求会发给 Vite 开发服务器，实测它对 `/api/selection-image` 返回 Vite HTML 的 200，而不是图片。这三种情况在浏览器网络面板中可由请求端口直接证伪。

## 最小复现

### A. 只验证数据和前端地址

```bash
python3 - <<'PY'
import json
from pathlib import Path
p = Path('data/runs/run-20261126-141650-256275/candidates.json')
rows = json.loads(p.read_text())['candidates']
assert rows
assert all((r.get('imageUrl') or '').startswith('https://') for r in rows)
print('candidates', len(rows), 'first_image_host', rows[0]['imageUrl'].split('/')[2])
PY
```

脱敏输出摘要：

```text
candidates 20 first_image_host ir.ozone.ru
```

### B. 直接证明无代理不是 HTTP 404

```bash
curl -q -sS --noproxy '*' --max-time 20 -A 'Mozilla/5.0' \
  -o /dev/null -w 'http=%{http_code} mime=%{content_type} bytes=%{size_download}\n' \
  'https://ir.ozone.ru/s3/multimedia-1-c/wc300/20710408116.jpg'
```

输出：

```text
curl: (6) Could not resolve host: ir.ozone.ru
http=000 mime= bytes=0
```

`http=000` 表示 curl 没收到源站 HTTP 响应。它不是源站返回的 HTTP 404。

### C. 证明代理可用

```bash
curl -q -sS --noproxy '' --proxy 'http://127.0.0.1:7897' \
  --max-time 20 -A 'Mozilla/5.0' -o /dev/null \
  -w 'connect=%{http_connect} http=%{http_code} mime=%{content_type} bytes=%{size_download} tls_verify=%{ssl_verify_result}\n' \
  'https://ir.ozone.ru/s3/multimedia-1-c/wc300/20710408116.jpg'
```

输出：

```text
connect=200 http=200 mime=image/webp bytes=21700 tls_verify=0
```

### D. 验证代理后的当前 Handler

临时 Python 进程只从 `review_server.py` AST 加载 `SELECTION_IMAGE_MAX_BYTES`、`SELECTION_IMAGE_HOSTS`、`fetch_selection_image()` 和 `Handler`，不启动业务服务，不读取 `.env`，不打印环境变量值。它分别在未设置代理和设置 `https_proxy=http://127.0.0.1:7897` 时访问同一图片。

输出摘要：

```text
default ... local 404 ... bare404 True upstream URLError gaierror 8
connect original ... local 200 image/webp 21700 image_signature True bare404 False decoded WEBP (225, 300)
```

## 假设排序和可证伪预测

| 排名 | 假设 | 当前证据 | 可证伪预测 |
|---|---|---|---|
| 1 | **Python 后端没有使用可用代理，直连 DNS 失败。** | 当前 shell 与后端进程没有 proxy 环境变量。`getaddrinfo()`、urllib 直连和 curl 直连都报解析失败。加 `https_proxy=http://127.0.0.1:7897` 后同一 Handler 返回并解码图片。 | 在实际启动后端的同一环境执行 `python3 -c 'import urllib.request; print(urllib.request.getproxies())'` 应显示没有 `https` 映射，或用代理启动后 `/api/selection-image` 应从 404 变为 200。若实际后端已有可用代理且仍返回同样的上游 200，则此假设不成立。 |
| 2 | **浏览器连接了 8091 的旧进程。** | 8091 进程启动于 11-14，当前源码修改于 11-26。8091 的新路径全部返回裸 404，55704 的候选 API 与榜单页面已存在。 | 在地址栏或 DevTools 中确认请求端口为 8091 时，重启该进程或切到当前动态端口后，`/selection/<run>` 应从 404 变为 200。若请求明确到 55704 且仍返回路由级裸 404，旧进程假设不成立。 |
| 3 | **浏览器停留在 1420 的 Vite 页面，API 相对 URL 未代理到 Python。** | 1420 对这些路径返回 Vite HTML 200，且不包含后端 API 响应。桌面正常入口会导航到动态 Python 端口。 | 若 DevTools 显示图片请求主机端口为 1420，配置 Vite 代理或改用后端地址后，响应应变为图片。若请求端口为 55704/正确后端端口，此假设不成立。 |
| 4 | **代理端口或协议配置错误。** | mihomo 文档说明 HTTP/SOCKS5/mixed 端口的协议含义。7897 当前可连，HTTP CONNECT 成功。7890、7898 在本机未监听。对 7890 得到 curl code 7，错误协议或错误端口会表现为连接失败、协议错误或超时。 | 用实际后端进程的 `https_proxy` 做一次探测。正确的 HTTP mixed 端口应在代理服务器侧看到 CONNECT，并得到上游 HTTP 200。错误端口预测为 `ConnectionRefusedError`、curl 7 或 28，而不是应用内部 404。 |
| 5 | **源地址、图片已下线或源站返回非图片。** | Seerfar 官方示例使用同类 `ir.ozone.ru/s3/...` 地址。当前候选地址全部通过项目 allowlist。代理可用时样本和另一主机样本都返回可解码 WebP。 | 通过可用代理逐个直接请求候选 URL。若某个 URL 返回 HTTP 404/403 或非图片 MIME，则只说明该商品 URL 失效或被源站拒绝。若大量不同商品都能通过代理返回 200，则它不是持续破图的主因。 |
| 6 | **浏览器缓存了修复前的直接 Ozon URL或旧 404。** | 当前生成 HTML 已明确写入 `/api/selection-image?url=...`，且 `retry` 会改变查询字符串。HTTP 缓存标准允许缓存存储负响应，包括 404，但当前后端 `_send()` 没有主动设置缓存头。[RFC 9111](https://www.rfc-editor.org/rfc/rfc9111.html#section-2) | 强制刷新后查看实际请求 URL。若 URL 仍是 `ir.ozone.ru` 而不是 `/api/selection-image`，就是旧 HTML、旧前端进程或缓存页面。若 URL 是代理 URL但带旧端口，问题是旧服务实例。若 URL、端口和响应均正确，缓存假设下降。 |
| 7 | **TLS 证书或代理 TLS 模式问题。** | 无代理时甚至未到 TLS，先报 DNS。代理 HTTP CONNECT 后 HTTPS 请求成功并且 curl `tls_verify=0`，临时 Handler 也成功解码。 | 固定代理后运行 `curl`，若出现 curl 35 或 Python `URLError` 的 SSL 错误而没有 HTTP 响应，才支持 TLS 假设。当前样本结果不支持它是主因。 |

## 结论

### 应用代码结论

- Seerfar 到 `candidates.json` 的 `imageUrl` 数据链是通的。已验证四个本地 run 的图片地址均为预期 Ozon `ir*.ozone.ru/s3/...` 形式，当前候选 API 返回的图片 URL 与磁盘一致。
- 前端已使用同源代理 URL。`<img>` 请求并非跨域直接请求 Ozon，浏览器同源限制不是当前主要失败点。
- `/api/selection-image` 路由和 allowlist 逻辑存在于当前源码。当前后端对上游 `OSError`、HTTP 错误、非图片响应和地址校验失败均返回同一个裸 404，造成诊断信息丢失。
- 8091 旧进程与当前源码不一致，足以独立造成“已经改成代理仍然 404”。

### 环境网络结论

- 本机直连 `ir.ozone.ru` 和 `ir-20.ozone.ru` 的解析路径失败，错误发生在 DNS 阶段，尚未收到 Ozon HTTP 响应。
- 公共 DNS 查询能找到这两个域名的 A 记录，说明“域名不存在”不是结论。更精确的描述是“当前进程使用的直连解析路径失败”。
- 本机 mihomo 的 7897 混合端口可以完成 HTTPS HTTP CONNECT 并下载图片。没有证据表明当前后端进程自动继承了它，因为 `urllib.request.getproxies()` 看到的环境为空、macOS 系统代理也关闭。

### 最可能的完整解释

若浏览器当前访问动态 Python 后端端口，破图的主因是后端进程没有使用可用出站代理，直连 DNS 失败，而后端把 `URLError(gaierror)` 映射成 404。若浏览器当前访问 8091，则旧进程的路由缺失是先发生的故障，网络代理问题可能还未被该进程暴露。若浏览器当前访问 1420，则请求可能落到 Vite 而不是 Python 后端。

本次最终验证用 `HTTP_PROXY=http://127.0.0.1:7897`、`HTTPS_PROXY=http://127.0.0.1:7897` 和 `NO_PROXY=127.0.0.1,localhost` 重启桌面开发服务。桌面后端代理接口返回 HTTP 200、`image/webp`、21700 字节。浏览器访问同一桌面后端时，20/20 张图片最终加载成功，0 张破图，代理请求全部返回 HTTP 200。

因此，单看“图片 URL 返回 404”不能判定 Ozon 图片不存在，也不能判定 `/api/selection-image` 路由不存在。必须同时记录请求端口、响应正文是否为后端固定的 `404`、后端上游异常类型，以及 `urllib.request.getproxies()` 的脱敏映射。

## 修复建议

### 立即修复运行环境

1. 只保留一个当前版本的 Python 后端实例，关闭或重启 8091 旧进程。桌面入口应使用它返回的动态 `127.0.0.1:<port>` 地址，不能把固定旧端口当作服务地址。
2. 在启动 Python 后端的同一进程环境中显式提供代理，例如 `https_proxy=http://127.0.0.1:7897`。本次验证已证明该配置恢复图片请求。不要只在浏览器或 Clash UI 中开启系统代理后假定 Python 会自动继承。启动后用只输出 scheme 和 `host:port` 的检查确认，例如：

   ```bash
   env | awk -F= 'tolower($1) ~ /^(http|https|all|no)_proxy$/ {print tolower($1) "=<REDACTED>"}'
   python3 - <<'PY'
   import urllib.request
   print({k: '<REDACTED>' for k in urllib.request.getproxies()})
   PY
   ```

3. 确认代理端口协议匹配。7897 是当前可工作的 HTTP mixed 端口。不要把未监听的 7890/7898 或 `https://` 代理 URL 当成已验证配置。若环境改为 SOCKS5，标准库 `urllib` 本身没有内置 SOCKS5 handler，不能只把 `https_proxy` 字符串改成 `socks5h://...` 就假设可用。
4. 从浏览器 DevTools 记录实际页面 URL、图片请求 URL、请求端口、状态码、响应 `Content-Type` 和响应正文长度。确认它确实请求 `http://127.0.0.1:<当前后端端口>/api/selection-image?...`。

### 最小代码级修复方向

- 保留同源代理设计，避免浏览器直接依赖 Ozon CDN 的跨源可达性。
- 将上游失败日志记录为脱敏的异常类别、目标主机、目标路径、代理是否启用和耗时，并向浏览器返回结构化错误或至少区分“地址拒绝”和“上游不可达”。不得记录完整 URL 查询中的凭证，也不得记录任何 Authorization 值。
- 为成功图片响应设置合适的缓存策略，为失败响应设置 `Cache-Control: no-store` 或使用明确的错误查询标识，避免开发期间把暂时性网络失败固化为缓存 404。HTTP 缓存规范明确允许缓存负响应，因此这项控制能减少旧失败被重复使用。[RFC 9111](https://www.rfc-editor.org/rfc/rfc9111.html#section-2)
- 在启动健康检查中分别探测后端候选 API 和一个已脱敏的图片代理请求。健康检查要报告 `urllib.request.getproxies()` 是否有 `https` 映射，不输出代理凭证。

## 剩余不确定性

1. 当前桌面开发服务已用本机代理环境重启并验证 20/20 张图片加载成功。仍有一个 8091 旧进程存在，若用户窗口指向该端口，仍会看到路由级 404。
2. 本次未捕获用户浏览器 HAR、控制台错误或服务日志。无法据本地命令判断用户机器上是否还存在另一个代理、VPN、DNS 过滤器、TLS 检查器或网络出口策略。
3. Ozon 官方文档站点在本次无浏览器命令抓取中返回 307/反爬页面，未能直接取得完整 Seller API 页面正文。已引用 Ozon 官方文档入口与项目既有一手研究链接，Ozon 图片 CDN URL 的字段语义则由 Seerfar 官方接口定义和实际响应样本支持。没有把搜索摘要当作 Ozon 规则证据，也没有据未抓到页面推断“官方没有某项规则”。
4. 本次代理成功响应的 `Content-Type` 是 `image/webp`，尽管源 URL 的路径后缀为 `.jpg`。项目按响应 MIME 判断并接受 WebP，这条路径已成功验证。若未来某个 CDN 节点返回 `image/avif` 或其他 MIME，当前 allowlist 会将其映射为 404，需通过真实响应确认后再决定是否扩大 MIME 集合。
5. 研究阶段未进一步修改业务代码、数据库或运行数据，也未提交。之前的同源图片代理代码仍是当前验证路径的一部分。凭证、Authorization、`.env` 内容和代理认证信息均未输出或写入报告。

## 验证命令输出摘要

| 检查 | 结果 |
|---|---|
| 四个 run 的候选 `imageUrl` 主机与 allowlist | 66/66 通过当前地址校验 |
| 候选 API 与磁盘 `imageUrl` | HTTP 200，20 条序列一致 |
| 无代理直接 curl | `curl 6 Could not resolve host`，HTTP 000 |
| 无代理 urllib | `URLError(gaierror, 8)` |
| HTTP 7897 代理直接 curl | CONNECT 200，HTTP 200，`image/webp`，21700 字节 |
| 当前 Handler 无代理 | HTTP 404，正文 3 字节 `404`，上游 `gaierror` |
| 当前 Handler 使用 `https_proxy=http://127.0.0.1:7897` | HTTP 200，`image/webp`，21700 字节，WebP 225×300 可解码 |
| 8091 旧实例 | 新页面、候选 API、图片 API 均为裸 404 |
| 55704 旧实例（无代理，进程退出前） | 候选 API 和榜单页面 200，图片代理因上游 DNS 失败为裸 404 |
| 51379 带代理桌面实例（当前验证） | 图片代理 HTTP 200，`image/webp`，21700 字节；浏览器 20/20 加载成功 |
| 1420 Vite 实例 | 路径返回 Vite HTML，未返回图片或 Python API |
| 代理环境脱敏检查 | 无代理 shell 中 `urllib.request.getproxies()` 为空，macOS 系统 HTTP/HTTPS/SOCKS 代理开关为 0；带代理桌面实例由启动环境显式注入 7897 |
