#!/usr/bin/env python3
"""Ozon 运营助手：本地 Web（stdlib http.server，零依赖），pipeline.db 唯一事实源。

页面:
    /select       默认中文选品表单；POST /api/selection-runs 启动，GET 查询进度
    /review       图审工作台：对照生成图填写上架资料，保存或加入本地上架队列
    /product/<id> 单品 trace（events 时间线 + reviews 历史）
    POST /edit    保存上架编辑；intent=approve 时校验后进入 approved
    /products     商品查询、批量选择与明确确认后的串行上架队列
    POST /action  打回或毙品（须填写原因）
    /media/<f>    data/gen 下的生成图（防目录穿越）

布局参考 ui-sketch.html「审核台 v1 线框」：顶栏指标、主导航、
左待审队列 + 右详情（8-slot 网格 / 决策 kv / 三动作 + 死因弹层）。

用法: python3 review_server.py [port=8080]，浏览器开 http://127.0.0.1:8080
"""
import base64
import binascii
import html
import io
import ipaddress
import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
import urllib.parse
import urllib.request
import uuid
import webbrowser
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image, ImageOps

sys.path.insert(0, str(Path(__file__).parent))
import config
import pipeline as P
import content_agent as CA
import desktop_1688_auth as AUTH1688
import image_worker as IW
import imaging_queue as IQ
import listing_edit as LE
import listing_form as LF
import listing_view as LV
import listing_worker as LW
import offer_detail
import ozon_client as OC
import rich_content as RC
import pricing
import product_links as PL
import run_view as RV
import selection_input as SI
import selection_runner as SR
import source_research as SEARCH
import source_selection as SS
import selection_view as SV
import setup_flow as SETUP
import setup_view as SETUP_VIEW

from shared_offer_client import OfferGatewayError
from runtime import ROOT, module_command

DESKTOP = os.environ.get("OZON_DESKTOP") == "1"
DESKTOP_CONNECTED = threading.Event()
DESKTOP_CONNECT_LOCK = threading.Lock()
CONNECTIONS_PATH = "/api/setup/connections"
SHOP_RECORDS_PATH = "/api/shop-offer-records"


def desktop_connections() -> dict:
    fields = SETUP.configured_fields()
    integrations = SETUP.integration_status(fields)
    if not integrations["ali1688"]:
        integrations["ali1688"] = AUTH1688.legacy_ak_configured()
    fields.discard("ALI_1688_AK")
    ready = all(integrations[key] for key in ("bailian", "seerfar", "oss", "ali1688"))
    return {"integrations": integrations, "ready": ready,
            "fields": sorted(fields), "auth": AUTH1688.status()}

GEN = ROOT / "data/gen"
ESC = html.escape
SELECTION_IMAGE_MAX_BYTES = 5 * 1024 * 1024


def fetch_selection_image(source: str) -> tuple[bytes, str]:
    parsed = urllib.parse.urlparse(source)
    if (parsed.scheme != "https" or parsed.hostname not in SV.SELECTION_IMAGE_HOSTS
            or not parsed.path.startswith("/s3/") or parsed.username or parsed.password):
        raise ValueError("图片地址不受支持")
    request = urllib.request.Request(source, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=15) as response:
        content_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if content_type not in {"image/jpeg", "image/png", "image/webp"}:
            raise ValueError("图片响应类型不受支持")
        data = response.read(SELECTION_IMAGE_MAX_BYTES + 1)
    if len(data) > SELECTION_IMAGE_MAX_BYTES:
        raise ValueError("图片过大")
    return data, content_type

CSS = """
:root{--bg:#0f1115;--card:#1a1d24;--card2:#22262f;--border:#2e3440;--text:#e6e8ec;
--dim:#9aa3b2;--accent:#4f8cff;--green:#34c759;--yellow:#ffb340;--red:#ff5f57;--purple:#b48cff}
*{margin:0;padding:0;box-sizing:border-box}
:root{color-scheme:dark}
body{background:var(--bg);color:var(--text);font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;line-height:1.6;padding:20px;-webkit-font-smoothing:antialiased}
::selection{background:rgba(79,140,255,.32);color:var(--text)}
a{color:var(--accent);text-decoration:none;text-underline-offset:3px}
a:hover{text-decoration:underline}
:focus-visible{outline:2px solid #86b0ff;outline-offset:3px}
input{caret-color:var(--accent)}
input[type=number]{font-variant-numeric:tabular-nums}
.wrap{max-width:1280px;margin:0 auto}
.dim{color:var(--dim);font-size:12.5px}
.tag{display:inline-block;padding:1px 8px;border-radius:4px;font-size:12px;font-weight:600;margin-right:6px}
.t-ok{background:rgba(52,199,89,.15);color:var(--green)}
.t-warn{background:rgba(255,179,64,.15);color:var(--yellow)}
.t-bad{background:rgba(255,95,87,.15);color:var(--red)}
.t-info{background:rgba(79,140,255,.15);color:var(--accent)}
.t-manual{background:rgba(180,140,255,.15);color:var(--purple)}
code{background:var(--card2);padding:1px 6px;border-radius:4px;font-size:12px;color:#7ecfff}

/* ---- app 框架（顶栏 + tab） ---- */
.app{border:1px solid var(--border);border-radius:14px;overflow:hidden;background:#14161c}
.topbar{display:flex;align-items:center;gap:6px;flex-wrap:wrap;padding:13px 18px;background:var(--card2);border-bottom:1px solid var(--border);font-size:12.5px}
.topbar .logo{font-size:15px;font-weight:700;letter-spacing:-.01em;margin-right:auto;color:var(--text)}
.metric{background:transparent;border-left:1px solid var(--border);padding:1px 12px;color:var(--dim);white-space:nowrap}
.metric b{color:var(--text);font-weight:600}
.tabs{display:flex;gap:4px;padding:9px 16px 0;border-bottom:1px solid var(--border);font-size:13.5px;overflow-x:auto;scrollbar-width:none}
.tabs::-webkit-scrollbar{display:none}
.tabs a{padding:8px 14px;border-radius:8px 8px 0 0;color:var(--dim);border:1px solid transparent;border-bottom:none;white-space:nowrap;min-height:40px}
.tabs a:hover{color:var(--text);text-decoration:none;background:rgba(255,255,255,.03)}
.tabs a.on{background:var(--card);border-color:var(--border);color:var(--text);font-weight:600}
.tabs .n{background:var(--red);color:var(--bg);border-radius:999px;font-size:12px;padding:0 6px;margin-left:4px}
.tabs .n.p{background:var(--purple)}
.app-body{padding:0}

/* ---- 图审：左队列 + 右详情 ---- */
.rl{display:grid;grid-template-columns:192px minmax(0,1fr);min-height:480px}
.queue{border-right:1px solid var(--border);padding:10px;font-size:12.5px}
.rl .queue h2{font-size:13px;color:var(--dim);font-weight:600;margin:4px 4px 8px}
.qitem{border:1px solid var(--border);border-radius:8px;padding:8px 10px;margin-bottom:8px;background:var(--card);display:block;color:var(--text)}
.qitem.on{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent)}
.qitem .t{font-weight:600;font-size:12.5px}
.qitem .m{color:var(--dim);font-size:12px;margin-top:2px}
.qitem .m .warn{color:var(--yellow)}
.detail{padding:16px}
.detail-head{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin-bottom:12px}
.detail-head .title{font-size:17px;font-weight:700}
.detail-grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:24px;align-items:start}
.slots{display:grid;grid-template-columns:repeat(4,1fr);gap:8px}
.slots.nine{grid-template-columns:repeat(3,1fr)}
.slot{aspect-ratio:3/4;border:1px dashed var(--border);border-radius:8px;display:flex;flex-direction:column;
align-items:center;justify-content:center;color:var(--dim);font-size:11px;background:var(--card);
overflow:hidden;position:relative;text-align:center;padding:4px;cursor:pointer}
.slot img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
.slot .lb{position:relative;z-index:1;background:rgba(0,0,0,.55);border-radius:4px;padding:1px 6px}
.slot.has{border-style:solid}
.slot .badge{position:absolute;top:4px;left:4px;z-index:2;background:var(--accent);color:#fff;font-size:10px;border-radius:4px;padding:0 5px;font-weight:700}
.kv{font-size:12.5px}
.kv .row{display:flex;justify-content:space-between;gap:10px;padding:5px 0;border-bottom:1px dashed var(--border)}
.kv .row span:first-child{color:var(--dim);white-space:nowrap}
.kv .row span:last-child{text-align:right}
.kv .pos{color:var(--green);font-weight:600}
.kv .neg{color:var(--red);font-weight:600}
.actions{display:flex;gap:10px;margin-top:16px}
.actions button{flex:1;border:none;border-radius:10px;padding:13px 10px;font-size:14.5px;font-weight:700;cursor:pointer;text-align:center}
.actions button small{display:block;font-size:11px;font-weight:400;opacity:.85;margin-top:2px}
button.ok{background:var(--green);color:#06210f}
button.re{background:var(--yellow);color:#2a1c00}
button.kill{background:var(--red);color:#2b0705}
.reason{margin-top:10px;border:1px dashed var(--border);border-radius:8px;padding:8px 12px;color:var(--dim);font-size:12px}
.reason.open{color:var(--text);border-color:var(--yellow)}
.reason select,.reason input[type=text]{background:var(--card2);color:var(--text);border:1px solid var(--border);border-radius:6px;padding:6px 8px;font-size:12.5px;margin:6px 6px 0 0}
.reason .confirm{background:var(--accent);color:#fff;border:none;border-radius:6px;padding:6px 14px;font-size:12.5px;font-weight:700;cursor:pointer;margin-top:6px}
.reason .cancel{background:none;color:var(--dim);border:1px solid var(--border);border-radius:6px;padding:6px 12px;font-size:12.5px;cursor:pointer;margin-top:6px;margin-left:6px}
.desc{background:var(--card2);border-radius:8px;padding:10px 14px;font-size:12.5px;white-space:pre-wrap;margin:8px 0;max-height:140px;overflow:auto}
.warnbox{background:rgba(255,179,64,.08);border:1px solid rgba(255,179,64,.3);border-radius:8px;padding:10px 14px;margin:10px 0;font-size:13px}
.warnbox ul{max-height:110px;overflow:auto}
.okbox{background:rgba(52,199,89,.08);border:1px solid rgba(52,199,89,.3);
border-radius:8px;padding:10px 14px;margin:10px 0;font-size:13px}

/* ---- slot7 人工尺寸输入（模态框，与 zoom 同遮罩语言） ---- */
.slot .cta{color:var(--accent);font-weight:600;font-size:11.5px;margin-top:6px;
border:1px solid var(--accent);border-radius:6px;padding:3px 10px;position:relative;z-index:1}
.modal{position:fixed;inset:0;background:rgba(0,0,0,.7);display:none;align-items:center;justify-content:center;z-index:100}
.modal.on{display:flex}
.modal .box{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:20px 22px;width:min(360px,94vw)}
.modal h2{font-size:16px;margin-bottom:6px}
.modal .hint{color:var(--dim);font-size:13px;margin-bottom:12px;line-height:1.5}
.modal .dims{display:flex;gap:8px;margin-bottom:10px}
.modal .dims>div{flex:1}
.modal label{display:block;font-size:12px;color:var(--dim);margin-bottom:3px}
.modal :is(input,textarea){width:100%;background:var(--card2);color:var(--text);border:1px solid var(--border);border-radius:6px;padding:7px 9px;font:inherit;color-scheme:dark}
.modal .go{background:var(--accent);color:var(--bg);border:none;border-radius:8px;padding:9px 14px;font-size:14px;font-weight:700;cursor:pointer;width:100%;margin:10px 0 6px}
.modal .go:disabled{opacity:.5;cursor:wait}
.modal .err{color:var(--red);font-size:12px;margin-top:8px;display:none}
.app-confirm{padding:0;margin:auto;border:1px solid var(--border);border-radius:12px;background:var(--card);color:var(--text);width:min(420px,calc(100vw - 32px))}
.app-confirm::backdrop{background:rgba(0,0,0,.7)}
.app-confirm form{padding:22px}
.app-confirm p{margin:0 0 20px;white-space:pre-line;line-height:1.65}
.app-confirm .confirm-actions{display:flex;justify-content:flex-end;gap:10px}

/* ---- 统一按钮（两档） ---- */
.btn{min-height:40px;padding:8px 18px;border:0;border-radius:8px;background:var(--accent);
color:#fff;font:inherit;font-size:14px;font-weight:600;cursor:pointer}
.btn:hover{filter:brightness(1.08)}.btn:disabled{cursor:wait;opacity:.65}
.btn-ghost{background:var(--card2);color:var(--text);border:1px solid var(--border)}
.btn-ghost:hover{border-color:var(--accent);color:var(--accent);filter:none}
.btn:focus-visible,.btn-ghost:focus-visible{outline:3px solid rgba(79,140,255,.35);outline-offset:2px}
/* ---- 图片放大（唯一实现，含切换/Esc/aria） ---- */
.lightbox{position:fixed;inset:0;background:rgba(0,0,0,.85);display:flex;align-items:center;
justify-content:center;z-index:99;cursor:zoom-out}
.lightbox img{max-width:92vw;max-height:92vh;border-radius:8px}
.lightbox .lb-nav{position:absolute;top:50%;transform:translateY(-50%);font-size:30px;color:#fff;
background:rgba(255,255,255,.12);border:0;border-radius:8px;padding:6px 14px;cursor:pointer}
.lightbox .lb-prev{left:14px}.lightbox .lb-next{right:14px}
.lightbox .lb-count{position:absolute;bottom:14px;color:var(--dim);font-size:13px}
/* ---- 统一表格 ---- */
.run-table,.hot-table{width:100%;border-collapse:collapse;font-size:13px}
.run-table th,.run-table td,.hot-table th,.hot-table td{padding:6px 8px;border-bottom:1px solid var(--border);text-align:left;vertical-align:middle}
.run-table th,.hot-table th{font-size:12px;color:var(--dim);font-weight:500;white-space:nowrap}
.run-table td:last-child{text-align:right;word-break:break-word}

/* ---- trace ---- */
.card{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:16px 20px;margin:14px}
.trace{margin:10px 0 0 8px;padding-left:20px;border-left:2px solid var(--border);font-size:13px}
.ev{position:relative;margin-bottom:12px}
.ev::before{content:"";position:absolute;left:-26px;top:5px;width:10px;height:10px;border-radius:50%;background:var(--accent)}
.ev.human::before{background:var(--purple)}
.ev.dead::before{background:var(--red)}
h3{font-size:15px;margin:16px 0 8px}

/* ---- 图审工作台 ---- */
.detail,.detail-grid>*{min-width:0}
.rl h2{font-size:17px;font-weight:650;margin:0 0 4px}
.rl .group-head,.review-meta,.submit-listing>div,.image-decisions{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.rl .group-head{justify-content:space-between;margin-bottom:10px}.rl .group-head h2{margin:0}
.app:has(.rl){overflow:clip}
.rl .detail-head{align-items:center;justify-content:space-between;border-bottom:1px solid var(--border);padding:0 0 14px;margin-bottom:18px}
.rl .detail-head h1{font-size:21px;line-height:1.3;margin:0;overflow-wrap:anywhere}
.rl .qitem .t{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;overflow-wrap:anywhere}
.rl .qitem.on{background:#202a3a;box-shadow:none}.rl .queue a:hover{border-color:var(--accent)}
.rl .review-meta{margin-top:4px;font-size:12px;color:var(--dim)}
.rl details>summary{cursor:pointer;color:var(--text);font-size:13px;padding:8px 0;font-weight:600}
.rl details>summary:hover,.text-btn:hover{text-decoration:underline;text-underline-offset:3px}
.rl .warnbox{color:#ffd28c;font-size:13px;margin:12px 0}.rl .warnbox summary{color:inherit;padding:0}
.rl .warnbox ul{padding-left:18px;margin-top:6px}.image-decisions{margin:12px 0}
.rl .slot.has{padding:0;border:1px solid var(--border);display:block;cursor:default}
.slot.has .preview{display:block;width:100%;height:100%;border:0;background:var(--card);cursor:zoom-in}
.slot.has .lb{position:absolute;bottom:0;left:0;right:0;text-align:left;padding:4px 6px;background:#10141deb;color:var(--text);border-radius:0;font-size:12px;line-height:1.3;overflow-wrap:anywhere;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.slot .cta{background:var(--card);color:var(--text);font:inherit;cursor:pointer;border:1px solid var(--border);margin:3px 0;padding:3px 7px}
.slot.has .cta{position:absolute;right:4px;top:3px;margin:0;background:#10141deb;color:#edf2ff}
.slot .cta:hover{border-color:var(--accent)}.rl .slot .badge{background:#10141deb;color:var(--text);pointer-events:none}
.slot-check{display:flex;align-items:flex-start;gap:6px;padding:6px 0;font-size:12px}
.image-decisions .btn{font-size:13px;min-height:34px;padding:5px 11px}
.rl .reason:not(.open){display:none}.rl .reason{margin-bottom:12px}
.editbox{min-width:0;padding-left:20px;border-left:1px solid var(--border);font-size:14px}
.editbox :is(input,textarea,select){width:100%;min-width:0;background:var(--card2);color:var(--text);border:1px solid #48505e;border-radius:6px;padding:8px 9px;font:inherit;line-height:1.4;color-scheme:dark}
.editbox input::placeholder{color:#a6afbc}.editbox input[type=number]{font-variant-numeric:tabular-nums}
.editbox textarea{resize:vertical;display:block}.rl :focus-visible{outline:2px solid #86b0ff;outline-offset:2px}
.editbox label{display:grid;gap:4px;font-size:13px;margin:0 0 8px}
.editbox .sec{border:0;border-top:1px solid var(--border);margin:14px 0 0;padding:10px 0 0;min-width:0}
.editbox legend{font-size:14px;font-weight:650;padding-right:8px}.editbox .grid2,.editbox .grid4{display:grid;gap:8px;grid-template-columns:repeat(2,minmax(0,1fr))}
.editbox .grid4{grid-template-columns:repeat(4,minmax(0,1fr))}.editbox .attr{margin-top:8px}
.editbox .attr-notice{font-size:12.5px;color:var(--dim);margin-top:4px}.text-btn{border:0;color:var(--accent);background:none;cursor:pointer}
.editbox .copy-tools{margin:2px 0 8px}.copy-tools [data-generate],.copy-tools [data-dismiss]{font:inherit;min-height:32px;padding:4px 0}.copy-tools [data-generate]:disabled{color:var(--dim);cursor:default}
.copy-tools [role=status]:not(:empty){display:block}.copy-suggestion{padding:8px 12px;border:1px solid var(--border);border-radius:6px;margin:6px 0}.copy-suggestion [data-preview]{white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.5;margin:0 0 6px}.copy-suggestion .btn{margin:0 8px 0 0}.editbox #tag-field,.editbox #rich-field{margin-top:12px}
.rich-preview{overflow-wrap:anywhere;line-height:1.6}.rich-preview img{display:block;width:100%;height:auto;margin:8px 0}.rich-preview h4{font-size:15px;margin:14px 0 6px}.rich-preview p{margin:0 0 8px}.editbox #rich-current{margin:8px 0}.rich-preview small{display:block;color:var(--dim)}
.catalog{padding:20px;min-width:0}.catalog h1{font-size:22px;line-height:1.4;overflow-wrap:anywhere}.catalog h2{font-size:17px;margin:24px 0 8px}.catalog header{margin:14px 0}.catalog p{max-width:75ch;overflow-wrap:anywhere}.catalog .status-note{margin:12px 0;color:var(--text)}.catalog nav{font-size:13px;display:flex;flex-wrap:wrap;gap:6px}.catalog :focus-visible{outline:2px solid var(--accent);outline-offset:3px}
.product-search{display:flex;align-items:end;gap:12px;flex-wrap:wrap;margin:20px 0}.product-search label{display:grid;gap:5px;font-size:13px;flex:1 1 240px}.product-search label:nth-child(2){flex:0 1 210px}.product-search input,.product-search select{width:100%;min-width:0;color-scheme:dark;background:var(--card2);color:var(--text);border:1px solid var(--border);border-radius:6px;padding:9px;font:inherit}.product-search input::placeholder{color:var(--dim)}.product-search .btn{margin:0;min-height:38px}.product-search>a{align-self:center;font-size:13px}
.product-table-wrap{overflow-x:auto;max-width:100%;margin:12px 0}.product-table{border-collapse:collapse;width:100%;font-size:13px;table-layout:fixed}.product-table caption{text-align:left;margin-bottom:8px;color:var(--dim)}.product-table th,.product-table td{padding:12px 10px;text-align:left;vertical-align:top;border-bottom:1px solid var(--border);overflow-wrap:anywhere}.product-table th{font-weight:600}.product-table th:first-child{width:42%}.product-table th:last-child{width:19%}.product-table td p{margin-top:5px}.product-table time{font-variant-numeric:tabular-nums}.saved-values{margin:12px 0}.saved-values>div{display:grid;grid-template-columns:minmax(130px,1fr) minmax(0,3fr);gap:16px;padding:10px 0;border-bottom:1px solid var(--border)}.saved-values dt{color:var(--dim)}.saved-values dd{white-space:pre-wrap;overflow-wrap:anywhere}.saved-text,.catalog pre{white-space:pre-wrap;overflow-wrap:anywhere}.saved-attributes th:first-child{width:32%}.saved-attributes small{color:var(--dim)}.catalog summary{cursor:pointer;padding:10px 0;font-size:13px}.saved-images{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px}.saved-images img{width:100%;height:auto;display:block}.product-state{margin-top:12px}
@media(max-width:660px){body{padding:8px}.topbar{padding:12px}.topbar .logo{flex-basis:100%;margin-bottom:4px}.metric{padding:1px 8px}.metric:nth-child(2){border-left:0;padding-left:0}.app .tabs{flex-wrap:nowrap;padding:6px}.app .tabs a{padding:6px 10px}.catalog{padding:14px}.catalog h1{font-size:20px}.product-search label,.product-search label:nth-child(2){flex:1 1 100%}.product-table{min-width:560px}.saved-attributes{min-width:0}.saved-values>div{grid-template-columns:1fr;gap:4px}}
@media(max-width:660px){.product-table:not(.saved-attributes){min-width:0}.product-table:not(.saved-attributes) thead{display:none}.product-table:not(.saved-attributes) tbody,.product-table:not(.saved-attributes) tr,.product-table:not(.saved-attributes) td{display:block;width:100%}.product-table:not(.saved-attributes) tr{padding:12px 0;border-bottom:1px solid var(--border)}.product-table:not(.saved-attributes) td{border:0;padding:4px 0}.product-table:not(.saved-attributes) td:last-child{font-size:12px;color:var(--dim)}.product-table:not(.saved-attributes) td:last-child:before{content:'最后更新：'}}
.listing-actions{margin:20px 0;padding:12px 0;border-top:1px solid var(--border);border-bottom:1px solid var(--border)}.listing-actions h2{margin:0 0 8px}.publish-consent{display:flex;align-items:flex-start;gap:9px;margin:14px 0;font-size:14px;max-width:75ch}.publish-consent input{margin-top:5px;accent-color:var(--accent)}.publish-consent[hidden]{display:none}.publish-buttons{display:flex;gap:10px;flex-wrap:wrap}.publish-buttons button[hidden]{display:none}.publish-buttons .btn:disabled{cursor:not-allowed;opacity:.6}.listing-actions [role=status]{margin-top:10px;font-size:13px;overflow-wrap:anywhere}
@media(min-width:851px) and (min-height:720px){.detail-grid>section{position:sticky;top:12px}}
.editbox .submit-listing{margin-top:16px;padding:12px 0 2px;border-top:1px solid var(--border)}
.submit-listing>div{margin-top:8px}.submit-listing .btn:last-child{background:#79a5ff;color:#101728}.submit-listing .btn:disabled{cursor:not-allowed;opacity:.6}
.editbox .form-error{color:#ffb0a9}.rl .okbox{margin:0 0 12px}
@media(max-width:1060px){.rl{grid-template-columns:155px minmax(0,1fr)}.detail-grid{gap:14px}.editbox{padding-left:14px}.editbox .grid4{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:850px){.rl{display:block}.rl .queue{border-right:0;border-bottom:1px solid var(--border)}.queue-links{display:flex;gap:8px;overflow-x:auto}.queue-links .qitem{flex:0 0 165px;margin:0}.rl .queue h2{margin:0 0 4px}}
@media(max-width:660px){body:has(.rl){padding:6px}.app:has(.rl) .tabs{overflow-x:auto;padding:5px 6px 0}.app:has(.rl) .tabs a{padding:6px 9px;white-space:nowrap}.rl .detail{padding:12px}.detail-grid{display:block}.editbox{border:0;padding:14px 0 0;margin-top:14px;border-top:1px solid var(--border)}.rl .slots{grid-template-columns:repeat(3,minmax(0,1fr))}.rl .image-decisions{gap:6px}.rl .topbar{padding:8px}.rl .reason input{max-width:100%}}
"""
CSS += LV.CATALOG_CSS


DECISION_CN = {"approve": "✅ 通过", "regenerate": "🔁 打回重生", "kill": "❌ 毙品"}
SLOT_NAMES = {1: "封面信息图", 2: "白底单品", 3: "核心卖点", 4: "使用演示",
              5: "场景延伸", 6: "细节材质", 7: "规格尺寸", 8: "适用场景条"}
CARD_NAMES = {1: "封面钩子图", 2: "使用场景", 3: "结构特写", 4: "规格表",
              5: "细节三联", 6: "双场景收束", 7: "多角度", 8: "配色并排",
              9: "套装组合"}
DAILY_LISTING_LIMIT = 100  # ROADMAP: listing_worker 日限 100 卡


_SLOT_COST = f"${IW.PRICE_PER_IMAGE:.2f}"  # 单张成本随 IMAGE_BACKEND 动态
_BATCH_LOCK = threading.Lock()
_BATCH: dict = {}  # run_id -> {pids, active, results, thread}；view 层队列编排，引擎不动


def _queued_for_imaging(pid: int) -> bool:
    return any(b['thread'].is_alive() and pid in b['pids'] and pid not in b['results']
               for b in _BATCH.values())


def _source_reference_jpeg(encoded: str) -> bytes:
    try:
        if len(encoded) > 8 * 1024 * 1024:
            raise ValueError('实物参考图不能超过 6 MB。')
        data = base64.b64decode(encoded, validate=True)
        with Image.open(io.BytesIO(data), formats=('JPEG', 'PNG', 'WEBP')) as photo:
            if photo.width * photo.height > 20_000_000:
                raise ValueError('实物参考图分辨率过大，请缩小后上传。')
            image = ImageOps.exif_transpose(photo)
            image.thumbnail((2048, 2048))
            rgba = image.convert('RGBA')
            rgb = Image.new('RGB', image.size, 'white')
            rgb.paste(rgba, mask=rgba.getchannel('A'))
            output = io.BytesIO()
            rgb.save(output, format='JPEG', quality=94)
            return output.getvalue()
    except (binascii.Error, OSError, Image.DecompressionBombError):
        raise ValueError('实物参考图无法读取，请上传 JPEG、PNG 或 WebP 图片。') from None


@config.operation()
def _run_batch(run_id: str, pids: list):
    """串行执行：qwen 并发闸极紧，单品失败隔离不阻断后续。"""
    for pid in pids:
        with _BATCH_LOCK:
            _BATCH[run_id]["active"] = pid
        try:
            err = IQ.imagine_product(pid).get("error")
        except Exception as exc:  # 外层异常（如损坏 metrics）不得杀队列致假 finished
            err = str(exc)[:200]
        with _BATCH_LOCK:
            _BATCH[run_id]["results"][pid] = err
            _BATCH[run_id]["active"] = None


def load(pid_row) -> dict:
    return json.loads(pid_row["metrics_json"] or "{}")


def topbar(c) -> str:
    """保险丝指标：能算的真实算，未接入的显示 —（不编造）"""
    listed = c.execute(
        "SELECT COUNT(*) n FROM events WHERE to_state='listed' AND created_at>=?",
        (date.today().isoformat(),)).fetchone()["n"]
    pend = c.execute(
        "SELECT COUNT(*) n FROM products WHERE state='review_pending'"
    ).fetchone()["n"]
    dec = c.execute("SELECT decision, COUNT(*) n FROM reviews"
                    " WHERE decision IS NOT NULL GROUP BY decision").fetchall()
    total = sum(r["n"] for r in dec)
    ok = next((r["n"] for r in dec if r["decision"] == "approve"), 0)
    rate = f"{round(100 * ok / total)}%" if total else "—"
    return f"""<div class="topbar">
  <span class="logo">Ozon 运营助手</span>
  <span class="metric">今日导入 <b>{listed} / {DAILY_LISTING_LIMIT}</b> 卡</span>
  <span class="metric">今日成本 <b>—</b> <span class="dim">未汇总</span></span>
  <span class="metric">过审率 <b>{rate}</b> <span class="dim">({total} 次审核)</span></span>
  <span class="metric">队列 <b>{pend}</b> 待审</span>
</div>"""


DESKTOP_PRODUCT_LINKS = """
async function openProductLink(event) {
  if (event.defaultPrevented || event.button !== (event.type === "click" ? 0 : 1)) return;
  const link = event.target.closest("a[data-product-link]");
  if (!link) return;
  event.preventDefault();
  try {
    const response = await fetch("/api/open-product-link", {
      method: "POST", headers: {"X-Review-Action": "open-product-link"},
      body: new URLSearchParams({url: link.href}),
    });
    if (response.ok) {
      if (link.nextElementSibling?.matches("[data-product-link-error]")) link.nextElementSibling.remove();
      return;
    }
  } catch { /* Show the same retry message for a disconnected local service. */ }
  let note = link.nextElementSibling;
  if (!note?.matches("[data-product-link-error]")) {
    note = document.createElement("span");
    note.setAttribute("data-product-link-error", "");
    note.setAttribute("role", "alert");
    link.after(note);
  }
  note.textContent = " 无法打开商品链接，请检查默认浏览器后重试。";
}
document.addEventListener("click", openProductLink);
document.addEventListener("auxclick", openProductLink);
"""


def page(title: str, tab: str, body: str, *, script: str = "") -> bytes:
    # user-decided 2026-11-17：单导航壳，全页同 topbar/tab；占位 tab 删除
    with P.conn() as c:
        bar = topbar(c)
        n_review = c.execute(
            "SELECT COUNT(*) n FROM products WHERE state='review_pending'"
        ).fetchone()["n"]
    tabs = [("/select", "选品", "select", ""),
            ("/runs", "选品记录", "runs", ""),
            ("/review", "图审", "review",
             f'<span class="n">{n_review}</span>' if n_review else ""),
            ("/products", "商品与上架", "products", "")]
    if DESKTOP:
        tabs.append(("/setup?edit=1", "连接配置", "connections", ""))
    aria_current = ' aria-current="page"'
    nav = "".join(
        f'<a href="{u}" class="{"on" if k == tab else ""}"'
        f'{aria_current if k == tab else ""}>{n}{badge}</a>'
        for u, n, k, badge in tabs)
    return f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{ESC(title)} · Ozon 运营助手</title><style>{CSS}</style></head><body><div class="wrap">
<div class="app">{bar}<nav class="tabs" aria-label="主导航">{nav}</nav>{body}</div>
</div>
<dialog class="app-confirm" id="app-confirm" aria-labelledby="app-confirm-message">
<form method="dialog"><p id="app-confirm-message"></p>
<div class="confirm-actions"><button class="btn" id="app-confirm-ok" value="ok">确定</button>
<button class="btn btn-ghost" value="cancel">取消</button></div></form>
</dialog>
<div class="modal" id="slot7modal" role="dialog" aria-labelledby="slot7-title" onclick="closeSlot7(event)"><div class="box">
<h2 id="slot7-title">规格尺寸图 · 人工输入</h2>
<div class="hint">填供应商详情页或用实物测量，单位为厘米。至少填一项，不确定的留空。</div>
<div class="dims">
<div><label for="s7l">长 (см)</label><input id="s7l" type="number" step="0.1" min="0"></div>
<div><label for="s7w">宽 (см)</label><input id="s7w" type="number" step="0.1" min="0"></div>
<div><label for="s7h">高 (см)</label><input id="s7h" type="number" step="0.1" min="0"></div>
</div>
<div id="s7other">
<label for="s7o">容量/其他（可选，如 300 мл；纯数字默认 мл）</label>
<input id="s7o" type="text" placeholder="如 300 мл">
</div>
<button class="go" id="s7go" onclick="genSlot7()">生成尺寸图（约 1 分钟 · {_SLOT_COST}）</button>
<button type="button" class="btn btn-ghost" onclick="this.closest('.modal').classList.remove('on')">取消</button>
<div class="err" id="s7err"></div>
</div></div>
<div class="modal" id="kitmodal" role="dialog" aria-labelledby="kit-title" onclick="closeKit(event)"><div class="box">
<h2 id="kit-title">套装组合卡 · 人工确认</h2>
<div class="hint">每行一件套装内<b>真实包含</b>的物品（俄语，≤4 词），必须与实物一致。
填入即视为人工确认套装内容，禁止新增配件。生成约 1–3 分钟 · {_SLOT_COST}。</div>
<textarea id="kit-items" rows="4" aria-label="套装内真实包含的物品" placeholder="如：Термометр&#10;Крепление на окно&#10;Батарейка AA"></textarea>
<button class="go" id="kit-go" onclick="genKit()">确认并生成套装卡</button>
<button type="button" class="btn btn-ghost" onclick="this.closest('.modal').classList.remove('on')">取消</button>
<div class="err" id="kit-err"></div>
</div></div>
<div class="modal" id="regenmodal" role="dialog" aria-labelledby="regen-title" onclick="closeRegen(event)"><div class="box">
<h2 id="regen-title">单图重生</h2>
<div class="hint">仅重生第 <b id="rg-slot"></b> 张图，其余不变。可追加提示词（可选，≤500 字），
附加到该图原始提示词之后并存入 spec，下次重生可复现。成本约 {_SLOT_COST}。</div>
<textarea id="rg-prompt" rows="3" maxlength="500" aria-label="附加提示词" placeholder="如：背景换成纯白工作室，产品居中"></textarea>
<button class="go" id="rg-go" onclick="genRegen()">重生此图（约 1–3 分钟 · {_SLOT_COST}）</button>
<button type="button" class="btn btn-ghost" onclick="this.closest('.modal').classList.remove('on')">取消</button>
<div class="err" id="rg-err"></div>
</div></div>
<script>
function openLightbox(srcs, idx){{
  idx = idx || 0;
  const box = document.createElement("div");
  box.className = "lightbox";
  box.setAttribute("role", "dialog");
  box.setAttribute("aria-label", "商品图片放大");
  function render(){{
    box.innerHTML = "<img src='" + srcs[idx].replace(/'/g, "%27") + "' alt='商品图片放大'>"
      + (srcs.length > 1 ? "<button class='lb-nav lb-prev' aria-label='上一张'>‹</button>"
        + "<button class='lb-nav lb-next' aria-label='下一张'>›</button>"
        + "<span class='lb-count'>" + (idx + 1) + " / " + srcs.length + "</span>" : "");
    const p = box.querySelector(".lb-prev"), n = box.querySelector(".lb-next");
    if (p) p.onclick = e => {{ e.stopPropagation(); idx = (idx - 1 + srcs.length) % srcs.length; render(); }};
    if (n) n.onclick = e => {{ e.stopPropagation(); idx = (idx + 1) % srcs.length; render(); }};
  }}
  render();
  function close(){{ box.remove(); document.removeEventListener("keydown", onKey); }}
  function onKey(e){{
    if (e.key === "Escape") close();
    if (e.key === "ArrowLeft" && srcs.length > 1) {{ idx = (idx - 1 + srcs.length) % srcs.length; render(); }}
    if (e.key === "ArrowRight" && srcs.length > 1) {{ idx = (idx + 1) % srcs.length; render(); }}
  }}
  box.addEventListener("click", close);
  document.addEventListener("keydown", onKey);
  document.body.appendChild(box);
}}
let s7pid=null;
let rgPid=null,rgSlot=null;
function openRegen(pid,slot){{rgPid=pid;rgSlot=slot;
document.getElementById('rg-slot').textContent=slot;
document.getElementById('rg-prompt').value='';
document.getElementById('rg-err').style.display='none';
document.getElementById('regenmodal').classList.add('on')}}
function closeRegen(e){{if(e.target.id==='regenmodal')e.target.classList.remove('on')}}
async function genRegen(){{
const go=document.getElementById('rg-go'),err=document.getElementById('rg-err');
err.style.display='none';go.disabled=true;go.textContent='重生中…约 1–3 分钟，请勿关闭';
try{{
const r=await fetch('/api/slot-regen',{{method:'POST',body:new URLSearchParams({{pid:rgPid,slot:rgSlot,extra_prompt:document.getElementById('rg-prompt').value}})}});
const j=await r.json();
if(!j.ok){{err.textContent=j.message||'重生失败';err.style.display='block';
go.disabled=false;go.textContent='重生此图（{_SLOT_COST}）';return;}}
await refreshGallery(rgPid,'regenmodal'); go.disabled=false;go.textContent='重生此图（{_SLOT_COST}）';
}}catch(e){{err.textContent='请求失败，请重试';err.style.display='block';
go.disabled=false;go.textContent='重生此图（{_SLOT_COST}）';}}
}}
function openSlot7(pid,dimensionsOnly=false){{
s7pid=pid;
document.getElementById('s7other').hidden=dimensionsOnly;
document.getElementById('s7err').style.display='none';
for(const id of ['s7l','s7w','s7h','s7o']) document.getElementById(id).value='';
document.getElementById('slot7modal').classList.add('on');
}}
function closeSlot7(e){{if(e.target.id==='slot7modal')e.target.classList.remove('on')}}
let kitPid=null;
function openKit(pid){{kitPid=pid;document.getElementById('kitmodal').classList.add('on')}}
function closeKit(e){{if(e.target.id==='kitmodal')e.target.classList.remove('on')}}
async function genKit(){{
const go=document.getElementById('kit-go'),err=document.getElementById('kit-err');
err.style.display='none';go.disabled=true;go.textContent='生成中…约 1 分钟，请勿关闭';
try{{
const r=await fetch('/kit9',{{method:'POST',body:new URLSearchParams({{pid:kitPid,kit:document.getElementById('kit-items').value}})}});
const j=await r.json();
if(j.ok){{await refreshGallery(kitPid,'kitmodal');go.disabled=false;go.textContent='确认并生成套装卡';return}}
err.textContent='⚠️ '+(j.error||'生成失败');err.style.display='block';
}}catch(e){{err.textContent='⚠️ 网络错误: '+e;err.style.display='block'}}
go.disabled=false;go.textContent='确认并生成套装卡';
}}
async function genSlot7(){{
const go=document.getElementById('s7go'),err=document.getElementById('s7err');
err.style.display='none';
const fd=new URLSearchParams({{pid:s7pid,ajax:'1',
len:document.getElementById('s7l').value,width:document.getElementById('s7w').value,
height:document.getElementById('s7h').value,other:document.getElementById('s7o').value}});
go.disabled=true;go.textContent='生成中…约 1 分钟，请勿关闭';
try{{
const r=await fetch('/slot7',{{method:'POST',body:fd}});
const j=await r.json();
if(j.ok){{await refreshGallery(s7pid,'slot7modal');go.disabled=false;go.textContent='生成尺寸图（{_SLOT_COST}）';return}}
err.textContent='⚠️ '+(j.error||'生成失败');err.style.display='block';
}}catch(e){{err.textContent='⚠️ 网络错误: '+e;err.style.display='block'}}
go.disabled=false;go.textContent='生成尺寸图（约 1 分钟 · {_SLOT_COST}）';
}}
function ozonConfirm(message){{
const dialog=document.getElementById('app-confirm');
document.getElementById('app-confirm-message').textContent=message;
dialog.returnValue='';
dialog.showModal();
document.getElementById('app-confirm-ok').focus();
return new Promise(resolve=>{{
dialog.addEventListener('close',()=>resolve(dialog.returnValue==='ok'),{{once:true}});
}});
}}
function askReason(decision){{
document.getElementById('decision').value=decision;
document.getElementById('reasonfor').textContent=decision==='regenerate'?'打回重生':'毙品';
document.getElementById('reason').classList.add('open');document.querySelector('#reason select').focus();}}
function cancelReason(){{document.getElementById('reason').classList.remove('open');
document.getElementById('decision').value='';}}
{DESKTOP_PRODUCT_LINKS if DESKTOP else ''}
{script}
</script>
</body></html>""".encode()


def _spec(pid_metrics) -> dict:
    sp = pid_metrics.get("spec_path")
    if not sp:
        return {}
    f = ROOT / sp
    if not f.is_file():
        return {}
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def _slots(m, pid: int | None = None) -> str:
    d = m.get("assets_dir")
    have = {p.name: LE.image_revision(p) for p in LE.slot_images(m)}
    spec = _spec(m)
    meta = spec.get("_meta") or {}
    pv = meta.get("prompt_version")
    photo_primary = meta.get("primary_from_photo") is True
    v9 = pv == "9card-v1"
    six = pv == IW.SIX_IMAGE_VERSION
    packy = pv == "packy-v1"
    entries = {s.get("slot"): s for s in spec.get("slots", [])}
    colors8 = next((s.get("colors") or [] for s in spec.get("slots", [])
                    if s.get("slot") == "slot8"), [])
    colors8_ok = len(colors8) >= 2 and all(c.get("image_url") for c in colors8)
    if six:
        names = {1: "实物主图" if photo_primary else "信息图主图", 2: "尺寸图",
                 **{i: entries.get(f"slot{i}", {}).get("direction_cn") or f"场景使用图 {i - 2}"
                    for i in range(3, IW.SET_IMAGE_COUNT + 1)}}
    elif packy:
        dirs = {k: s.get("direction_cn") for k, s in entries.items()}
        names = {1: "信息图主图",
                 **{i: dirs.get(f"slot{i}") or f"方向图 {i}" for i in range(2, 10)}}
    else:
        names = CARD_NAMES if v9 else SLOT_NAMES
    cells, revisions = [], []
    count = IW.SET_IMAGE_COUNT if six else (9 if v9 or packy else 8)
    for i in range(1, count + 1):
        name = names[i]
        fname = f"slot{i}.png"
        if d and fname in have:
            src = f"/media/{urllib.parse.quote(d)}/{fname}?v={have[fname]}"
            regen = (f'<button type="button" class="cta" aria-label="重生第 {i} 张图"'
                     f' onclick="openRegen({pid},{i})">重生</button>'
                     if pid and not (i == 1 and photo_primary) else "")
            cells.append(f'<div class="slot has" data-slot="{i}"><button type="button" class="preview"'
                         f' aria-label="放大第 {i} 张：{ESC(name)}" onclick="zoomSlot(this)">'
                         f'<span class="badge">{i}</span><img src="{ESC(src)}" alt="{ESC(name)}" loading="lazy">'
                         f'<span class="lb">{ESC(name)}</span></button>{regen}</div>')
            revisions.append((fname, have[fname]))
        elif six and i == 2 and pid and d and not entries.get("slot2", {}).get("dims_mm"):
            cells.append(
                f'<div class="slot"><span class="badge">2</span>尺寸图<br>待补录实测值<br>'
                f'<button type="button" class="cta" onclick="openSlot7({pid},true)">输入实测尺寸</button></div>')
        elif pid and d and not (six or packy) and ((i == 7 and not v9) or (i == 4 and v9)):
            # 人工输入真实尺寸/规格：拿不到真实数据时的兜底通道（最高信任级）
            label = "＋ 输入真实规格" if v9 else "＋ 输入真实尺寸"
            cells.append(
                f'<div class="slot"><span class="badge">{i}</span>{ESC(name)}<br>'
                f'<button type="button" class="cta" onclick="openSlot7({pid})">{label}</button></div>')
        elif v9 and i == 9 and pid and d:
            cells.append(
                f'<div class="slot"><span class="badge">9</span>{ESC(name)}<br>'
                f'<button type="button" class="cta" onclick="openKit({pid})">确认套装内容</button></div>')
        elif v9 and i == 8:
            cta = (f'<br><button type="button" class="cta" onclick="openRegen({pid},{i})">重生</button>'
                   if pid and colors8_ok else "")
            hint = "待生成" if colors8_ok else "待真实色号图"
            cells.append(f'<div class="slot"><span class="badge">8</span>'
                         f'{ESC(name)}<br>({hint}){cta}</div>')
        elif photo_primary and i == 1:
            cells.append('<div class="slot">缺实物主图<br>请打回并重新核验照片</div>')
        else:
            ok_cta = f"slot{i}" in entries or (not six and i == (7 if v9 else 2))
            cta = (f'<br><button type="button" class="cta" onclick="openRegen({pid},{i})">生成此图</button>'
                   if pid and ok_cta else "")
            cells.append(f'<div class="slot"><span class="badge">{i}</span>'
                         f'{ESC(name)}<br>(待生成){cta}</div>')
    version = (f'<input type="hidden" name="media_revision" form="listing-form"'
               f' value="{LE.image_set_revision(revisions)}">' if pid else '')
    return f'<div class="slots{" nine" if count != 8 else ""}">{"".join(cells)}</div>{version}'


def _compose_measurements(form: dict) -> str:
    """结构化字段 → 俄语尺寸串（规则由构造保证：标签固定俄语、单位 см/мл）。"""
    parts = []
    for k, ru in (("len", "Длина"), ("width", "Ширина"), ("height", "Высота")):
        v = form.get(k, [""])[0].strip()
        if v:
            parts.append(f"{ru} {v} см")
    other = form.get("other", [""])[0].strip()
    if other:
        # 纯数字按容量处理（输入框提示已注明），否则原文（需自带单位）
        parts.append(f"{other} мл" if re.fullmatch(r"[\d.,]+", other) else other)
    return " · ".join(parts)


def _overlay_text_problems(texts: list) -> str | None:
    """人工输入贴片文案闸（P1）：≤4 词 + 禁忌词，与 content_agent 机械闸同规则。
    人工确认豁免的是数字溯源（实物为源），不豁免 Ozon 过审规则。"""
    for t in texts:
        if len(t.split()) > 4:
            return f"贴片文案需≤4词: {t}"
        hit = CA.banned_in(t)
        if hit:
            return f"禁忌词 '{hit}': {t}"
    return None


def gen_slot7(pid: int, measurements: str) -> str | None:
    """人工输入尺寸 → 写 spec（source=manual 最高信任级）→ 重生 slot7（旧版）/
    slot4 规格表（9card-v1）→ 更新 DB。返回 None=成功，否则错误信息。"""
    if not re.search(r"\d", measurements):
        return "至少填写一项有效尺寸（数字必填）"
    with P.conn() as c:
        row = c.execute("SELECT state,metrics_json FROM products WHERE id=?",
                        (pid,)).fetchone()
    if not row:
        return "产品不存在"
    if row["state"] != "review_pending":
        return "单图生成仅在审图阶段可用"
    m = load(row)
    sp, assets = m.get("spec_path"), m.get("assets_dir")
    img = m.get("sourcing", {}).get("image_url")
    if not (sp and assets):
        return '缺 spec 或资产目录，无法生成'
    spec_file, assets_dir = (ROOT / sp).resolve(), (ROOT / assets).resolve()
    if not (spec_file.is_relative_to(ROOT.resolve())
            and assets_dir.is_relative_to(ROOT.resolve())):
        return "资产路径非法"
    spec = json.loads(spec_file.read_text(encoding="utf-8"))
    if (spec.get("_meta") or {}).get("prompt_version") == IW.SIX_IMAGE_VERSION:
        result = regen_slot(pid, 2, "", measurements=measurements)
        return None if result.get("ok") else result["message"]
    if not img:
        return '缺货源图，无法生成'
    if (spec.get("_meta") or {}).get("prompt_version") == "packy-v1":
        return "packy 轨道规格由 seerfar 机械填充，无需人工尺寸输入"
    v9 = (spec.get("_meta") or {}).get("prompt_version") == "9card-v1"
    target = "slot4" if v9 else "slot7"
    spec["slots"] = [s for s in spec.get("slots", []) if s.get("slot") != target]
    if v9:
        rows = []
        for part in measurements.split(" · "):
            lab, _, val = part.partition(" ")
            if val:
                rows.append({"label_ru": lab, "value": val})
        err = _overlay_text_problems([r["value"] for r in rows])
        if err:
            return err
        spec["slots"].append({"slot": "slot4", "spec_rows": rows,
                              "source": "manual"})
    else:
        spec["slots"].append({"slot": "slot7", "measurements": measurements,
                              "source": "manual"})
    spec_file.write_text(json.dumps(spec, ensure_ascii=False, indent=2),
                         encoding="utf-8")
    r = subprocess.run([*module_command("image_worker"), "--spec", sp,
                        "--image", img, "--out-dir", assets, "--only", target],
                       capture_output=True, text=True, cwd=ROOT)
    if not (ROOT / assets / f"{target}.png").is_file():
        return f"生成失败: {(r.stderr or '')[-200:]}"
    images = sorted(p.name for p in assets_dir.glob("slot[0-9].png"))
    with P.conn() as c:
        fresh = c.execute("SELECT metrics_json FROM products WHERE id=?",
                          (pid,)).fetchone()
        mm = json.loads(fresh["metrics_json"] or "{}")
        mm["images"] = images
        c.execute("UPDATE products SET metrics_json=?, updated_at=? WHERE id=?",
                  (json.dumps(mm, ensure_ascii=False), P.now(), pid))
        P._event(c, pid, None, target, f"人工输入尺寸生成: {measurements}")
    return None


def gen_slot9(pid: int, kit_text: str) -> str | None:
    """人工确认套装清单 → 写 spec（kit_confirmed）→ 重生 slot9（仅 9card-v1）。"""
    items = [l.strip() for l in kit_text.splitlines() if l.strip()]
    if not items:
        return "至少填写一件套装内容（每行一件）"
    err = _overlay_text_problems(items)
    if err:
        return err
    with P.conn() as c:
        row = c.execute("SELECT state,metrics_json FROM products WHERE id=?",
                        (pid,)).fetchone()
    if not row:
        return "产品不存在"
    if row["state"] != "review_pending":
        return "单图生成仅在审图阶段可用"
    m = load(row)
    sp, assets = m.get("spec_path"), m.get("assets_dir")
    img = m.get("sourcing", {}).get("image_url")
    if not (sp and assets and img):
        return "缺 spec/资产目录/货源图，无法生成"
    spec_file, assets_dir = (ROOT / sp).resolve(), (ROOT / assets).resolve()
    if not (spec_file.is_relative_to(ROOT.resolve())
            and assets_dir.is_relative_to(ROOT.resolve())):
        return "资产路径非法"
    spec = json.loads(spec_file.read_text(encoding="utf-8"))
    if (spec.get("_meta") or {}).get("prompt_version") != "9card-v1":
        return "旧版套图无套装卡"
    spec["slots"] = [s for s in spec.get("slots", []) if s.get("slot") != "slot9"]
    spec["slots"].append({"slot": "slot9", "kit_items": items})
    spec["kit_confirmed"] = True
    spec_file.write_text(json.dumps(spec, ensure_ascii=False, indent=2),
                         encoding="utf-8")
    r = subprocess.run([*module_command("image_worker"), "--spec", sp,
                        "--image", img, "--out-dir", assets, "--only", "slot9"],
                       capture_output=True, text=True, cwd=ROOT)
    if not (ROOT / assets / "slot9.png").is_file():
        return f"生成失败: {(r.stderr or '')[-200:]}"
    images = sorted(p.name for p in assets_dir.glob("slot[0-9].png"))
    with P.conn() as c:
        fresh = c.execute("SELECT metrics_json FROM products WHERE id=?",
                          (pid,)).fetchone()
        mm = json.loads(fresh["metrics_json"] or "{}")
        mm["images"] = images
        c.execute("UPDATE products SET metrics_json=?, updated_at=? WHERE id=?",
                  (json.dumps(mm, ensure_ascii=False), P.now(), pid))
        P._event(c, pid, None, "slot9", f"人工确认套装生成: {len(items)} 件")
    return None


def regen_slot(pid: int, slot: int, extra_prompt: str, *, measurements: str = "") -> dict:
    """单图重生（user-decided 2026-11-16）：追加提示词写 spec slot，只重生该图，
    不改产品状态、不落 eval（非审核决定）；阻塞执行复用 slot7 模式。"""
    if not 1 <= slot <= 9:
        return {"ok": False, "message": "slot 需为 1–9"}
    with P.conn() as c:
        row = c.execute("SELECT state,metrics_json FROM products WHERE id=?",
                        (pid,)).fetchone()
    if not row:
        return {"ok": False, "message": "产品不存在"}
    if row["state"] != "review_pending":
        return {"ok": False, "message": "单图重生仅在审图阶段可用"}
    m = load(row)
    sp, assets = m.get("spec_path"), m.get("assets_dir")
    img = m.get("sourcing", {}).get("image_url")
    if not (sp and assets):
        return {'ok': False, 'message': '缺 spec 或资产目录，无法重生'}
    name = f"slot{slot}"
    spec_file = (ROOT / sp).resolve()
    assets_dir = (ROOT / assets).resolve()
    root = ROOT.resolve()
    if not (spec_file.is_relative_to(root) and assets_dir.is_relative_to(root)):
        return {"ok": False, "message": "资产路径非法"}
    spec = json.loads(spec_file.read_text(encoding="utf-8"))
    meta = spec.get('_meta') or {}
    if slot == 1 and meta.get('primary_from_photo') is True:
        return {'ok': False, 'message': '主图使用已核验的实物照片。需要更换时请打回并重新核验。'}
    if not img and not meta.get('production_subject_reference'):
        return {'ok': False, 'message': '缺货源图，无法重生'}
    pv = meta.get('prompt_version')
    v9 = pv == "9card-v1"
    six = pv == IW.SIX_IMAGE_VERSION
    if six and slot > IW.SET_IMAGE_COUNT:
        return {"ok": False, "message": "六图套图的图位为 1–6"}
    if not six and pv not in ("9card-v1", "packy-v1") and slot == 9:
        return {"ok": False, "message": "旧版套图无第 9 张"}
    entry = next((s for s in spec.get("slots", []) if s.get("slot") == name), None)
    if entry is None:
        if v9 and name == "slot7":  # 多角度卡无 spec 字段，补空条目即可重生
            entry = {"slot": name}
            spec.setdefault("slots", []).append(entry)
        else:
            return {"ok": False, "message": "spec 未编排该图，请先补文案规格"}
    if six and name == "slot2":
        if measurements:
            dimensions = {}
            for part in measurements.split(" · "):
                match = re.fullmatch(r"(Высота|Ширина|Длина) ([0-9]{1,8}(?:[.,][0-9])?) см", part)
                if not match or match[1] in dimensions:
                    return {"ok": False, "message": "请填写有效的长、宽或高，单位为厘米，最多一位小数"}
                whole, _, tenth = match[2].replace(",", ".").partition(".")
                mm = int(whole) * 10 + int(tenth or "0")
                if mm < 1:
                    return {"ok": False, "message": "实测尺寸须大于 0"}
                dimensions[match[1]] = mm
            axes = {"Высота": "height", "Ширина": "width", "Длина": "length"}
            entry.update(dims_mm=list(dimensions.values()), dim_source="manual",
                         dim_axes=[axes[k] for k in dimensions])
        elif not entry.get("dims_mm"):
            return {"ok": False, "message": "请先补录实测尺寸"}
    if extra_prompt:
        entry["extra_prompt"] = extra_prompt
    else:
        entry.pop("extra_prompt", None)
    spec_file.write_text(json.dumps(spec, ensure_ascii=False, indent=2),
                         encoding="utf-8")
    try:
        records = IW.generate_slots(str(spec_file), img, assets_dir, only={name})
    except Exception as exc:
        return {"ok": False, "message": f"重生失败: {str(exc)[:200]}"}
    rec = next((r for r in records if r.get("slot") == name), {})
    if not rec.get("ok") or not (assets_dir / f"{name}.png").is_file():
        return {"ok": False, "message": rec.get("error") or "重生失败"}
    if not six:
        images = sorted(p.name for p in assets_dir.glob("slot[0-9].png"))
    with P.conn() as c:
        # 重读 metrics 只合并 images：阻塞期间其他写入（如 imaging_error）不被陈旧快照抹掉
        fresh = c.execute("SELECT metrics_json FROM products WHERE id=?",
                          (pid,)).fetchone()
        mm = json.loads(fresh["metrics_json"] or "{}")
        if six:
            images = sorted(set(mm.get("images") or []) | {f"{name}.png"})
            progress = mm.get("imaging_progress") or {}
            if name == "slot2" and progress.get("total") == IW.SET_IMAGE_COUNT - 1:
                progress.update(total=IW.SET_IMAGE_COUNT, completed=IW.SET_IMAGE_COUNT)
        mm["images"] = images
        c.execute("UPDATE products SET metrics_json=?, updated_at=? WHERE id=?",
                  (json.dumps(mm, ensure_ascii=False), P.now(), pid))
        P._event(c, pid, None, "slot_regen",
                 "人工补录实测尺寸" if measurements else
                 f"{name} 重生" + ("（自定义提示词）" if extra_prompt else ""))
    return {"ok": True, "slot": name}


def review(pid: int | None, flash: str = "") -> bytes:
    with P.conn() as c:
        pend = c.execute("SELECT * FROM products WHERE state='review_pending'"
                         " ORDER BY updated_at").fetchall()
        imaging = c.execute("SELECT * FROM products WHERE state='imaging'"
                            " ORDER BY updated_at DESC").fetchall()
        regen = {r["product_id"]: r["n"] for r in c.execute(
            "SELECT product_id, COUNT(*) n FROM reviews"
            " WHERE decision='regenerate' GROUP BY product_id")}
        cur = None
        if pend:
            want = pid or pend[0]["id"]
            cur = next((p for p in pend if p["id"] == want), pend[0])

    items = []
    for p in pend:
        m = load(p)
        on = " on" if cur and p["id"] == cur["id"] else ""
        title = m.get("queryCn") or m.get("ozon_title") or p["query"]
        if m.get("need_confirm") or m.get("content_need_confirm"):
            sub = '<span class="warn">文案待核对</span>'
        elif regen.get(p["id"]):
            sub = f"重生成 ×{regen[p['id']]}"
        else:
            sub = "已保存修改" if m.get("listing_edited") else "待核对"
        items.append(
            f'<a class="qitem{on}" href="/review?pid={p["id"]}">'
            f'<div class="t">{ESC(title)}</div>'
            f'<div class="m">#{p["id"]} · {sub}</div></a>')
    imaging_html = ""
    for p in imaging:
        m = load(p)
        err = IQ.imaging_failure_detail(m.get("imaging_error"))
        if p["id"] in IQ._IN_FLIGHT:
            stage = "生图中"
        elif err:
            stage = f"上次生图失败：{err[:60]}"
        else:
            stage = "空闲（未在生图）"
        imaging_html += (
            f'<a class="qitem" href="/product/{p["id"]}" style="opacity:.75">'
            f'<div class="t">{ESC(m.get("ozon_title") or p["query"])}</div>'
            f'<div class="m">#{p["id"]} · {ESC(p["updated_at"][:16])} · {ESC(stage)}'
            f' · trace →</div></a>')
    queue_html = (f'<aside class="queue"><h2>待审商品（{len(pend)}）</h2><div class="queue-links">'
                  f'{"".join(items) or "<div class=dim>暂无待审商品</div>"}</div>'
                  + (f'<h2 style="margin-top:14px">生图中（{len(imaging)}）</h2>'
                     f'<div class="queue-links">{imaging_html}</div>'
                     '<div class="dim" style="margin:2px 4px">重跑 image_worker 出图后 '
                     'sync 自动送回待审</div>' if imaging else "")
                  + "</aside>")

    if not cur:
        return page("图审", "review",
                    f'{flash}<div class="rl">{queue_html}'
                    f'<div class="detail"><div class="dim" style="padding:20px">'
                    f'待审队列为空。已保存或已入队的商品请到 <a href="/products">商品与上架</a> 查询资料和状态。</div></div></div>')

    m = load(cur)
    spec = _spec(m)
    sel, src = m.get("selection", {}), m.get("sourcing", {})

    meta = spec.get("_meta") or {}
    validation = m.get("spec_validation", meta.get("validation"))
    warn = ""
    if m.get("content_need_confirm", m.get("need_confirm", spec.get("need_confirm"))):
        problems = validation if isinstance(validation, list) else []
        plist = "".join(f"<li>{ESC(str(x))}</li>" for x in problems)
        label = f"（{len(problems)} 项）" if problems else ""
        warn = (f'<details class="warnbox"><summary>文案待核对{label}</summary>'
                f'请对照实物或货源核实图片和商品资料。<ul>{plist}</ul></details>')

    if validation == "pass":
        check = '<span class="pos">生成时校验通过</span>'
    elif isinstance(validation, list):
        check = f'生成时有 {len(validation)} 项待核对'
    else:
        check = "—"

    category_id = meta.get("categoryId") or ""
    leaf = CA.lookup_category(category_id) or {}
    try:
        desc, typ = OC.parse_category_ids(category_id)
        verified = '按实际 SKU 确认' if meta.get('source_key') else '历史映射'
        category = f"上架类目 {desc} · 商品类型 {typ}（{verified}）"
    except ValueError:
        category = "上架类目未映射"
    source_link = PL.anchor(PL.offer_url(src.get("url"), src.get("offer_id")), "查看货源")
    competitor = f"竞品 {cur['ozon_id']}"
    competitor_link = PL.anchor(PL.ozon_url(None, cur["ozon_id"]), competitor) or ESC(competitor)
    kv = "".join(f'<div class="row"><span>{a}</span><span>{b}</span></div>' for a, b in [
        ("上架类目", ESC(meta.get("category_path_ru") or leaf.get("pathRu") or spec.get("category_path_ru") or category)),
        ("六维漏斗", ESC(f"月搜 {sel.get('searchVolume', '—')} · 增长 {sel.get('growth30d', '—')}% · 竞争 {sel.get('competingProducts', '—')} · 均价 {sel.get('avgPrice', '—')}₽ · 退货 {sel.get('returnRate', '—')}%")),
        ("趋势", '<span class="dim">⚠ trend worker 未实现（任务3）</span>'),
        ("单位经济", '<span class="dim">⚠ econ worker 未实现（任务4）</span>'),
        ("1688 货源", ESC(f"¥{src.get('price_cny', '—')} · 月销 {src.get('sold_count', '—')} · ")
         + (source_link or "—")),
        ("Ozon 参考价", ESC(f"{sel.get('avgPrice', '—')}₽") + f"（{competitor_link}）"),
        ("prompt 版本", ESC(cur["prompt_version"] or "—")),
        ("机械校验", check),
    ])
    checked = SS.identity(m)
    evidence_html = ''
    if checked.get('decision') == 'same':
        reference = urllib.parse.quote(checked['image_path'], safe='/')
        facts = checked.get('evidence') or {}
        rows = ''.join(f'<div class="row"><span>{label}</span><span>{ESC(facts.get(key, ""))}</span></div>'
                       for key, label in SS.IDENTITY_FIELDS.items())
        evidence_html = (f'<details><summary>已核验的同款 SKU {ESC(checked["sku_id"])}</summary>'
                         f'<div class="kv">{rows}</div><p>{ESC(checked.get("note") or "")}</p>'
                         f'<a href="/media/{reference}" target="_blank" rel="noopener">查看已核验实物图</a></details>')

    opts = "".join(f"<option>{ESC(r)}</option>" for r in P.KILL_REASONS)
    actions = f"""
<form method="POST" action="/action" id="actform">
  <input type="hidden" name="pid" value="{cur['id']}">
  <input type="hidden" name="decision" id="decision" value="">
  <div class="image-decisions">
    <button type="button" class="btn btn-ghost" onclick="askReason('regenerate')">打回重生</button>
    <button type="button" class="btn btn-ghost" onclick="askReason('kill')">毙品</button>
  </div>
  <div class="reason" id="reason">
    <b id="reasonfor"></b> · 请选择原因，本次未保存的上架修改将舍弃。<br>
    <label>原因 <select name="reason" required><option value="">请选择</option>{opts}</select></label>
    <label>备注 <input type="text" name="note" placeholder="选「其他」时必填" size="22"></label>
    <button type="submit" class="confirm">确认提交</button>
    <button type="button" class="cancel" onclick="cancelReason()">取消</button>
  </div>
</form>"""

    heading = (m.get("queryCn") or (sel.get("categoryPath") or "").split(">")[-1].strip()
               or cur["query"])
    offer_id, _ = LW.offer_details(cur, m)
    editor = LF.render(cur["id"], m, spec, category, _package_defaults(m), offer_id=offer_id)
    detail = f'''<main class="detail">
  <header class="detail-head"><div><h1>{ESC(heading)}</h1>
    <div class="review-meta">商品 #{cur['id']} · {'已保存修改' if m.get('listing_edited') else '待审'}
      <a href="/product/{cur['id']}">查看记录</a></div></div></header>
  <div class="detail-grid"><section>
    <div class="group-head"><h2>商品图</h2><span class="dim">点击图片放大</span></div>
    <div id="review-gallery" data-pid="{cur['id']}" data-required="{IW.SET_IMAGE_COUNT if meta.get('primary_from_photo') else 0}">{_slots(m, cur['id'])}</div>
    <p class="dim" id="gallery-note" role="status">核对主体、型号、图中文字及随箱件。单张重生 {_SLOT_COST}，点击后需确认。</p>
    {warn}{actions}
    {evidence_html}
    <details><summary>选品与货源信息</summary><div class="kv">{kv}</div></details>
  </section>{editor}</div></main>'''
    return page("图审", "review", f'{flash}<div class="rl">{queue_html}{detail}</div>', script=LF.JS)


def trace(pid: int) -> bytes | None:
    with P.conn() as c:
        p = c.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
        if not p:
            return None
        evs = c.execute("SELECT * FROM events WHERE product_id=? ORDER BY id", (pid,)).fetchall()
        revs = c.execute("SELECT * FROM reviews WHERE product_id=? ORDER BY id", (pid,)).fetchall()
    m = load(p)
    spec = _spec(m)
    try:
        desc, typ = _spec_ids(m)
        definitions = json.loads((OC.CACHE / f"{desc}_{typ}.json").read_text()).get('attributes', [])
    except (OSError, ValueError, TypeError, AttributeError):
        definitions = []
    images = ['/media/' + urllib.parse.quote(str(path.relative_to(ROOT)))
              + '?v=' + str(path.stat().st_mtime_ns) for path in LE.slot_images(m)]
    publication = LW.publication_status(pid)
    reopen = ''
    if publication['can_publish']:
        reopen = (f'<form class="catalog" method="post" action="/action">'
                  f'<input type="hidden" name="pid" value="{pid}">'
                  '<button class="btn btn-ghost" name="decision" value="reopen">退回重新图审</button></form>')
        if not m.get('reviewed_listing'):
            publication['can_publish'] = False
            reopen = '<p class="warnbox">该商品缺少已审媒体版本，请退回重新图审。</p>' + reopen
    body = reopen + LV.render_saved(p, m, spec, definitions, images, publication)
    ev_html = ''.join(
        f'<div class="ev"><b>{ESC(LV.STATE_NAMES.get(e["from_state"], e["from_state"] or "开始"))} → '
        f'{ESC(LV.STATE_NAMES.get(e["to_state"], e["to_state"]))}</b>'
        f'<p>{ESC(e["note"] or "")}</p><time class="dim">{ESC(e["created_at"])}</time></div>' for e in evs)
    rev_html = ''.join(
        f'<div class="ev"><b>{DECISION_CN.get(r["decision"], ESC(r["decision"] or ""))}</b>'
        f'<p>{ESC(r["reason"] or "")}</p><time class="dim">{ESC(r["decided_at"] or "")}</time></div>' for r in revs)
    body += f'<section class="catalog"><details><summary>状态与审核记录</summary><div class="trace">{ev_html}{rev_html}</div></details></section>'
    return page(f"商品 #{pid}", "products", body, script=LV.JS)


def products(query: str = '', state: str = '') -> bytes:
    with P.conn() as c:
        rows = c.execute("SELECT * FROM products ORDER BY updated_at DESC,id DESC").fetchall()
    return page('商品与上架', 'products',
                LV.render_products(rows, query, state, LW.publishable_ids(rows)), script=LV.CATALOG_JS)


def _spec_ids(m: dict) -> tuple[int, int]:
    return OC.parse_category_ids(_spec(m).get("_meta", {}).get("categoryId", ""))


# 运营常用属性按后台顺序；其余类目必填动态追加。类型由 type_id 提供。
EDITOR_ATTR_IDS = [85, 9048,                  # 品牌 / 型号名称
 23171, 4383, 22390, 8513, 23249, # 主题标签 / 商品净重g / 组合类似品 / 每包数量 / 统一计量数量
                   10096, 10097,              # 商品颜色 / 颜色名称
                   8415, 8416,                # 长度cm / 宽度cm（筛选）
                   4384, 4389, 11650, 22232]  # 配套 / 原产国 / 原厂包装数量 / HS 编码


def _editor_attrs(attrs: list[dict], saved_ids=()) -> list[dict]:
    by_id = {a["id"]: a for a in attrs if a["id"] not in LE.MAPPED_ATTRS}
    common = [by_id.pop(i) for i in EDITOR_ATTR_IDS if i in by_id]
    return common + [a for a in by_id.values() if a.get("is_required") or a["id"] in saved_ids]


def _package_defaults(metrics: dict) -> dict:
    """编辑器包装重量/尺寸自动取值：优先 1688 供应商包装，回退 Seerfar 竞品参考。"""
    sourcing = metrics.get("sourcing") or {}
    run_id, ozon_id = metrics.get("run_id"), (metrics.get("selection") or {}).get("ozonId")
    if run_id and ozon_id:
        try:
            sels = json.loads((SR._run_dir(run_id) / "source-selection.json")
                              .read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            sels = []
        sel = next((s for s in sels if str(s.get("ozonId")) == str(ozon_id)), {})
        if sel.get('offer_url') == sourcing.get('url'):
            sku = next((item for item in (sel.get('detail_snapshot') or {}).get('skus') or []
                        if str(item.get('sku_id')) == str(sourcing.get('sku_id'))), {})
            weight, mm = sku.get('package_weight_g'), sku.get('package_dimensions_mm')
            axes = ('length', 'width', 'height')
            if isinstance(mm, dict):
                mm = [mm.get(axis) for axis in axes]
            if weight and mm and len(mm) == 3 and all(mm):
                return {'weight_g': weight, 'source': '1688 供应商包装',
                        'dimensions_cm': dict(zip(axes, (round(value / 10, 1) for value in mm)))}
    if SS.identity(metrics).get('decision') == 'same':
        return {}
    sm = (metrics.get("selection") or {}).get("source_metrics") or {}
    weight, mm = sm.get("weight"), CA.parse_dims(sm.get("dimension") or "")
    out = {"source": "Seerfar 竞品参考"}
    if weight:
        out["weight_g"] = weight
    if mm:
        out["dimensions_cm"] = dict(zip(("length", "width", "height"),
                                        [round(v / 10, 1) for v in mm]))
    return out if len(out) > 1 else {}


def _tag_attribute(attrs: list[dict]) -> dict | None:
    return next((a for a in attrs if a['id'] == 23171 and a.get('type') == 'String'
                 and not a.get('dictionary_id')), None)


def _rich_attribute(attrs: list[dict]) -> dict | None:
    return next((a for a in attrs if a['id'] == RC.ATTRIBUTE_ID and a.get('type') == 'String'
                 and not a.get('dictionary_id') and not a.get('is_collection')), None)


def _rich_images(pid: int, metrics: dict) -> list[dict]:
    return [{'url': LE.listing_image_url(pid, path.name, LE.image_revision(path)),
             'preview': '/media/' + urllib.parse.quote(str(path.relative_to(ROOT)))
                        + '?v=' + str(path.stat().st_mtime_ns)} for path in LE.slot_images(metrics)]


def editor_data(pid: int) -> dict:
    """仅为选中的待审商品加载类目定义；区分读取失败和没有额外必填属性。"""
    with P.conn() as c:
        row = c.execute("SELECT metrics_json FROM products WHERE id=? AND state='review_pending'",
                        (pid,)).fetchone()
    if not row:
        return {"error": "商品不在待审队列，请刷新后查看"}
    try:
        spec = _spec(load(row))
        attrs = LE.category_attributes(spec)
        edits = spec.get('listing_edits') or {}
        visible = _editor_attrs(attrs, {a['id'] for a in edits.get('attributes', [])})
        tags = _tag_attribute(visible)
        rich = _rich_attribute(attrs)
        return {"attributes": [a for a in visible if a is not tags and a is not rich], "tag_attribute": tags,
                "tag_suggestion": spec.get('hashtags_ru') if tags and not edits else None,
                "description_attribute": next((a for a in attrs if a['id'] == 4191), None),
                "rich_content_attribute": rich, "rich_content_images": _rich_images(pid, load(row))}
    except ValueError as exc:
        return {"attr_error": str(exc)}


def attr_values(pid: int, attr_id: int, query: str) -> dict:
    with P.conn() as c:
        row = c.execute("SELECT metrics_json FROM products WHERE id=? AND state='review_pending'",
                        (pid,)).fetchone()
    if not row:
        return {"error": "商品不在待审队列"}
    try:
        desc, typ = _spec_ids(load(row))
        return {"values": OC.get_attr_values(desc, typ, attr_id, query)}
    except (ValueError, OSError, RuntimeError):
        return {"error": "未能读取 Ozon 字典，请重试"}


def copy_suggestion(form: dict) -> dict:
    """只返回候选文案；当前表单文本可作素材，类目、图片和货源只从待审商品读取。"""
    kind = form.get('kind', [''])[0]
    try:
        pid = int(form['pid'][0])
    except (ValueError, KeyError):
        return {'error': '请选择待审商品'}
    if kind not in ('description', 'tags', 'rich_content'):
        return {'error': '请选择生成主题标签或富内容'}
    title = form.get('ozon_title', [''])[0].strip()
    introduction = form.get('description_ru', [''])[0].strip()
    if len(title) > 200 or len(introduction) > 1000:
        return {'error': '请先缩短商品标题（至多 200 字符）或简介（至多 1000 字符）'}
    with P.conn() as c:
        row = c.execute("SELECT metrics_json FROM products WHERE id=? AND state='review_pending'",
                        (pid,)).fetchone()
    if not row:
        return {'error': '商品不在待审队列，请刷新后查看'}
    metrics = load(row)
    spec = _spec(metrics)
    meta = spec.get('_meta') or {}
    category = meta.get('category_path_ru') or (CA.lookup_category(meta.get('categoryId')) or {}).get('pathRu')
    if not category:
        return {'error': '没有匹配到 Ozon 类目，不能按品类生成；仍可手动填写'}
    try:
        image = None
        if kind in ('tags', 'rich_content'):
            try:
                attrs = LE.category_attributes(spec)
            except LE.CategoryAttributesUnavailable:
                pass  # 草稿仅供预览，采用与上架仍须核对类目定义。
            else:
                if kind == 'tags' and not _tag_attribute(attrs):
                    return {'error': '当前类目不支持自由文本主题标签'}
                if kind == 'rich_content' and not _rich_attribute(attrs):
                    return {'error': '当前类目不支持单值 JSON 富内容'}
        if kind == 'description':
            images = LE.slot_images(metrics)
            if not images:
                return {'error': '没有可供参考的商品图，请手动填写简介'}
            image = images[0]
        elif kind == 'rich_content':
            images = LE.slot_images(metrics)
            if not images:
                return {'error': '没有可用于富内容的商品图，请先生成商品图片'}
            for path in images:
                if path.stat().st_size > 10 * 1024 * 1024:
                    return {'error': '富内容单张商品图须不超过 10 MB'}
                with Image.open(path) as product_image:
                    if product_image.width * product_image.height > 16_000_000:
                        return {'error': '富内容单张商品图须不超过 1600 万像素'}
        facts = (meta.get('verified_sku') or {}).get('evidence') or {}
        supplier_evidence = '；'.join(f'{SS.IDENTITY_FIELDS[key]}：{facts[key]}'
                                    for key in SS.IDENTITY_FIELDS if facts.get(key))
        suggestion = CA.suggest_listing_copy(kind, category=category, title=title,
                                             introduction=introduction,
                                             supplier_title=supplier_evidence or meta.get('title1688') or '',
                                             image=image)
        if kind == 'rich_content':
            media = _rich_images(pid, metrics)
            return {'suggestion': RC.build(suggestion, [img['url'] for img in media]),
                    'rich_content_images': media}
        return {'suggestion': suggestion}
    except ValueError:
        return {'error': '商品资料或富内容格式无效，请核对后重试'}
    except RuntimeError as exc:
        return {'error': str(exc), 'status': 502}
    except OSError:
        return {'error': '无法连接文案服务，请检查网络后重试', 'status': 502}


def api_price(form: dict) -> dict:
    def number(key):
        return float(form[key][0])

    return pricing.calc(
        number("cost"), number("weight"), rate_cnyrub=number("rate"),
        dimensions_cm={k: form[k][0] for k in ("length", "width", "height") if k in form},
        profit_rate=number("profit") / 100,
        old_price_rate=float(form.get("oldrate", ["0"])[0] or 0) / 100,
        ad_rate=number("ad") / 100, other_rate=number("other") / 100)


def api_edit(form: dict) -> dict:
    intent = form.get("intent", ["save"])[0]
    if intent not in ("save", "approve"):
        return {"ok": False, "error": "请选择保存或加入上架队列"}

    def num(k):
        v = form.get(k, [""])[0].strip()
        return float(v) if v else None

    try:
        edits = {"ozon_title": form.get("ozon_title", [""])[0],
                 "description_ru": form.get("description_ru", [""])[0],
                 "dimensions_cm": {k: num(k) for k in ("length", "width", "height")},
                 "weight_g": num("weight_g"),
                 "pricing": json.loads(form.get("pricing", ["{}"])[0])}
        if "attributes" in form:
            edits["attributes"] = json.loads(form["attributes"][0])
        err = LE.save(int(form["pid"][0]), edits, approve=intent == "approve",
                      media_revision=form.get('media_revision', [None])[0],
                      checked_copy=form.get('checked_copy', [''])[0] == '1')
    except (ValueError, TypeError, KeyError, OverflowError):
        err = "提交的商品资料格式无效，请核对后重试"
    except OSError:
        err = "无法读写商品资料，请检查 spec 文件后重试"
    return {"ok": not err, **({"error": err} if err else {})}


def run_detail(run_id: str) -> bytes | None:
    runs = (ROOT / "data/runs").resolve()
    run_dir = (runs / run_id).resolve()
    if run_dir.parent != runs or not (run_dir / "candidates.json").is_file():
        return None
    return page("选品任务结果", "select", RV.render_run(run_dir))


class Handler(BaseHTTPRequestHandler):
    def _send(self, data: bytes, ctype="text/html; charset=utf-8", code=200, *, no_store=False):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        if no_store:
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(data)

    def _redirect(self, url):
        self.send_response(303)
        self.send_header("Location", url)
        self.end_headers()

    def _connections_response(self, result, code=200):
        return self._send(json.dumps(result, ensure_ascii=False).encode(),
                          "application/json; charset=utf-8", code, no_store=True)

    def _desktop_origin(self):
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin")
        return (host == f"127.0.0.1:{self.server.server_port}"
                and (origin is None or origin == f"http://{host}"))

    def _open_product_link(self):
        if (not DESKTOP or not self._desktop_origin()
                or self.headers.get("X-Review-Action") != "open-product-link"):
            return self._send(b"", code=403)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 8192:
                return self._send(b"", code=400)
            form = urllib.parse.parse_qs(self.rfile.read(size).decode(), max_num_fields=1)
        except ValueError:
            return self._send(b"", code=400)
        value = form.get("url", [""])[0]
        url = PL.ozon_url(value) or PL.offer_url(value)
        if not url:
            return self._send(b"", code=400)
        try:
            if webbrowser.open(url, new=2):
                return self._send(b"", code=204)
        except (OSError, webbrowser.Error):
            pass
        return self._send(b"", code=503)

    def _connections_request(self, action, form):
        if (not self._desktop_origin()
                or self.headers.get("X-Review-Action") != "configure-connections"):
            return self._connections_response({"message": "请从桌面连接配置页操作"}, 403)
        try:
            if action == "authorize":
                return self._connections_response({"auth": AUTH1688.start(
                    lambda ak: SETUP.save_integrations({"ALI_1688_AK": ak}))})
            if action == "cancel":
                return self._connections_response({"auth": AUTH1688.cancel()})
            if action in ("save", "enter"):
                updates = {key: values[0] for key, values in form.items()}
                if "ALI_1688_AK" in updates:
                    return self._connections_response({"message": "请通过 1688 官方登录授权"}, 400)
                with DESKTOP_CONNECT_LOCK:
                    SETUP.save_integrations(updates, verify_bailian=DESKTOP_CONNECTED.is_set())
                    status = desktop_connections()
                    if action == "enter":
                        if not status["ready"]:
                            return self._connections_response(
                                {"message": "请先配置百炼、Seerfar、OSS 和 1688 找货授权"}, 409)
                        if not DESKTOP_CONNECTED.is_set():
                            SETUP.test_bailian_connection()
                            P.cmd_init()
                            DESKTOP_CONNECTED.set()
                        status["ok"] = True
                    if status["integrations"].get("ozon"):
                        try:
                            LW.activate_offer_ledger()
                        except (LW.ListingConflict, OfferGatewayError):
                            status["offer_ledger"] = {"enabled": False, "error":
                                "无法启用共享发号，请核对店铺凭据，并联系发布方检查服务地址及专用前缀"}
                        else:
                            status["offer_ledger"] = {"enabled": True}
                return self._connections_response(status)
        except SETUP.SetupError as exc:
            return self._connections_response({"message": str(exc)}, 400)
        except (OSError, UnicodeError):
            return self._connections_response({"message": "无法访问本地配置，请检查应用数据目录权限"}, 500)
        return self._connections_response({"message": "配置操作不存在"}, 404)

    def _shop_offer_records(self, *, action=None):
        def reject(message, code):
            return self._connections_response({'ok': False, 'error': message}, code)

        if (not DESKTOP or not ipaddress.ip_address(self.client_address[0]).is_loopback
                or not self._desktop_origin() or len(self.headers.get_all('Host', [])) != 1
                or len(self.headers.get_all('Origin', [])) > 1
                or 'Forwarded' in self.headers or 'X-Forwarded-For' in self.headers
                or self.headers.get('Sec-Fetch-Site') not in (None, 'same-origin', 'none')):
            return reject('请从本机桌面工作台查看同店记录', 403)
        if '?' in self.path:
            return reject('同店记录接口不接受查询参数', 400)
        if action:
            if self.headers.get_all('X-Review-Action') != ['publish']:
                return reject('请从同店记录中查询原任务', 403)
            try:
                lengths = self.headers.get_all('Content-Length', [])
                if (len(lengths) != 1 or not re.fullmatch(r'[0-9]+', lengths[0])
                        or self.headers.get('Transfer-Encoding') is not None
                        or len(self.headers.get_all('Content-Type', [])) != 1
                        or self.headers.get_content_type() != 'application/x-www-form-urlencoded'):
                    raise ValueError
                size = int(lengths[0])
                if not 0 < size <= 16384:
                    raise ValueError
                body = self.rfile.read(size)
                if len(body) != size or re.search(rb'%(?![0-9a-fA-F]{2})', body):
                    raise ValueError
                fields = urllib.parse.parse_qsl(body.decode(), keep_blank_values=True, strict_parsing=True,
                                                errors='strict', max_num_fields=3)
                form = dict(fields)
                draft_id, task_id = form.get('draft_id', ''), form.get('task_id', '')
                attempt_id = form.get('attempt_id')
                if (len(form) != len(fields) or form.keys() - {'draft_id', 'task_id', 'attempt_id'}
                        or not draft_id or draft_id != draft_id.strip() or not draft_id.isprintable()
                        or not re.fullmatch(r'[1-9][0-9]{0,18}', task_id) or int(task_id) >= 2**63
                        or attempt_id is not None and not re.fullmatch(r'sha256:[a-f0-9]{64}', attempt_id)):
                    raise ValueError
            except ValueError:
                return reject('请从刷新后的列表选择有效的草稿和原任务', 400)
        try:
            if not SETUP.integration_status()['ozon']:
                return reject('请先配置 Ozon 店铺连接', 409)
            if action:
                expected = {'expected_task_id': int(task_id), 'expected_attempt_id': attempt_id}
                if action == 'refresh':
                    LW.refresh_shop_offer_record(draft_id, **expected)
                    result = {'ok': True}
                else:
                    result = {'ok': True, 'product': LW.shop_offer_product(draft_id, **expected)}
            else:
                records = LW.shop_offer_records()
                result = {'records': [{**row, 'task_id': str(row['task_id']) if row['task_id'] else None,
                                       'product_id': str(row['product_id']) if row.get('product_id') else None}
                                      for row in records]}
        except LW.ListingTaskChanged as exc:
            return reject(str(exc), 409)
        except LW.ListingConflict:
            return reject('无法核对同店记录，请检查当前店铺和原任务', 409)
        except OfferGatewayError:
            return reject('暂时无法访问共享发号服务，请检查店铺连接', 502)
        except Exception:
            return reject('暂时无法处理同店记录，请重新读取', 500)
        return self._connections_response(result)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if self.path.partition('?')[0] == SHOP_RECORDS_PATH:
            return self._shop_offer_records()
        qs = urllib.parse.parse_qs(u.query)
        if DESKTOP and u.path == CONNECTIONS_PATH:
            try:
                return self._connections_response(desktop_connections())
            except (OSError, UnicodeError):
                return self._connections_response({"message": "无法读取本地配置，请检查应用数据目录权限"}, 500)
        batch_path = re.fullmatch(r'/api/listing-batches/(latest|[0-9a-f]{32})', u.path)
        if batch_path:
            try:
                result, code = LW.batch_status(None if batch_path[1] == 'latest' else batch_path[1]), 200
            except LookupError:
                result, code = {'ok': False, 'error': '批量任务不存在'}, 404
            except Exception:
                result, code = {'ok': False, 'error': '暂时无法读取批量进度，请稍后重新读取'}, 500
            return self._send(json.dumps(result, ensure_ascii=False).encode(), 'application/json; charset=utf-8', code)
        search_path = re.fullmatch(r'/api/products/(\d+)/source-search', u.path)
        if search_path:
            try:
                result, code = SEARCH.status(int(search_path[1])), 200
            except LookupError:
                result, code = {'ok': False, 'message': '商品不存在'}, 404
            return self._send(json.dumps(result, ensure_ascii=False).encode(), 'application/json; charset=utf-8', code)
        listing_path = re.fullmatch(r'/api/products/(\d+)/listing', u.path)
        if listing_path:
            try:
                result, code = LW.publication_status(int(listing_path[1])), 200
            except LookupError:
                result, code = {'ok': False, 'error': '商品不存在'}, 404
            return self._send(json.dumps(result, ensure_ascii=False).encode(), 'application/json; charset=utf-8', code)
        if u.path == "/":
            return self._redirect("/setup")
        if u.path == "/setup":
            if DESKTOP:
                return self._send(SETUP_VIEW.render_connections(editing=qs.get("edit") == ["1"]).encode(),
                                  no_store=True)
            return self._send(SETUP_VIEW.render().encode())
        if u.path == "/select":
            if DESKTOP and not DESKTOP_CONNECTED.is_set():
                return self._redirect("/setup")
            active = SR.active_selection()
            if active:
                status = SR.get_selection_status(active)
                if status["state"] == "running":
                    return self._redirect("/selection/" + urllib.parse.quote(active))
            return self._send(page("Ozon 选品助手", "select", SV.render()))
        if u.path.startswith("/selection/"):
            run_id = urllib.parse.unquote(u.path[len("/selection/"):])
            try:
                SR.get_selection_status(run_id)
            except SI.InputError:
                return self._send(b"404", code=404)
            return self._send(page("热销榜单", "select", SV.render_hot_page(run_id)))
        if u.path == "/runs":
            return self._send(page("选品记录", "runs",
                                   SV.render_runs(SR.list_selections())))
        if u.path.startswith("/runs/") and u.path.endswith("/log"):
            run_id = urllib.parse.unquote(u.path[len("/runs/"):-len("/log")])
            try:
                log = SR.selection_log(run_id)
            except SI.InputError:
                return self._send(b"404", code=404)
            return self._send(page("选品日志", "runs", SV.render_log(log)))
        if u.path == "/products":
            return self._send(products(qs.get('q', [''])[0], qs.get('state', [''])[0]))
        if u.path == "/review":
            pid = int(qs["pid"][0]) if "pid" in qs else None
            queued = qs.get('queued', [''])[0]
            from_queue = re.fullmatch(r'[0-9]+', queued)
            if pid is not None and not from_queue:
                with P.conn() as c:
                    row = c.execute("SELECT state FROM products WHERE id=?", (pid,)).fetchone()
                if row and row['state'] != 'review_pending':
                    return self._redirect(f'/product/{pid}')
            flash = ('<div class="okbox">✅ 尺寸图已生成并入队列，'
                     '请重点核对数字与实物一致</div>' if qs.get("ok") else "")
            if from_queue:
                flash = (f'<div class="okbox" role="status">商品 #{queued} 已加入本地上架队列。'
                         f' <a href="/product/{queued}">查看已入队商品</a></div>')
            if qs.get("edited"):
                flash = '<div class="okbox" role="status">修改已保存，商品仍在待审队列。</div>'
            if qs.get("regen"):
                rp = qs["regen"][0]
                flash = (f'<div class="okbox">🔁 #{ESC(rp)} 已打回 → 生图队列（imaging），'
                         f'见下方「重生中」列表或 <a href="/product/{ESC(rp)}">完整 trace</a>。'
                         f'重跑 image_worker 换 seed 出图后，sync 会自动送回待审队列</div>')
            return self._send(review(pid, flash))
        if u.path == "/api/editor-data":
            return self._send(json.dumps(editor_data(int(qs["pid"][0])),
                                         ensure_ascii=False).encode(),
                              "application/json; charset=utf-8")
        if u.path == "/api/attr-values":
            return self._send(json.dumps(
                attr_values(int(qs["pid"][0]), int(qs["attr"][0]),
                            qs.get("q", [""])[0]), ensure_ascii=False).encode(),
                "application/json; charset=utf-8")
        if u.path == "/api/listing-categories":
            words = qs.get("q", [""])[0][:120].casefold().split()
            language = 'ZH_HANS' if any(re.search(r'[\u3400-\u9fff]', word) for word in words) else 'RU'
            try:
                leaves = OC.listing_category_leaves(language) if words else []
            except ValueError as exc:
                return self._send(json.dumps({'message': str(exc)}, ensure_ascii=False).encode(),
                                  'application/json; charset=utf-8', 502, no_store=True)
            candidates = [{"id": item["categoryId"], "label": item["pathRu"]}
                          for item in leaves if all(word in (item["pathRu"] + " " + item["categoryId"]).casefold()
                                                     for word in words)][:25]
            return self._send(json.dumps(candidates, ensure_ascii=False).encode(),
                              "application/json; charset=utf-8", no_store=True)
        m_q = re.fullmatch(r"/api/runs/([\w-]+)/queue-status", u.path)
        if m_q:
            run_id = m_q.group(1)
            with _BATCH_LOCK:
                entry = _BATCH.get(run_id)
                snap = dict(entry) if entry else None
            active = bool(snap) and snap['thread'].is_alive()
            pids = list(snap['pids']) if snap else []
            with P.conn() as c:
                rows = c.execute("SELECT id,state,metrics_json FROM products"
                                 " WHERE state IN ('sourced','checked','profitable','imaging','review_pending','approved','listed','dead')").fetchall()
            for r in rows:
                try:
                    mm = json.loads(r['metrics_json'] or '{}')
                except json.JSONDecodeError:
                    continue
                if (mm.get('run_id') == run_id and r['id'] not in pids
                        and (not snap or r['state'] == 'sourced')
                        and (r['state'] != 'dead' or mm.get('imaging_progress'))):
                    pids.append(r['id'])
            with P.conn() as c:
                items = []
                for pid in pids:
                    row = c.execute("SELECT id,ozon_id,state,metrics_json FROM products WHERE id=?",
                                    (pid,)).fetchone()
                    mm = json.loads(row["metrics_json"] or "{}") if row else {}
                    done = bool(snap) and pid in snap["results"]
                    discarded = bool(row and P.candidate_discarded(c, mm, row['ozon_id']))
                    items.append({"pid": pid, "state": row["state"] if row else "gone",
                                  "imaging_error": mm.get("imaging_error"),
                                  "has_source": bool(mm.get("sourcing")),
                                  "discarded": discarded,
                                  "source_search_active": (mm.get("source_search") or {}).get("state") == "running",
                                  "can_image": bool(row and row['state'] in ('sourced', 'imaging')
                                                    and not discarded and IQ.imaging_block(mm) is None),
                                  "identity_status": SS.identity(mm).get('decision', 'pending'),
                                  "progress": IQ.progress(row, active=pid in IQ._IN_FLIGHT) if row else None,
                                  "active": bool(snap) and snap["active"] == pid,
                                  "queued": bool(snap) and pid in snap['pids'] and active and not done
                                  and snap["active"] != pid})
                review_pending_total = c.execute("SELECT COUNT(*) FROM products WHERE state='review_pending'").fetchone()[0]
            members = [it for it in items if not snap or it['pid'] in snap['pids']]
            progress = IQ.batch_progress(members)
            finished = (not active and (bool(snap) or (progress['started']
                        and progress['completed_products'] + progress['failed_products'] == progress['total_products'])))
            return self._send(json.dumps(
                {"ok": True, "active": active, "finished": finished,
                 "items": items, "progress": progress, "review_pending_total": review_pending_total}, ensure_ascii=False).encode(),
                "application/json; charset=utf-8")
        m_stage = re.fullmatch(r"/api/products/(\d+)/stage", u.path)
        if m_stage:
            pid = int(m_stage.group(1))
            with P.conn() as c:
                row = c.execute("SELECT id,ozon_id,state,metrics_json FROM products WHERE id=?",
                                (pid,)).fetchone()
                mm = load(row) if row else {}
                discarded = bool(row and P.candidate_discarded(c, mm, row['ozon_id']))
            if not row:
                return self._send(json.dumps(
                    {"ok": False, "message": "产品不存在"}, ensure_ascii=False).encode(),
                    "application/json; charset=utf-8", 404)
            return self._send(json.dumps(
                {"ok": True, "pid": pid, "state": row["state"],
                 "imaging_error": IQ.imaging_failure_detail(mm.get("imaging_error")),
                 "imaging_active": pid in IQ._IN_FLIGHT,
                 "discarded": discarded,
                 "can_image": not discarded and row['state'] in ('sourced', 'imaging') and IQ.imaging_block(mm) is None,
                 "identity_status": SS.identity(mm).get('decision', 'pending'),
                 'source_key': SS.source_key(mm),
                 'source_search_active': (mm.get('source_search') or {}).get('state') == 'running',
                 "progress": IQ.progress(row, active=pid in IQ._IN_FLIGHT)}, ensure_ascii=False).encode(),
                "application/json; charset=utf-8")
        if u.path == "/api/selection-image":
            source = qs.get("url", [""])[0]
            try:
                data, content_type = fetch_selection_image(source)
            except (OSError, ValueError):
                return self._send(b"404", code=404)
            return self._send(data, content_type)
        if u.path.startswith("/api/selection-runs/") and u.path.endswith("/candidates"):
            run_id = urllib.parse.unquote(
                u.path[len("/api/selection-runs/"):-len("/candidates")])
            try:
                candidates = SR.selection_candidates(run_id)
            except SI.InputError as exc:
                return self._send(json.dumps(
                    {"ok": False, "message": str(exc)}, ensure_ascii=False).encode(),
                    "application/json; charset=utf-8", 404)
            for candidate in candidates:
                candidate["productUrl"] = PL.ozon_url(candidate.get("productUrl"), candidate.get("ozonId"))
            return self._send(json.dumps(
                {"ok": True, "candidates": candidates}, ensure_ascii=False).encode(),
                "application/json; charset=utf-8")
        if u.path.startswith("/api/selection-runs/"):
            run_id = urllib.parse.unquote(u.path[len("/api/selection-runs/"):])
            try:
                status = SR.get_selection_status(run_id)
            except SI.InputError as exc:
                return self._send(json.dumps(
                    {"ok": False, "message": str(exc)}, ensure_ascii=False).encode(),
                    "application/json; charset=utf-8", 404)
            return self._send(json.dumps({"ok": True, **status}, ensure_ascii=False).encode(),
                              "application/json; charset=utf-8")
        if u.path.startswith("/run/"):
            run_id = urllib.parse.unquote(u.path[len("/run/"):])
            body = run_detail(run_id)
            return self._send(body or b"404", code=200 if body else 404)
        product_path = re.fullmatch(r'/product/(\d+)', u.path)
        if product_path:
            body = trace(int(product_path[1]))
            return self._send(body or '商品不存在'.encode(), code=200 if body else 404)
        if u.path.startswith("/media/"):
            rel = Path(urllib.parse.unquote(u.path[len("/media/"):]))
            full = (ROOT / rel).resolve()          # 防目录穿越
            if full.is_file() and GEN.resolve() in full.parents:
                return self._send(full.read_bytes(), 'image/jpeg' if full.suffix == '.jpg' else 'image/png')
            return self._send(b"404", code=404)
        return self._send(b"404", code=404)

    def _listing_request(self, action: str, product_id: str | None = None):
        def respond(result, code=200):
            return self._send(json.dumps(result, ensure_ascii=False).encode(),
                              'application/json; charset=utf-8', code, no_store=True)

        if self.headers.get('X-Review-Action') != 'publish':
            return respond({'ok': False, 'error': '请从工作台操作'}, 403)
        batch = product_id is None
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if size < 0:
                raise ValueError
            form = urllib.parse.parse_qs(self.rfile.read(size).decode(), keep_blank_values=True)
            pids = [int(value) for value in (form.get('pid', []) if batch else [product_id])]
            if not pids or any(not 0 < pid < 2**63 for pid in pids):
                raise ValueError
        except (ValueError, OverflowError):
            return respond({'ok': False, 'error': '请选择有效的商品'}, 400)
        task_id = None
        if action == 'refresh':
            tasks = form.get('task_id', [])
            if len(tasks) != 1 or not re.fullmatch(r'[1-9][0-9]{0,18}', tasks[0]) or int(tasks[0]) >= 2**63:
                return respond({'ok': False, 'error': '请刷新商品记录后查询原任务'}, 400)
            task_id = int(tasks[0])
        if action != 'refresh' and form.get('confirm') != [action]:
            message = {'prepare': '请从工作台准备货号', 'publish': '请先确认上传图片并提交到 Ozon',
                       'reassign': '请先确认作废货号并重新分配'}[action]
            return respond({'ok': False, 'error': message}, 400)
        offers = form.get('offer_id', [])
        if action in ('publish', 'reassign') and (len(offers) != len(set(pids)) or any(not offer.strip() for offer in offers)):
            return respond({'ok': False, 'error': '请先准备并确认所选商品的货号'}, 400)
        retry_ids = form.get('retry_attempt_id', [])
        if retry_ids and (action != 'publish' or len(retry_ids) != len(offers)):
            return respond({'ok': False, 'error': '请逐项核对货号和已拒收的提交编号'}, 400)
        retry_args = {}
        if any(retry_ids):
            if batch:
                retry_args['expected_retry_attempt_ids'] = [token or None for token in retry_ids]
            else:
                retry_args['expected_retry_attempt_id'] = retry_ids[0]
        code = 200 if action in ('prepare', 'reassign') else 202
        try:
            if action == 'prepare':
                result = {'ok': True, **LW.prepare_offers(pids)}
            elif action == 'reassign':
                result = {'ok': True, **LW.reassign_offer(pids[0], expected_offer=offers[0])}
            elif action == 'refresh':
                result = LW.start_listing(pids[0], refresh=True, expected_task_id=task_id)
            elif batch:
                result = LW.start_batch(pids, expected_offers=offers, **retry_args)
            else:
                result = LW.start_listing(pids[0], expected_offer=offers[0], **retry_args)
        except LookupError:
            return respond({'ok': False, 'error': '所选商品不存在，请刷新列表' if batch else '商品不存在'}, 404)
        except LW.ListingConflict as exc:
            return respond({'ok': False, 'error': str(exc)}, 409)
        except ValueError as exc:
            return respond({'ok': False, 'error': str(exc) or '请选择有效的待上架商品'}, 400)
        except Exception:
            message = {'prepare': '无法准备货号，请刷新记录后重试', 'reassign': '无法确认重新分配结果，请先刷新本条记录',
                       'refresh': '无法启动查询，请刷新记录后重试',
                       'publish': '无法启动发布任务，请先重新读取进度，勿连续提交'}[action]
            return respond({'ok': False, 'error': message}, 500)
        return respond(result, code)

    def _source_identity_request(self, pid: int, *, details: bool):
        def respond(data, status=200):
            return self._send(json.dumps(data, ensure_ascii=False).encode(),
                              'application/json; charset=utf-8', status, no_store=True)

        if (self.headers.get('X-Review-Action') != 'source-identity'
                or (DESKTOP and not self._desktop_origin())):
            return respond({'ok': False, 'message': '请从选品任务结果核验货源。'}, 403)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            limit = 4096 if details else 26 * 1024 * 1024
            if not 0 < size <= limit:
                raise ValueError
            form = urllib.parse.parse_qs(self.rfile.read(size).decode(), max_num_fields=12)
        except (ValueError, UnicodeError):
            return respond({'ok': False, 'message': '核验表单无效，实物图请上传不超过 6 MB 的图片。'}, 400)

        def field(name):
            return form.get(name, [''])[0].strip()

        expected = field('expected')
        sku_id = field('sku_id')
        note = field('note')
        decision = field('decision')
        evidence = {key: field(key) for key in SS.IDENTITY_FIELDS}
        if not details and (decision not in ('same', 'review', 'different') or not 0 < len(note) <= 500
                            or any(len(value) > 300 for value in evidence.values())
                            or sku_id and not re.fullmatch(r'[1-9][0-9]{0,31}', sku_id)):
            return respond({'ok': False, 'message': '请核对 SKU 编号、核验结果和依据。'}, 400)
        unknown = {'未知', '不确定', '待核实', '未核实', '未获取', '不清楚', '不详'}
        if decision == 'same' and (not sku_id or any(not fact or fact in unknown for fact in evidence.values())):
            return respond({'ok': False, 'message': '请填写具体 SKU 编号及四项已核实的商品事实。'}, 400)
        photo = field('photo')
        category_id = field('category_id') if decision == 'same' else ''
        category = None
        if category_id:
            if not re.fullmatch(r'[0-9]{1,18}(?:_[0-9]{1,18}){1,15}', category_id):
                return respond({'ok': False, 'message': '请选择完整的 Ozon 上架类目与商品类型。'}, 400)
            try:
                category = OC.active_listing_category(category_id)
            except ValueError as exc:
                return respond({'ok': False, 'message': str(exc)}, 400)
        try:
            jpeg = _source_reference_jpeg(photo) if photo and decision == 'same' else None
        except ValueError as exc:
            return respond({'ok': False, 'message': str(exc)}, 400)

        saved_image = None
        try:
            with _BATCH_LOCK, IQ._FLIGHT_LOCK, P.conn() as c:
                if not details:
                    c.execute('BEGIN IMMEDIATE')
                row = c.execute('SELECT ozon_id,state,metrics_json FROM products WHERE id=?', (pid,)).fetchone()
                if not row:
                    return respond({'ok': False, 'message': '商品不存在。'}, 404)
                metrics = load(row)
                if P.candidate_discarded(c, metrics, row['ozon_id']):
                    return respond({'ok': False, 'message': '此候选已放弃，请在原选品任务恢复。'}, 409)
                source = metrics.get('sourcing') or {}
                offer_id = SS._offer_id(source)
                if (row['state'] not in ('sourced', 'imaging') or not offer_id
                        or pid in IQ._IN_FLIGHT or _queued_for_imaging(pid)
                        or (metrics.get('source_search') or {}).get('state') == 'running'):
                    return respond({'ok': False, 'message': '当前无法核验，请先选择货源或等任务结束。'}, 409)
                if expected != SS.source_key(metrics):
                    return respond({'ok': False, 'message': '货源或 SKU 核验已变化，请刷新后重新核对。'}, 409)
                if not details:
                    previous = SS.identity(metrics)
                    image_path = previous.get('image_path') if previous.get('sku_id') == sku_id else None
                    if decision == 'same' and jpeg is None:
                        image = (ROOT / image_path).resolve() if image_path else None
                        if image is None or GEN.resolve() not in image.parents or not image.is_file():
                            return respond({'ok': False, 'message': '请上传该 SKU 的实物参考图。'}, 400)
                    token = uuid.uuid4().hex
                    if jpeg is not None:
                        path = GEN / 'source-references' / f'{pid}-{token}.jpg'
                        path.parent.mkdir(parents=True, exist_ok=True)
                        saved_image = path
                        path.write_bytes(jpeg)
                        image_path = str(path.relative_to(ROOT))
                    source.update(choice_token=token)
                    if sku_id:
                        if str(source.get('sku_id') or '') != sku_id:
                            if source.pop('sku_purchase_price_cny', None) is not None:
                                source.pop('price_cny', None)
                            source.pop('matched_specs', None)
                        source['sku_id'] = sku_id
                    metrics['source_identity'] = {'source_key': SS.source_key(metrics),
                                                  'sku_id': str(source.get('sku_id') or ''), 'decision': decision,
                                                  'note': note, 'evidence': evidence,
                                                  'image_path': image_path if decision == 'same' else None,
                                                  'category_id': category_id,
                                                  'category_label': category['pathRu'] if category else '',
                                                  'photo_authorized': decision == 'same' and field('photo_authorized') == '1',
                                                  'checked_at': P.now()}
                    metrics.pop('imaging_error', None)
                    c.execute('UPDATE products SET metrics_json=?,updated_at=? WHERE id=?',
                              (json.dumps(metrics, ensure_ascii=False), P.now(), pid))
                    label = {'same': '确认同款', 'review': '证据不足', 'different': '明确不同款'}[decision]
                    P._event(c, pid, row['state'], row['state'], f'同款核验：{label}，货源 {offer_id}，SKU {sku_id or "待核实"}')
        except (OSError, ValueError, sqlite3.Error):
            if saved_image is not None:
                saved_image.unlink(missing_ok=True)
            return respond({'ok': False, 'message': '无法保存或读取核验记录，请稍后重试。'}, 500)
        if not details:
            return respond({'ok': True, 'decision': decision})

        snapshot = offer_detail.load_offer_detail(f'https://detail.1688.com/offer/{offer_id}.html')
        skus = [{'sku_id': item['sku_id'], 'sku_specs': item.get('sku_specs') or {}}
                for item in snapshot['skus'] if re.fullmatch(r'[1-9][0-9]{0,31}', str(item.get('sku_id', '')))]
        message = '' if skus else '暂未读到规格，请打开所选货源核对具体 SKU，也可保存为证据不足。'
        return respond({'ok': True, 'skus': skus, 'message': message})

    def _run_result_action(self, run_id: str, action: str):
        def reject(message, code):
            return self._connections_response({'ok': False, 'message': message}, code)

        if (self.headers.get('X-Review-Action') != action
                or (DESKTOP and not self._desktop_origin())):
            return reject('请从选品任务结果页操作。', 403)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 128 * 1024:
                raise ValueError
            form = urllib.parse.parse_qs(self.rfile.read(size).decode(), max_num_fields=1000)
        except (ValueError, UnicodeError):
            return reject('结果页操作请求无效。', 400)

        if action == 'candidate-discard':
            ozon_id = form.get('ozon_id', [''])[0]
            choice = form.get('choice', [''])[0]
            if not re.fullmatch(r'[0-9]{1,32}', ozon_id) or choice not in ('discard', 'restore'):
                return reject('候选编号或操作无效。', 400)
            try:
                candidates, _ = RV._run_inputs(SR._run_dir(run_id))
            except (OSError, ValueError):
                return reject('无法读取选品任务结果。', 404)
            if not any(str(candidate.get('ozonId')) == ozon_id for candidate in candidates):
                return reject('此候选不在该选品任务中。', 404)
            with _BATCH_LOCK, IQ._FLIGHT_LOCK, P.conn() as c:
                c.execute('BEGIN IMMEDIATE')
                if choice == 'discard':
                    if SR.active_selection() == run_id:
                        return reject('选品任务仍在执行，请等待任务结束。', 409)
                    for row in c.execute('SELECT id,state,metrics_json FROM products WHERE ozon_id=?', (ozon_id,)):
                        metrics = load(row)
                        if metrics.get('run_id') != run_id:
                            continue
                        pid = row['id']
                        if (not P.can_discard_candidate(row['state'], metrics) or pid in IQ._IN_FLIGHT
                                or pid in _BATCH.get(run_id, {}).get('pids', ())):
                            return reject('该候选已进入生图流程或正在找货，当前无法放弃。', 409)
                    c.execute('INSERT OR IGNORE INTO candidate_discards VALUES(?,?)', (run_id, ozon_id))
                else:
                    c.execute('DELETE FROM candidate_discards WHERE run_id=? AND ozon_id=?', (run_id, ozon_id))
            return self._connections_response({'ok': True, 'discarded': choice == 'discard'})

        items = form.get('item', [])
        if not items or any(not re.fullmatch(r'[1-9][0-9]{0,17}:[0-9a-f]{64}', item) for item in items):
            return reject('请勾选可生图的候选后再提交。', 400)
        confirmed = dict(item.split(':') for item in items)
        if len(confirmed) != len(items):
            return reject('生图名单中有重复候选，请重新勾选。', 400)
        pids = [int(pid) for pid in confirmed]
        with _BATCH_LOCK, IQ._FLIGHT_LOCK, P.conn() as c:
            cur = _BATCH.get(run_id)
            if cur and cur['thread'].is_alive():
                return reject('该选品任务的生图队列正在执行。', 409)
            for pid in pids:
                row = c.execute('SELECT ozon_id,state,metrics_json FROM products WHERE id=?', (pid,)).fetchone()
                try:
                    metrics = load(row) if row else {}
                except json.JSONDecodeError:
                    metrics = {}
                if (not row or row['state'] != 'sourced' or metrics.get('run_id') != run_id
                        or pid in IQ._IN_FLIGHT or _queued_for_imaging(pid)
                        or P.candidate_discarded(c, metrics, row['ozon_id'])
                        or SS.source_key(metrics) != confirmed[str(pid)] or IQ.imaging_block(metrics)):
                    return reject('勾选名单或生图资格已变化，请刷新结果页后重新确认整批。', 409)
            entry = {'pids': pids, 'active': None, 'results': {}, 'thread': threading.Thread(
                target=_run_batch, args=(run_id, pids), daemon=True)}
            _BATCH[run_id] = entry
            entry['thread'].start()
        return self._connections_response({'ok': True, 'pids': pids})

    def do_POST(self):
        path = self.path.partition('?')[0]
        if path in (SHOP_RECORDS_PATH + '/refresh', SHOP_RECORDS_PATH + '/product'):
            return self._shop_offer_records(action=path.rsplit('/', 1)[1])
        if self.path == "/api/open-product-link":
            return self._open_product_link()
        if DESKTOP and self.path.startswith(CONNECTIONS_PATH + "/"):
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 <= size <= 100_000:
                    return self._connections_response({"message": "配置内容过长"}, 413)
                form = urllib.parse.parse_qs(self.rfile.read(size).decode(), max_num_fields=16)
            except (ValueError, UnicodeError):
                return self._connections_response({"message": "配置格式有误"}, 400)
            return self._connections_request(self.path[len(CONNECTIONS_PATH) + 1:], form)
        if self.path in ('/api/listing-batches', '/api/listing-batches/prepare'):
            return self._listing_request('prepare' if self.path.endswith('/prepare') else 'publish')
        listing_path = re.fullmatch(r'/api/products/(\d+)/(publish|listing-(?:prepare|refresh|reassign))', self.path)
        if listing_path:
            return self._listing_request(listing_path[2].removeprefix('listing-'), listing_path[1])
        source_path = re.fullmatch(r'/api/products/(\d+)/(source-identity|source-details)', self.path)
        if source_path:
            return self._source_identity_request(int(source_path[1]), details=source_path[2] == 'source-details')
        run_action = re.fullmatch(r'/api/runs/([A-Za-z0-9-]+)/(candidate-discard|imagine-batch)', self.path)
        if run_action:
            return self._run_result_action(*run_action.groups())
        form = urllib.parse.parse_qs(
            self.rfile.read(int(self.headers["Content-Length"])).decode(),
            keep_blank_values=self.path == "/api/selection-runs")
        if self.path == "/api/setup/seerfar":
            if (self.headers.get("X-Review-Action") != "configure-seerfar"
                    or (DESKTOP and not self._desktop_origin())):
                result, code = {"ok": False, "message": "请从选品页面保存 Seerfar API Key"}, 403
            else:
                try:
                    SETUP.save_seerfar_key(form.get("api_key", [""])[0])
                    result, code = {"ok": True}, 200
                except SETUP.SetupError as exc:
                    result, code = {"ok": False, "message": str(exc)}, 400
                except OSError:
                    result, code = {"ok": False, "message": "无法保存 Seerfar API Key，请检查本地配置目录权限"}, 500
            return self._send(json.dumps(result, ensure_ascii=False).encode(),
                              "application/json; charset=utf-8", code)
        if self.path == "/api/setup/configure":
            if DESKTOP:
                return self._connections_response({"message": "请在连接配置中保存"}, 404)
            try:
                SETUP.save_bailian_key(form.get("api_key", [""])[0])
                result, code = {"ok": True}, 200
            except SETUP.SetupError as exc:
                result, code = {"ok": False, "message": str(exc)}, 400
            return self._send(json.dumps(result, ensure_ascii=False).encode(),
                              "application/json; charset=utf-8", code)
        if self.path == "/api/setup/test":
            if DESKTOP:
                return self._connections_response({"message": "请在连接配置中测试"}, 404)
            try:
                result, code = SETUP.test_bailian_connection(), 200
            except SETUP.SetupError as exc:
                result, code = {"ok": False, "message": str(exc)}, 502
            return self._send(json.dumps(result, ensure_ascii=False).encode(),
                              "application/json; charset=utf-8", code)
        if (self.path == "/api/selection-runs" or
                self.path.startswith("/api/selection-runs/") and
                (self.path.endswith("/retry") or self.path.endswith("/approve"))):
            try:
                if self.path == "/api/selection-runs":
                    if DESKTOP and not DESKTOP_CONNECTED.is_set():
                        return self._connections_response({"message": "请先完成桌面连接配置"}, 409)
                    result = SR.start_selection(
                        {key: values[0] for key, values in form.items()})
                elif self.path.endswith("/approve"):
                    if (self.headers.get("X-Review-Action") != "confirm-sourcing"
                            or (DESKTOP and not self._desktop_origin())):
                        return self._connections_response({"message": "请从热销榜单确认找货"}, 403)
                    run_id = urllib.parse.unquote(
                        self.path[len("/api/selection-runs/"):-len("/approve")])
                    result = SR.confirm_selection(
                        run_id, form.get("ozon_ids", []),
                        restrictions_checked=form.get("restrictions_checked") == ["1"])
                else:
                    run_id = urllib.parse.unquote(self.path[len("/api/selection-runs/"):-len("/retry")])
                    result = SR.retry_selection(run_id)
                code = 200
            except SI.InputError as exc:
                result, code = {"ok": False, "message": str(exc)}, 400
            except SI.ExchangeRateUnavailable as exc:
                result, code = {"ok": False, "message": str(exc)}, 503
            except SR.SelectionBusy as exc:
                result, code = {"ok": False, "message": str(exc)}, 409
            return self._send(json.dumps(result, ensure_ascii=False).encode(),
                              "application/json; charset=utf-8", code)
        search_path = re.fullmatch(r'/api/products/(\d+)/source-search', self.path)
        if search_path:
            if self.headers.get('X-Review-Action') != 'source-search':
                return self._send(json.dumps({'ok': False, 'message': '请从结果页确认后重新图搜'}, ensure_ascii=False).encode(),
                                  'application/json; charset=utf-8', 403)
            if form.get('confirm', [''])[0] != 'search':
                return self._send(json.dumps({'ok': False, 'message': '请先确认重新识别图片并搜索货源'}, ensure_ascii=False).encode(),
                                  'application/json; charset=utf-8', 400)
            try:
                with _BATCH_LOCK:
                    pid = int(search_path[1])
                    if _queued_for_imaging(pid):
                        raise SEARCH.SourceSearchConflict('此商品已加入生图队列，请等待队列完成。')
                    result, code = SEARCH.start(pid), 202
            except LookupError:
                result, code = {'ok': False, 'message': '商品不存在'}, 404
            except SEARCH.SourceSearchConflict as exc:
                result, code = {'ok': False, 'message': str(exc)}, 409
            except ValueError:
                result, code = {'ok': False, 'message': '无法核对原商品图片或选品快照，请刷新后重试。'}, 400
            except (OSError, RuntimeError):
                result, code = {'ok': False, 'message': '无法启动图搜，请检查商品快照和服务配置后重试。'}, 502
            return self._send(json.dumps(result, ensure_ascii=False).encode(), 'application/json; charset=utf-8', code)
        m_choice = re.fullmatch(r"/api/products/(\d+)/source-choice", self.path)
        if m_choice:
            pid = int(m_choice.group(1))
            offer_url = form.get("offer_url", [""])[0]
            with _BATCH_LOCK, IQ._FLIGHT_LOCK, P.conn() as c:
                c.execute('BEGIN IMMEDIATE')
                row = c.execute("SELECT state,metrics_json,ozon_id FROM products WHERE id=?",
                                (pid,)).fetchone()
                if not row:
                    result, code = {"ok": False, "message": "产品不存在"}, 404
                elif row["state"] not in ("scored", "sourced"):
                    result, code = {"ok": False, "message": "仅尚未生图的商品可改选货源"}, 400
                elif (pid in IQ._IN_FLIGHT or _queued_for_imaging(pid)
                      or (load(row).get('source_search') or {}).get('state') == 'running'):
                    result, code = {'ok': False, 'message': '该商品正在图搜或生图，请等待完成后选择货源。'}, 409
                elif P.candidate_discarded(c, load(row), row['ozon_id']):
                    result, code = {'ok': False, 'message': '此候选已放弃，请在原选品任务恢复。'}, 409
                else:
                    m = json.loads(row["metrics_json"] or "{}")
                    sup = None
                    if m.get("run_id"):
                        try:
                            report = json.loads((SR._run_dir(m["run_id"]) / "sourcing.json")
                                                .read_text(encoding="utf-8"))
                        except (OSError, json.JSONDecodeError):
                            report = []
                        entry = next((r for r in report
                                      if str(r.get("ozonId")) == str(row["ozon_id"])), {})
                        sup = next((s for s in entry.get("suppliers") or []
                                    if s.get("url") == offer_url), None)
                    offer_id = SS._offer_id(sup or {})
                    if not offer_id:
                        result, code = {"ok": False, "message": "货源不在找货快照中"}, 400
                    else:
                        # 服务端复检选源不变量：不得仅靠前端灰显拦截
                        reasons = []
                        if SS._similarity(sup.get("similarity")) < SS.SIM_MIN:
                            reasons.append("相似度不足")
                        if SS._moq(sup.get("quantityBegin")) != 1:
                            reasons.append("非单件起订")
                        price = SS._decimal(sup.get("price"))
                        if price is None:
                            reasons.append("报价不可解析")
                        if reasons:
                            result, code = {"ok": False,
                                            "message": "货源不合格：" + "；".join(reasons)}, 400
                        else:
                            price_cny = SS._number(price)
                            try:
                                sels = json.loads((SR._run_dir(m["run_id"])
                                                   / "source-selection.json")
                                                  .read_text(encoding="utf-8"))
                            except (OSError, json.JSONDecodeError):
                                sels = []
                            sel = next((s for s in sels
                                        if str(s.get("ozonId")) == str(row["ozon_id"])), {})
                            ev = sel.get("selection_evidence") or {}
                            sku_id = sup.get('sku_id')
                            purchase = {}
                            if sel.get('status') == 'selected' and sel.get('offer_url') == offer_url:
                                if ev.get('selection_rule') == SS.SELECTION_RULE and ev.get('sku_purchase_price_cny') is not None:
                                    sku_id = sel['sku_id']
                                    price_cny = ev['sku_purchase_price_cny']
                                    purchase = {'sku_purchase_price_cny': price_cny,
                                                'display_price_cny': ev.get('offer_unit_price_cny')}
                                elif ev.get('offer_unit_price_cny') is not None:
                                    price_cny = ev['offer_unit_price_cny']
                            m.pop('source_identity', None)
                            m["sourcing"] = {
                                "price_cny": price_cny, "sold_count": sup.get("soldCount"),
                                "offer_id": offer_id, "sku_id": sku_id, **purchase,
                                "title": sup.get("title"), "image_url": sup.get("imageUrl"), "url": sup["url"],
                                "quantity_begin": sup.get("quantityBegin"), "choice_token": uuid.uuid4().hex}
                            if (m.get('source_search') or {}).get('state') == 'succeeded':
                                m['source_search']['message'] = '已选择货源，可确认后生图。'
                            c.execute("UPDATE products SET state='sourced',metrics_json=?, updated_at=? WHERE id=?",
                                      (json.dumps(m, ensure_ascii=False), P.now(), pid))
                            P._event(c, pid, row['state'], 'sourced', f"用户选定货源 {offer_id}")
                            result, code = {"ok": True, "offer_id": offer_id}, 200
            return self._send(json.dumps(result, ensure_ascii=False).encode(),
                              "application/json; charset=utf-8", code)
        m_imagine = re.fullmatch(r"/api/products/(\d+)/imagine", self.path)
        if m_imagine:
            pid = int(m_imagine.group(1))
            with _BATCH_LOCK, IQ._FLIGHT_LOCK, P.conn() as c:
                row = c.execute('SELECT ozon_id,state,metrics_json FROM products WHERE id=?', (pid,)).fetchone()
                if not row:
                    result, code = {'ok': False, 'message': '产品不存在'}, 404
                elif row['state'] not in ('sourced', 'imaging'):
                    result, code = {'ok': False, 'message': '当前状态不支持生图'}, 400
                elif pid in IQ._IN_FLIGHT or _queued_for_imaging(pid):
                    result, code = {'ok': False, 'message': '此商品正在生图或排队，请勿重复提交。'}, 409
                elif P.candidate_discarded(c, load(row), row['ozon_id']):
                    result, code = {'ok': False, 'message': '此候选已放弃，请在原选品任务恢复。'}, 409
                elif message := IQ.imaging_block(load(row)):
                    result, code = {'ok': False, 'message': message}, 409
                else:
                    threading.Thread(target=IQ.imagine_product, args=(pid,), daemon=True).start()
                    result, code = {'ok': True, 'message': '生图已启动'}, 200
            return self._send(json.dumps(result, ensure_ascii=False).encode(),
                              "application/json; charset=utf-8", code)
        if self.path == '/api/copy-suggestion':
            # 非简单请求：其他网站不能通过普通表单替运营触发模型调用。
            if self.headers.get('X-Review-Action') != 'suggest':
                return self._send(b'Forbidden', code=403)
            r = copy_suggestion(form)
            return self._send(json.dumps(r, ensure_ascii=False).encode(),
                              'application/json; charset=utf-8', r.get('status', 400) if 'error' in r else 200)
        if self.path == "/api/slot-regen":
            try:
                pid = int(form.get("pid", ["0"])[0])
                slot = int(form.get("slot", ["0"])[0])
            except ValueError:
                pid, slot = 0, 0
            extra = form.get("extra_prompt", [""])[0].strip()[:500]
            result = regen_slot(pid, slot, extra)
            return self._send(json.dumps(result, ensure_ascii=False).encode(),
                              "application/json; charset=utf-8",
                              200 if result.get("ok") else 400)
        if self.path == "/slot7":
            pid = int(form["pid"][0])
            measurements = (form.get("measurements", [""])[0].strip()
                            or _compose_measurements(form))
            err = gen_slot7(pid, measurements)
            if form.get("ajax", [""])[0]:  # 模态框 fetch：JSON 应答，页面不跳转
                payload = {"ok": not err, **({"error": err} if err else {})}
                return self._send(json.dumps(payload, ensure_ascii=False).encode(),
                                  "application/json; charset=utf-8")
            if err:
                return self._send(
                    review(pid, f'<div class="warnbox">⚠️ {ESC(err)}</div>'))
            return self._redirect(f"/review?pid={pid}")
        if self.path == "/kit9":
            pid = int(form["pid"][0])
            err = gen_slot9(pid, form.get("kit", [""])[0])
            payload = {"ok": not err, **({"error": err} if err else {})}
            return self._send(json.dumps(payload, ensure_ascii=False).encode(),
                              "application/json; charset=utf-8")
        if self.path == "/api/price":
            try:
                r = api_price(form)
            except Exception as exc:
                r = {"error": str(exc)}
            return self._send(json.dumps(r, ensure_ascii=False).encode(),
                              "application/json; charset=utf-8")
        if self.path == "/edit":
            result = api_edit(form)
            return self._send(json.dumps(result, ensure_ascii=False).encode(),
                              "application/json; charset=utf-8", 200 if result["ok"] else 400)
        if self.path != "/action":
            return self._send(b"404", code=404)
        decision = form.get("decision", [""])[0]
        if decision not in ("regenerate", "kill", "reopen"):
            return self._send("请在图审表单中保存并加入上架队列".encode(), code=400)
        reason = form.get("reason", [""])[0]
        note = form.get("note", [""])[0].strip()
        if reason == "其他":
            reason = f"其他: {note}" if note else "其他"
        try:
            pid = int(form.get("pid", ["0"])[0])
        except ValueError:
            return self._send("商品编号无效".encode(), code=400)
        if decision == 'reopen':
            try:
                LW.reopen_review(pid)
            except (LookupError, LW.ListingConflict) as exc:
                return self._send(ESC(str(exc)).encode(), code=409)
            return self._redirect(f'/review?pid={pid}')
        try:
            with P.conn() as c:
                row = c.execute("SELECT metrics_json FROM products WHERE id=?", (pid,)).fetchone()
                if not row:
                    raise ValueError("商品不存在")
                m = load(row)
                P.record_review(c, pid, "image", m.get("assets_dir") or m.get("spec_path", ""),
                                decision, reason)
        except ValueError as exc:
            return self._send(review(pid, f'<div class="warnbox">{ESC(str(exc))}</div>'), code=400)
        self._redirect(f"/review?regen={pid}" if decision == "regenerate"
                       else "/review")

    def log_message(self, *a):  # 静默
        pass


if __name__ == "__main__":
    if not DESKTOP:
        P.cmd_init()
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    print(f"审核台 http://127.0.0.1:{port}  (Ctrl+C 停止)")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
