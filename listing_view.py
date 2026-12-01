"""商品上架工作台：资料回看、本地查询、显式确认后的发布与原任务查询。"""
import json
from html import escape
from urllib.parse import quote

import listing_edit as LE
import listing_worker as LW

STATE_NAMES = {
    'discovered': '已发现', 'scored': '选品中', 'sourced': '已选货源',
    'checked': '生图排队', 'profitable': '生图排队', 'imaging': '图片处理中',
    'review_pending': '待审图', 'approved': '待上架（本地队列）',
    'listed': '已导入 Ozon', 'syncing': '同步中', 'winning': '运营中',
    'videoing': '视频处理中', 'video_pending': '待审视频', 'done': '流程已结束', 'dead': '已毙品',
}
FILTERS = {'': '全部商品', 'approved': '待上架', 'processing': '发布记录待确认',
           'failed': '导入失败', 'listed': '已导入 Ozon', 'review_pending': '待审图', 'dead': '已毙品'}



MODERATION_LABELS = {'approved': '审核已通过', 'declined': '审核拒绝', 'pending': '审核中', 'unknown': '审核状态未核实'}
SALE_LABELS = {'selling': '在售（平台读回）', 'ready': '审核通过 · 未在售', 'not_selling': '不在售', 'unknown': '在售状态未核实'}
SALE_SHORT = {'selling': '在售', 'ready': '未在售', 'not_selling': '不在售', 'unknown': '在售未核实'}
MATCH_LABELS = {'matched': '一致', 'mismatch': '不一致', 'unverifiable': '无法核对', 'unknown': '无提交快照'}


def _match_label(value):
    if value is True:
        return '一致'
    if value is False:
        return '不一致'
    return MATCH_LABELS.get(value, '无提交快照')


def _shown_sale(record):
    sale = (record.get('readback') or {}).get('sale')
    return 'unknown' if record.get('readback_error') and sale == 'selling' else sale


def _imported_status(record):
    rb = record.get('readback') or {}
    if not rb:
        return '已导入 Ozon · 在售未核实', '已有本店商品 ID；导入成功不等于在售，尚未核对平台审核、库存和可售状态。'
    moderation, sale = rb.get('moderation') or 'unknown', _shown_sale(record) or 'unknown'
    if moderation == 'approved':
        label = f'已导入 · 审核通过 · {SALE_SHORT.get(sale, "在售未核实")}'
        note = {'selling': '平台审核通过，已读回价格、库存和可售状态。',
                'ready': '平台审核通过，当前未在售。请核对库存、价格或商品可售状态。',
                'not_selling': '平台审核通过，商品归档或未成功创建。',
                'unknown': '平台审核通过。在售状态待核实，请查看读回结果。'}[sale]
    elif moderation == 'declined':
        label = '已导入 · 审核拒绝'
        codes = ', '.join(e['code'] for e in rb.get('errors') or [] if e.get('code'))
        note = ('平台审核拒绝；保留原导入任务与货号绑定，不重新建卡。'
                + (f'错误码：{codes}。' if codes else '') + '请在卖家后台核对拒因并修正。')
    elif moderation == 'pending':
        label, note = '已导入 · 审核中', '平台审核中，尚未在售；可稍后读回最新结果。'
    else:
        label, note = '已导入 · 审核未核实', '已有本店商品 ID；平台审核状态未核实，导入成功不等于在售。'
    if record.get('readback_error'):
        note += f'（本次读回未完成：{record["readback_error"]}）'
    return label, note


def _readback_section(record):
    rb = record.get('readback') or {}
    if not rb and not record.get('readback_error'):
        return ''
    rows = []
    if rb:
        rows.append(('平台审核状态', MODERATION_LABELS.get(rb.get('moderation'), '审核状态未核实')
                     + (f'（平台值 {rb["moderate_status"]}）' if rb.get('moderate_status') else '')))
        rows.append(('平台在售状态', SALE_LABELS.get(_shown_sale(record), '在售状态未核实')))
        created = rb.get('is_created')
        rows.append(('数据校验 / 创建状态', f'{rb.get("validation_status") or "—"} / '
                     + ('已创建' if created else '未创建' if created is False else '—')))
        rows.append(('平台状态名 / 更新时间', f'{rb.get("status_name") or "—"} / {rb.get("status_updated_at") or "—"}'))
        rows.append(('平台类目 / 类型 ID', f'{rb.get("description_category_id") or "—"} / {rb.get("type_id") or "—"}'
                     f' · 与提交核对：{_match_label(rb.get("category_match"))}'))
        rows.append(('平台主图', rb.get('primary_image') or '—'))
        rows.append(('平台图序 / 核对', f'{len(rb.get("images") or [])} 张 · 图序 {_match_label(rb.get("media_match"))}'
                     f' · 主图 {_match_label(rb.get("primary_match"))}'))
        rows.append(('库存（可售 / 预留）', f'{rb.get("stocks_present", "—")} / {rb.get("stocks_reserved", "—")}'
                     f' · 有库存：{"是" if rb.get("has_stock") else "否" if rb.get("has_stock") is False else "未核实"}'))
        rows.append(('价格 / 有价格', f'{rb.get("price") or "—"} {rb.get("currency_code") or ""}'
                     f' · {"是" if rb.get("has_price") else "否" if rb.get("has_price") is False else "未核实"}'))
        rows.append(('平台可售证据', ('、'.join(rb.get('availabilities') or []) or '未返回')
                     + (' · 判定可售' if rb.get('available') else '')))
        rows.append(('履约 / 归档', f'{rb.get("shipment_type") or "—"} / {"已归档" if rb.get("is_archived") else "未归档"}'))
        rows.append(('读回时间', rb.get('checked_at') or '—'))
    summary = ''.join(f'<div><dt>{escape(name)}</dt><dd>{escape(str(value))}</dd></div>' for name, value in rows)
    level_names = {'error': '严重', 'warning': '警告', 'unknown': '级别未知'}
    errors = ''.join(f'<li><strong>{escape(e.get("code") or "未知错误")}</strong>'
                     f'（{level_names.get(e.get("level"), "级别未知")}）：{escape(e.get("message") or "无说明")}</li>'
                     for e in rb.get('errors') or [])
    error_block = f'<h3>平台审核错误</h3><ul class="readback-errors">{errors}</ul>' if errors else ''
    image_links = ''.join(f'<li><a href="{escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">第 {i} 张</a></li>'
                          if url.startswith('https://') else f'<li>第 {i} 张图片地址待核对</li>'
                          for i, url in enumerate(rb.get('images') or [], 1))
    image_block = (f'<details><summary>查看平台读回图序（{len(rb.get("images") or [])} 张）</summary>'
                   f'<ol class="readback-images">{image_links}</ol></details>' if image_links else '')
    warn = (f'<p class="status-note">本次读回未完成：{escape(record["readback_error"])}（保留上次读回结果与导入绑定）</p>'
            if record.get('readback_error') else '')
    note = ('' if record.get('submitted_card') else
            '<p class="dim">无提交快照：只报告平台实际审核与在售状态，不认定媒体版本一致。</p>')
    return (f'<section class="readback" aria-label="平台审核与在售读回"><h2>平台审核与在售状态（读回）</h2>'
            f'{warn}<dl class="saved-values">{summary}</dl>{error_block}{image_block}{note}</section>')


def status(product, metrics):
    record = metrics.get('listing') or {}
    stage = record.get('stage')
    if stage == 'failed':
        return 'failed', '导入失败', record.get('error') or '发布未完成，已保存的商品资料仍保留。'
    if stage == 'batch_queued':
        return 'approved', '等待批量上架', '已加入批量任务，尚未开始上传或导入；请查看批量进度确认执行情况。'
    if stage == 'interrupted':
        return 'approved', '批量已中断（未提交）', record.get('error') or '未提交导入；请核对后重新选择并明确确认。'
    if stage in ('validating', 'uploading', 'submitting', 'submitted', 'uncertain'):
        return 'processing', '导入结果待确认', (
            '最后一次发布未取得成功回执；请核对任务记录，不要直接重复提交。'
            if stage == 'uncertain' else '仅显示最后一次执行记录，不代表发布程序当前仍在运行；刷新可重读记录。')
    if metrics.get('ozon_product_id'):
        label, note = _imported_status(record)
        return 'listed', label, note
    if product['state'] == 'listed':
        return 'listed', '本地标记已导入 · 回执缺失', '缺少本店 Ozon 商品 ID，无法据此确认平台已成功导入或在售。'
    if product['state'] == 'approved':
        return 'approved', STATE_NAMES['approved'], '尚未提交到 Ozon（无平台提交记录）。本地入队不会自动发布，需单独确认并执行发布。'
    return product['state'], STATE_NAMES.get(product['state'], '未知状态'), (
        product['death_reason'] or '已停止处理。' if product['state'] == 'dead' else '本地流程状态，不代表平台在售状态。')


def render_products(rows, query='', state='', publishable=None):
    if state == 'shop':
        return '''<main class="catalog" id="shop-records">
          <header class="catalog-heading"><div><h1>同店上架记录</h1>
            <p>核对本店在各台电脑的上架回执，或查看已导入的 Ozon 商品资料。未上传的草稿和图片保存在原电脑。</p></div>
            <a href="/products">返回本机商品</a></header>
          <div class="shop-records-toolbar"><p role="status" aria-live="polite">正在读取同店记录…</p>
            <button type="button" class="btn btn-ghost" id="shop-reload">刷新列表</button></div>
          <div class="product-table-wrap" hidden><table class="product-table shop-table" aria-label="同店上架记录">
            <thead><tr><th scope="col">货号与草稿</th><th scope="col">上架进度</th>
              <th scope="col">平台记录</th><th scope="col">任务核对</th></tr></thead><tbody></tbody>
          </table></div>
          <template><tr>
            <td><strong data-field="offer_id"></strong><p class="dim">店铺 <span data-field="shop"></span></p>
              <p class="dim">草稿编号 <span data-field="draft_id"></span></p></td>
            <td><strong data-field="state"></strong><details><summary>记录详情</summary>
              <p>提交编号 <span data-field="attempt_id"></span></p>
              <p>回执详情 <span data-field="detail"></span></p></details></td>
            <td>任务号 <span data-field="task_id"></span><p class="dim">商品 ID <span data-field="product_id"></span></p></td>
            <td class="shop-action"><button type="button" class="btn btn-ghost" data-task-action="refresh">查询原任务</button>
              <button type="button" class="btn btn-ghost" data-task-action="product" hidden>查看平台商品</button></td>
          </tr></template>
          <section class="readback" id="shop-platform-product" hidden tabindex="-1" aria-label="Ozon 商品资料">
            <h2>Ozon 商品资料</h2><dl class="saved-values"></dl>
          </section></main>'''
    query = query.strip()
    state = state if state in FILTERS else ''
    items = []
    # ponytail: 本地商品全量筛选；商品达万级时再改为 SQL 分页。
    for product in rows:
        metrics = json.loads(product['metrics_json'] or '{}')
        bucket, label, note = status(product, metrics)
        offer_id, _ = LW.offer_details(product, metrics)
        title = metrics.get('ozon_title') or metrics.get('queryCn') or product['query']
        searchable = ' '.join(str(v or '') for v in (
            product['id'], f"#{product['id']}", offer_id, title,
            metrics.get('queryCn'), product['query'], product['ozon_id'], metrics.get('ozon_product_id')))
        if query.casefold() not in searchable.casefold() or state and state != bucket:
            continue
        pid = product['id']
        record = metrics.get('listing') or {}
        if publishable is None:
            # 保守回退：与 worker 发布资格一致（无法感知进程内执行锁，父级总会传入真实集合）。
            eligible = (product['state'] == 'approved' and not metrics.get('ozon_product_id')
                        and record.get('stage') in (None, 'failed', 'interrupted'))
        else:
            eligible = pid in publishable
        if eligible:
            pick = (f'<input type="checkbox" name="batch-product" value="{pid}" '
                    f'aria-label="选择商品 #{pid}：{escape(title, quote=True)}">')
            why = ''
        else:
            reason = {'listed': '已导入 Ozon，不重复批量提交',
                      'processing': '导入结果待确认，请先核对原任务',
                      'failed': '发布失败，请在商品记录中核对后处理'}.get(bucket, f'当前状态（{label}）不可批量上架')
            pick = (f'<input type="checkbox" name="batch-product" value="{pid}" disabled '
                    f'aria-label="商品 #{pid}：{escape(title, quote=True)}，不可批量上架">')
            why = f'<div class="dim batch-why">{escape(reason)}</div>'
        cover = '<span class="dim">暂无头图</span>'
        primary = LE.slot_images(metrics, primary_only=True)
        if primary:
            path = primary[0]
            src = f'/media/{quote(path.resolve().relative_to(LE.ROOT.resolve()).as_posix())}?v={path.stat().st_mtime_ns}'
            cover = (f'<button type="button" class="cover-preview" aria-label="放大商品 #{pid} 头图" '
                     '''onclick="openLightbox([this.querySelector('img').src])">'''
                     f'<img class="product-cover" src="{src}" width="48" height="64" loading="lazy" '
                     f'alt="商品 #{pid} 头图"></button>')
        items.append(f'''<tr data-product-id="{pid}" data-batch-id="{escape(str(record.get('batch_id') or ''), quote=True)}">
          <td>{cover}</td>
          <td class="product-info"><div class="batch-pick">{pick}<a href="/product/{pid}">{escape(title)}</a></div>
            <div class="dim">商品 #{pid} · 货号 <span class="product-offer">{escape(offer_id or '待分配')}</span></div>{why}</td>
          <td class="product-status"><strong>{escape(label)}</strong><p class="dim">{escape(note)}</p></td>
          <td><time>{escape(product['updated_at'] or '—')}</time></td></tr>''')
    options = ''.join(f'<option value="{key}"{" selected" if key == state else ""}>{label}</option>'
                      for key, label in FILTERS.items())
    return f'''<main class="catalog">
      <header class="catalog-heading"><div><h1>商品与上架</h1><p>找回已保存的资料，查询本地队列与平台导入记录。</p></div>
        <a href="/products?state=shop">同店上架记录</a></header>
      <p class="status-note">入队 ≠ 导入成功 ≠ 在售。浏览与刷新只读取本地记录；只有明确确认后才上传图片并提交 Ozon，不设置库存。</p>
      <form class="product-search" action="/products" method="get">
        <label>查找商品<input type="search" name="q" value="{escape(query, quote=True)}" placeholder="标题、商品编号、货号或 Ozon ID"></label>
        <label>状态<select name="state">{options}</select></label>
        <button class="btn" type="submit">查询</button><a href="/products">重置 / 刷新全部</a>
      </form>
      <p class="dim" role="status">找到 {len(items)} 个商品。勾选需要上架的商品，点击上方「批量上架」；点击商品标题可回看资料。</p>
      <section class="batch-bar" aria-label="批量上架选择">
        <label class="batch-master"><input type="checkbox" id="batch-select-all">全选（当前筛选结果）</label>
        <button type="button" class="btn btn-ghost" id="batch-invert">反选</button>
        <button type="button" class="btn btn-ghost" id="batch-clear">清空选择</button>
        <span id="batch-count" role="status" aria-live="polite">已选 0 件</span>
        <button type="button" class="btn" id="batch-review" disabled>批量上架</button>
      </section>
      <p id="batch-empty" class="dim" hidden>当前筛选结果没有可批量上架的商品（需待上架且无待确认导入记录）。</p>
      <section id="batch-confirm" class="batch-confirm" hidden aria-label="批量上架确认">
        <h2>确认批量上架</h2>
        <p id="batch-shop" hidden></p>
        <p class="status-note">将按清单顺序使用已保存的资料与图片提交到 Ozon。导入成功后仍需核对在售状态。失败或待确认的商品会跳过并继续下一件。</p>
        <ol id="batch-confirm-list" class="batch-confirm-list"></ol>
        <label class="publish-consent" id="batch-consent-label" hidden><input type="checkbox" id="batch-consent">我已核对清单中的货号、店铺、商品资料与售价，确认上传图片并批量提交到 Ozon。</label>
        <div class="publish-buttons"><button type="button" class="btn" id="batch-submit" disabled hidden>确认并开始上架</button>
        <button type="button" class="btn btn-ghost" id="batch-cancel" disabled>取消</button></div>
        <p id="batch-confirm-note" role="status" aria-live="polite"></p>
      </section>
      <section id="batch-progress-panel" class="batch-panel" hidden aria-label="批量上架进度" tabindex="-1">
        <h2>批量上架进度</h2>
        <p id="batch-live" role="status" aria-live="polite" class="dim"></p>
        <progress id="batch-progress" value="0" max="1" aria-label="批量上架处理进度"></progress>
        <p id="batch-progress-text" class="dim"></p>
        <p id="batch-counts" class="batch-counts"></p>
        <p id="batch-current" class="dim"></p>
        <div class="publish-buttons"><button type="button" class="btn btn-ghost" id="batch-reload" hidden>重新读取进度</button></div>
        <ol id="batch-results" class="batch-results"></ol>
        <p class="dim">处理完成表示所选商品均已处理，不等于全部导入成功；请核对失败与待确认项。</p>
      </section>
      <div class="product-table-wrap"><table class="product-table"><caption>商品状态查询结果</caption>
        <thead><tr><th scope="col" class="product-cover-col">头图</th><th scope="col">商品 / 已保存资料</th><th scope="col">当前进度</th><th scope="col">最后更新</th></tr></thead>
        <tbody>{''.join(items) or '<tr><td colspan="4">没有匹配的商品。可清除查询条件，或前往图审填写商品资料。</td></tr>'}</tbody>
      </table></div></main>'''


def render_saved(product, metrics, spec, definitions, images, publication):
    bucket, label, note = status(product, metrics)
    edits = spec.get('listing_edits') or {}
    title = edits.get('ozon_title') or metrics.get('ozon_title') or product['query']
    record = metrics.get('listing') or {}
    offer_id = publication.get('offer_id')
    offer_shop = publication.get('offer_shop')
    shop_display = offer_shop or ('待核对' if offer_id else '待绑定')
    phases = {'batch_queued': '等待批量队列处理', 'validating': '核对上架资料', 'uploading': '上传图片', 'submitting': '提交导入请求',
              'submitted': '等待平台导入结果', 'imported': '平台返回导入成功',
              'failed': '发布失败', 'uncertain': '结果待核对'}
    fields = [
        ('本地商品编号', f"#{product['id']}"), ('本店货号', offer_id or '待分配'), ('绑定店铺', shop_display),
        ('本地流程状态', STATE_NAMES.get(product['state'], product['state'])),
        ('本店 Ozon 商品 ID', metrics.get('ozon_product_id') or '尚无成功回执'),
        ('来源参考商品 ID（非本店）', product['ozon_id'] or '—'),
        ('平台在售状态', SALE_LABELS.get(_shown_sale(record), '在售状态未核实')),
        ('资料保存时间', edits.get('edited_at') or '尚未保存'),
        ('发布最后阶段', phases.get(record.get('stage'), '没有执行记录')),
        ('导入任务号', record.get('task_id') or '尚无'),
        ('发布记录时间', record.get('updated_at') or '尚无'),
    ]
    if record:
        fields.extend([
            ('发布记录货号', record.get('offer_id') or '未记录'),
            ('发布记录店铺', record.get('offer_shop') or '待核对'),
        ])
    if edits:
        dims, price = edits.get('dimensions_cm') or {}, edits.get('pricing') or {}
        fields.extend([
            ('商品标题（已保存）', edits.get('ozon_title') or '—'),
            ('商品简介（已保存）', edits.get('description_ru') or '已留空'),
            ('含包装毛重（g）', edits.get('weight_g')),
            ('包装长 × 宽 × 高（cm）', ' × '.join(str(dims.get(k) or '—') for k in ('length', 'width', 'height'))),
            ('售价（CNY）', price.get('price_cny')), ('划线价（CNY）', price.get('old_price_cny') or '未填写'),
        ])
    summary = ''.join(f'<div><dt>{escape(name)}</dt><dd>{escape(str(value if value is not None else "—"))}</dd></div>'
                      for name, value in fields)
    retired = ''.join(
        f'<li>货号 {escape(entry["offer_id"])} · 店铺 {escape(entry.get("offer_shop") or "待核对")} '
        f'· 作废时间 <time>{escape(entry.get("retired_at") or "未记录")}</time></li>'
        for entry in metrics.get('offer_history') or []
    )
    history = f'<details><summary>货号作废记录</summary><ul>{retired}</ul></details>' if retired else ''
    prior_tasks = ''.join(f'<li>任务 {escape(str(entry.get("task_id") or "无任务号"))} · '
                          f'{escape(entry.get("error") or phases.get(entry.get("stage"), "已结束"))}</li>'
                          for entry in record.get('attempt_history') or [])
    if prior_tasks:
        history += f'<details><summary>历史导入尝试</summary><ul>{prior_tasks}</ul></details>'
    by_id = {a['id']: a for a in definitions}
    attributes = []
    for attr in edits.get('attributes') or []:
        ident = attr['id']
        definition = by_id.get(ident) or {}
        name = definition.get('name_cn') or definition.get('name') or f'属性 {ident}'
        values = attr.get('values') or []
        text = '\n'.join(str(v.get('value') or v.get('dictionary_value_id') or '') for v in values)
        if ident == 11254:
            shown = f'<details><summary>查看已保存富内容 JSON</summary><pre>{escape(text)}</pre></details>'
        else:
            shown = f'<span class="saved-text">{escape(text)}</span>'
        dictionary = ', '.join(str(v['dictionary_value_id']) for v in values if v.get('dictionary_value_id'))
        attributes.append(f'<tr><th scope="row">{escape(name)} <small>#{ident}</small></th><td>{shown}'
                          + (f'<div class="dim">Ozon 字典 ID：{escape(dictionary)}</div>' if dictionary else '') + '</td></tr>')
    image_html = ''.join(f'<a href="{escape(url, quote=True)}" target="_blank" rel="noopener"><img src="{escape(url, quote=True)}" alt="本商品第 {i} 张图" loading="lazy"></a>'
                         for i, url in enumerate(images, 1))
    saved_notice = ('<p>以下为保存并入队的最终值，只读回看，不会重新生成或覆盖。</p>' if edits else
                    '<p class="status-note">未能读到人工保存资料。若曾保存，请核对本地资料文件；当前流程状态仍保留。</p>')
    edit_link = f'<a class="btn" href="/review?pid={product["id"]}">继续编辑待审资料</a>' if product['state'] == 'review_pending' else ''
    eligible = publication['can_publish'] and bool(edits)
    prepared = bool(offer_id and offer_shop and not publication.get('needs_offer'))
    recovering = bool(publication.get('can_recover_claim') and edits)
    prepare, publish = recovering or eligible and not prepared, eligible and prepared
    refresh, reassign = publication['can_refresh'], publication.get('can_reassign')
    active = publication['active']
    disabled = ' disabled' if active else ''
    price = (edits.get('pricing') or {}).get('price_cny', '—')
    if active:
        action_note = '正在执行。可关闭当前窗口，稍后回到商品记录查看。'
    elif recovering:
        action_note = '先核对本次提交权。若共享记录仍是原预留或原拒收，可重新确认提交。'
    elif refresh:
        action_note = ('按原任务与本店商品 ID 读回平台审核、资料与在售状态，不重新提交。'
                       if record.get('stage') == 'imported' else '按原导入任务查询平台回执。')
    elif reassign:
        action_note = '当前货号已被占用。可确认作废并重新分配，旧号将保留在货号历史中。'
    elif prepare:
        action_note = ('先接回原货号并核对绑定店铺，再确认提交。' if offer_id
                       else '先准备货号并核对绑定店铺，再确认提交。')
    elif publish:
        action_note = '确认后将上传图片并提交到 Ozon。导入成功后仍需核对在售状态。'
    elif bucket == 'processing':
        action_note = '若提交中断且没有任务号，请先到卖家后台按本店货号核对。'
    else:
        action_note = ''
    refresh_label = '读回审核与在售状态（不重新提交）' if record.get('stage') == 'imported' else '查询导入结果（不重新提交）'
    retry_attempt = publication.get('retry_attempt_id')
    retry_notice = (f'原提交 <code id="retry-attempt-id">{escape(retry_attempt)}</code> 已明确拒收，本次重新提交。'
                    if retry_attempt else '')
    readback_section = _readback_section(record)
    query_note = (f'<p class="status-note" role="status">{escape(record["query_error"])}</p>'
                  if record.get('query_error') else '')
    actions = f'''<section id="listing-actions" class="listing-actions" data-pid="{product['id']}"
      data-active="{int(active)}" data-offer-id="{escape(offer_id or '')}" data-task-id="{publication.get('task_id') or ''}">
      <h2>提交 Ozon</h2>
      <p>货号 <strong>{escape(offer_id or '待分配')}</strong> · 绑定店铺 <strong>{escape(shop_display)}</strong> · 售价 <strong>¥{escape(str(price))}</strong> · 图片 {len(images)} 张。</p>
      <label class="publish-consent"{'' if publish else ' hidden'}><input id="publish-consent" type="checkbox" name="publish-consent">{retry_notice}我已核对货号、店铺、商品资料和售价，确认上传图片并提交到 Ozon。</label>
      <div class="publish-buttons">
        <button type="button" class="btn" id="prepare-listing"{'' if prepare else ' hidden'}{disabled}>{'核对提交权' if recovering else '准备上架'}</button>
        <button type="button" class="btn" id="publish-product" disabled{'' if publish else ' hidden'}>确认并提交 Ozon</button>
        <button type="button" class="btn btn-ghost" id="refresh-import"{'' if refresh else ' hidden'}{disabled}>{refresh_label}</button>
        <button type="button" class="btn btn-ghost" id="reassign-offer"{'' if reassign else ' hidden'}{disabled}>作废并重新分配</button>
      </div>
      <p id="publication-note" role="status" aria-live="polite">{escape(action_note)}</p>
      {query_note}
    </section>'''
    return f'''<main class="catalog product-record">
      <nav aria-label="商品记录导航"><a href="/products">全部商品与上架记录</a> · <a href="/products?state=approved">待上架队列</a> · <a href="/product/{product['id']}">刷新本条记录</a></nav>
      <header><h1>{escape(title)}</h1><p class="product-state"><strong>{escape(label)}</strong></p></header>
      <p class="status-note">{escape(note)}</p>
      <p class="dim">打开页面只读取本地记录；发布或查询平台任务须单独操作。<a href="https://seller.ozon.ru/" target="_blank" rel="noopener">前往卖家后台核对实际在售</a></p>
      {actions}{edit_link}{readback_section}<h2>商品资料与发布证据</h2>{saved_notice}<dl class="saved-values">{summary}</dl>{history}
      <h2>已保存的类目属性</h2><div class="product-table-wrap"><table class="product-table saved-attributes"><tbody>{''.join(attributes) or '<tr><td>尚无已保存的类目属性。</td></tr>'}</tbody></table></div>
      <details><summary>本地保存位置</summary><p class="saved-text">{escape(str(metrics.get('spec_path') or '没有资料路径'))} → listing_edits</p><p class="dim">商品状态保存在本地数据库中；此处不显示或修改凭据。</p></details>
      <details><summary>查看本商品图片（{len(images)}）</summary><div class="saved-images">{image_html or '尚无本地商品图片。'}</div></details>
    </main>'''


JS = r"""
(() => {
  const box=document.getElementById('listing-actions');
  if(!box) return;
  const pid=box.dataset.pid, offerId=box.dataset.offerId;
  const retryAttemptId=document.getElementById('retry-attempt-id')?.textContent || '';
  const prepare=document.getElementById('prepare-listing'), publish=document.getElementById('publish-product');
  const consent=document.getElementById('publish-consent'), refresh=document.getElementById('refresh-import');
  const reassign=document.getElementById('reassign-offer'), note=document.getElementById('publication-note');
  let busy=box.dataset.active==='1';
  const phases={batch_queued:'等待批量队列处理',validating:'核对已保存资料',uploading:'上传图片到 OSS',submitting:'提交 Ozon 导入请求',
    submitted:'等待 Ozon 导入结果',uncertain:'导入结果待确认',imported:'已导入 Ozon，在售未核实',failed:'发布失败'};
  function lock(){
    busy=true;
    for(const control of [prepare,publish,refresh,reassign,consent]) control.disabled=true;
  }
  consent.onchange=()=>{publish.disabled=busy || !offerId || !consent.checked;};
  async function poll(){
    try{
      const response=await fetch('/api/products/'+pid+'/listing',{cache:'no-store'});
      const data=await response.json(); if(!response.ok || !data.ok) throw Error(data.error || '无法读取记录');
      if(data.active){
        note.textContent=(phases[data.stage] || '执行中')+(data.task_id?' · 导入任务 '+data.task_id:'')+'；请勿重复提交。';
        setTimeout(poll,1500);
      }else location.reload();
    }catch{note.textContent='暂时无法读取发布进度，请刷新本条记录后再查看；不要重复提交。';}
  }
  async function act(path, fields, message){
    if(busy) return;
    lock();
    note.textContent=message;
    const recheck=path==='publish'?'请先刷新本条记录核对，勿重复提交。':'请先刷新本条记录核对结果。';
    try{
      const response=await fetch('/api/products/'+pid+'/'+path,{
        method:'POST',headers:{'X-Review-Action':'publish'},body:new URLSearchParams(fields)});
      const data=await response.json().catch(()=>null);
      if(!response.ok || !data?.ok){
        note.textContent=(data?.error || '请求结果未确认')+'。'+recheck;
        return;
      }
      if(path==='publish' || path==='listing-refresh') await poll();
      else location.reload();
    }catch{note.textContent='请求结果未确认。'+recheck;}
  }
  prepare.onclick=()=>act('listing-prepare',{confirm:'prepare'},'正在准备货号…');
  publish.onclick=()=>{
    if(offerId && consent.checked) act('publish', {confirm:'publish', offer_id:offerId, retry_attempt_id:retryAttemptId},
      '已确认，正在启动发布…');
  };
  refresh.onclick=()=>act('listing-refresh',{task_id:box.dataset.taskId},'正在查询原导入任务…');
  reassign.onclick=async()=>{
    if(!busy && await ozonConfirm('作废货号 '+offerId+' 并为本商品分配新号？')){
      act('listing-reassign',{confirm:'reassign',offer_id:offerId},'正在作废并分配新货号…');
    }
  };
  if(busy){lock();poll();}
})();
"""


CATALOG_CSS = r"""
.catalog-heading,.shop-records-toolbar{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.catalog-heading>a,.shop-table summary{font-size:14px}
.shop-records-toolbar{margin-top:24px}
.shop-records-toolbar [role=status]{font-size:14px;color:var(--dim)}
.shop-table details{margin-top:6px}.shop-table summary{cursor:pointer;color:var(--accent)}
.shop-table .btn,.shop-records-toolbar .btn{min-height:36px;padding:6px 12px;font-size:13px}
.catalog .shop-table th:first-child{width:32%}.catalog .shop-table th:last-child{width:18%}
.shop-table [data-field]{font-variant-numeric:tabular-nums}
@media(max-width:660px){.catalog .shop-table td.shop-action::before{content:none}}
/* ---- 批量上架（列表页扩展，复用深色工作台变量） ---- */
.catalog .batch-bar{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:16px 0;padding:12px 14px;background:var(--card);border:1px solid var(--border);border-radius:12px}
.catalog .batch-bar .btn{min-height:36px;padding:6px 14px;font-size:13px}
.catalog .batch-master{display:flex;align-items:center;gap:8px;font-size:13.5px;cursor:pointer}
.catalog input[type=checkbox]{width:18px;height:18px;accent-color:var(--accent);color-scheme:dark;cursor:pointer;flex:0 0 auto}
.catalog input[type=checkbox]:disabled{cursor:not-allowed;opacity:.5}
.catalog #batch-count{font-size:13.5px;font-variant-numeric:tabular-nums;color:var(--text);margin-left:auto}
.catalog #batch-empty{margin:0 0 12px}
.catalog th.product-cover-col{width:72px}
.catalog .cover-preview{display:block;padding:0;border:0;border-radius:6px;background:transparent;cursor:zoom-in}
.catalog .product-cover{display:block;object-fit:contain;border-radius:6px;background:var(--card2)}
.catalog .batch-pick{display:flex;align-items:flex-start;gap:9px}
.catalog .batch-pick input{margin-top:3px}
.catalog .batch-pick a{overflow-wrap:anywhere}
.catalog .batch-why{color:var(--yellow);margin-top:3px}
.catalog .product-table tr.batch-selected td{background:rgba(79,140,255,.09)}
.catalog .batch-confirm,.catalog .batch-panel{margin:16px 0;padding:16px 18px;background:var(--card);border:1px solid var(--border);border-radius:12px}
.catalog .batch-confirm h2,.catalog .batch-panel h2{margin:0 0 10px;font-size:16px}
.catalog .batch-confirm-list,.catalog .batch-results{margin:10px 0;max-height:240px;overflow:auto;font-size:13px;line-height:1.7}
.catalog .batch-confirm-list{padding-left:22px}
.catalog .batch-confirm-list li{padding:3px 0;overflow-wrap:anywhere}
.catalog .batch-results{list-style:none;padding-left:0}
.catalog .batch-results li{border-bottom:1px solid var(--border);padding:7px 0;overflow-wrap:anywhere}
.catalog .batch-results a{font-weight:600}
.catalog .br-stage{color:var(--dim)}
.catalog .br-err{color:var(--red)}
.catalog .br-warn{color:var(--yellow)}
.catalog .br-link{margin-left:8px;font-weight:400;font-size:12.5px}
.catalog .batch-panel progress{width:100%;height:12px;margin:8px 0;appearance:none;-webkit-appearance:none;border:0;border-radius:6px;overflow:hidden;background:var(--card2)}
.catalog .batch-panel progress::-webkit-progress-bar{background:var(--card2);border-radius:6px}
.catalog .batch-panel progress::-webkit-progress-value{background:var(--accent);border-radius:6px}
.catalog .batch-panel progress::-moz-progress-bar{background:var(--accent);border-radius:6px}
.catalog #batch-progress-text{font-variant-numeric:tabular-nums;margin:4px 0}
.catalog .batch-counts{display:flex;gap:14px;flex-wrap:wrap;font-size:13px;margin:8px 0;font-variant-numeric:tabular-nums}
.catalog .bc-ok{color:var(--green)}.catalog .bc-bad{color:var(--red)}.catalog .bc-warn{color:var(--yellow)}.catalog .bc-dim{color:var(--dim)}
.catalog #batch-current{margin:6px 0}
.catalog #batch-live{margin:6px 0}
.catalog .batch-panel .publish-buttons{margin:10px 0}
.catalog .batch-confirm .publish-consent{display:flex;align-items:flex-start;gap:9px;margin:12px 0;font-size:14px;max-width:75ch}
.catalog .batch-confirm .publish-consent input{margin-top:4px}
.catalog .batch-confirm .publish-buttons{display:flex;gap:10px;flex-wrap:wrap}
.catalog .batch-confirm [role=status]{margin-top:10px;font-size:13px;overflow-wrap:anywhere}
.catalog [hidden]{display:none}
@media (prefers-reduced-motion: no-preference){.catalog .product-table tr td{transition:background-color .15s ease-out}}
@media(max-width:660px){.catalog .batch-bar{gap:8px;padding:10px}.catalog #batch-count{margin-left:0;flex-basis:100%;order:5}.catalog .batch-bar .btn{flex:1 1 auto}.catalog .batch-confirm,.catalog .batch-panel{padding:12px}.catalog .batch-confirm-list,.catalog .batch-results{max-height:200px}}
"""


CATALOG_JS = r"""
(() => {
  const panel = document.getElementById('shop-records');
  if (!panel) return;
  const endpoint = '/api/shop-offer-records';
  const status = panel.querySelector('[role=status]');
  const reload = panel.querySelector('#shop-reload');
  const tableWrap = panel.querySelector('.product-table-wrap');
  const body = panel.querySelector('tbody');
  const rowTemplate = panel.querySelector('template');
  const productPanel = panel.querySelector('#shop-platform-product');
  const states = {reserved:'已预留货号', submitting:'提交结果待核对', submitted:'已提交，等待回执',
    uncertain:'结果待核对', imported:'已导入 Ozon', failed:'导入失败'};

  function renderRow(record) {
    const row = rowTemplate.content.firstElementChild.cloneNode(true);
    for (const field of row.querySelectorAll('[data-field]')) {
      const name = field.dataset.field;
      let value = record[name];
      if (name === 'state') value = Object.hasOwn(states, value) ? states[value] : '状态待核对';
      if (name === 'detail' && value != null && typeof value !== 'string') value = JSON.stringify(value);
      field.textContent = value ?? '—';
    }
    const action = row.querySelector('.shop-action');
    if (record.task_id && record.draft_id) {
      action.querySelector('[data-task-action="refresh"]').onclick = () => load(record);
      const product = action.querySelector('[data-task-action="product"]');
      product.hidden = record.state !== 'imported' || !record.product_id;
      product.onclick = () => load(record, 'product');
    } else {
      action.textContent = record.state === 'reserved' ? '等待确认提交' : '待核对（无任务号）';
    }
    if (Number.isSafeInteger(record.local_pid) && record.local_pid > 0) {
      const local = document.createElement('a');
      local.href = '/product/' + record.local_pid;
      local.textContent = '打开本机资料';
      if (record.state === 'reserved') action.replaceChildren(local);
      else action.append(' ', local);
    }
    return row;
  }

  function showProduct(product) {
    const moderation = {approved:'已通过', declined:'拒绝', pending:'审核中'};
    const sale = {selling:'在售', ready:'未在售', not_selling:'不在售'};
    const fields = [['商品标题', product.name], ['本店货号', product.offer_id], ['本店商品 ID', product.product_id],
      ['平台审核', moderation[product.moderation]], ['在售状态', sale[product.sale]],
      ['平台价格', product.price && [product.price, product.currency_code].filter(Boolean).join(' ')],
      ['归档', product.is_archived ? '已归档' : '未归档']];
    const list = productPanel.querySelector('dl');
    list.replaceChildren(...fields.map(([label, value]) => {
      const row = document.createElement('div');
      const name = document.createElement('dt'), data = document.createElement('dd');
      name.textContent = label;
      data.textContent = value || '—';
      row.append(name, data);
      return row;
    }));
    productPanel.hidden = false;
    productPanel.focus();
  }

  async function load(record = null, action = 'refresh') {
    if (reload.disabled) return;
    const controls = panel.querySelectorAll('button');
    for (const button of controls) button.disabled = true;
    productPanel.hidden = true;
    let querying = !!record;
    try {
      if (record) {
        const readingProduct = action === 'product';
        status.textContent = readingProduct ? '正在读取 Ozon 商品资料…' : '正在查询任务 ' + record.task_id + '…';
        const fields = {draft_id:record.draft_id, task_id:record.task_id};
        if (record.attempt_id) fields.attempt_id = record.attempt_id;
        const reply = await fetch(endpoint + '/' + action, {method:'POST',
          headers:{'X-Review-Action':'publish'}, body:new URLSearchParams(fields)});
        const payload = await reply.json();
        if (!reply.ok) {
          status.textContent = payload.error || '查询未完成，请检查店铺连接后重试。';
          return;
        }
        if (readingProduct) {
          showProduct(payload.product);
          status.textContent = '已读取货号 ' + record.offer_id + ' 的 Ozon 商品资料。';
          return;
        }
        querying = false;
      }
      status.textContent = '正在读取同店记录…';
      const result = await fetch(endpoint, {cache:'no-store'});
      const data = await result.json();
      if (!result.ok || !Array.isArray(data.records)) throw Error();
      const rows = document.createDocumentFragment();
      for (const item of data.records) rows.append(renderRow(item));
      body.replaceChildren(rows);
      tableWrap.hidden = !data.records.length;
      const count = data.records.length ? '共 ' + data.records.length + ' 条上架记录' : '这家店铺暂无共享上架记录。';
      status.textContent = record ? '已查询任务 ' + record.task_id + '。' + count : count;
    } catch {
      if (querying) {
        status.textContent = action === 'product' ? '无法读取 Ozon 商品资料。请检查店铺连接后重试。'
          : '未能查询任务 ' + record.task_id + '。请检查店铺连接后重试。';
      } else {
        tableWrap.hidden = true;
        status.textContent = '无法读取同店记录。请检查店铺连接后刷新列表。';
      }
    } finally {
      for (const button of controls) button.disabled = false;
    }
  }
  reload.onclick = () => load();
  load();
})();

(() => {
  const master=document.getElementById('batch-select-all');
  if(!master) return;
  const $=id=>document.getElementById(id);
  const invert=$('batch-invert'),clear=$('batch-clear'),count=$('batch-count'),review=$('batch-review'),emptyNote=$('batch-empty');
  const confirmBox=$('batch-confirm'),confirmList=$('batch-confirm-list'),confirmShop=$('batch-shop'),
        consent=$('batch-consent'),consentLabel=$('batch-consent-label'),submit=$('batch-submit'),
        cancel=$('batch-cancel'),confirmNote=$('batch-confirm-note');
  const panel=$('batch-progress-panel'),live=$('batch-live'),progress=$('batch-progress'),
        progressText=$('batch-progress-text'),counts=$('batch-counts'),current=$('batch-current'),
        reload=$('batch-reload'),results=$('batch-results');
  const rows=[...document.querySelectorAll('.product-table tbody tr[data-product-id]')];
  const rowMap=new Map(rows.map(tr=>[tr.dataset.productId,tr]));
  const boxes=rows.map(tr=>tr.querySelector('input[name=batch-product]')).filter(Boolean);
  for(const b of boxes) b.dataset.eligible=b.disabled?'0':'1';
  const eligibleBoxes=()=>boxes.filter(b=>b.dataset.eligible==='1');
  const titleOf=pid=>{const tr=rowMap.get(String(pid));const a=tr&&tr.querySelector('a');return a?a.textContent.trim():('商品 #'+pid);};
  const STAGES={batch_queued:'等待处理',validating:'核对上架资料',uploading:'上传图片',submitting:'提交导入请求',
    submitted:'等待平台导入结果',imported:'已导入 Ozon（在售未核实）',failed:'发布失败',uncertain:'结果待确认',interrupted:'已中断（无最终结果）'};
  let selected=[],busy=true,batchId=null,pollTimer=null,snapshot=[],unresolved=false,submittedAfter=null;

  function refresh(){
    const elig=eligibleBoxes();
    for(const b of boxes){b.disabled=busy||b.dataset.eligible!=='1';b.checked=selected.includes(b.value);
      const tr=rowMap.get(b.value);if(tr)tr.classList.toggle('batch-selected',b.checked);}
    const selElig=elig.filter(b=>selected.includes(b.value)).length;
    master.disabled=busy||elig.length===0;
    master.checked=elig.length>0&&selElig===elig.length;
    master.indeterminate=selElig>0&&selElig<elig.length;
    invert.disabled=busy||elig.length===0;
    clear.disabled=busy||selected.length===0;
    review.disabled=busy||selected.length===0;
    cancel.disabled=busy;
    count.textContent='已选 '+selected.length+' 件';
    emptyNote.hidden=elig.length>0;
  }
  function closeConfirm(){confirmBox.hidden=true;snapshot=[];}
  function selectionChanged(){refresh();if(!confirmBox.hidden)closeConfirm();}

  for(const b of boxes)b.addEventListener('change',()=>{
    if(busy){b.checked=selected.includes(b.value);return;}
    if(b.checked){if(!selected.includes(b.value))selected.push(b.value);}
    else selected=selected.filter(p=>p!==b.value);
    selectionChanged();
  });
  master.addEventListener('change',()=>{
    if(busy)return;
    const elig=eligibleBoxes();
    if(master.checked){for(const b of elig)if(!selected.includes(b.value))selected.push(b.value);}
    else{const ids=new Set(elig.map(b=>b.value));selected=selected.filter(p=>!ids.has(p));}
    selectionChanged();
  });
  invert.onclick=()=>{if(busy)return;
    for(const b of eligibleBoxes()){if(selected.includes(b.value))selected=selected.filter(p=>p!==b.value);else selected.push(b.value);}
    selectionChanged();};
  clear.onclick=()=>{if(busy)return;selected=[];selectionChanged();};

  review.onclick=async()=>{
    if(busy||selected.length===0)return;
    const requested=selected.slice();
    busy=true;refresh();snapshot=[];
    confirmList.textContent='';confirmShop.hidden=true;
    consent.checked=false;consent.disabled=true;consentLabel.hidden=true;
    submit.disabled=true;submit.hidden=true;confirmBox.hidden=false;
    confirmNote.textContent='正在准备货号…';
    const body=new URLSearchParams({confirm:'prepare'});
    for(const pid of requested)body.append('pid',pid);
    try{
      const r=await fetch('/api/listing-batches/prepare',{method:'POST',headers:{'X-Review-Action':'publish'},body});
      const data=await r.json();
      if(!r.ok||!data.ok){
        confirmNote.textContent=(data.error||'无法准备货号')+'。请核对后重新准备。';
        return;
      }
      const items=data.items;
      if(!data.shop||!Array.isArray(items)||items.length!==requested.length||
          items.some((it,i)=>String(it.pid)!==requested[i]||!it.offer_id)) throw Error();
      for(const {pid,offer_id,retry_attempt_id} of items){
        const li=document.createElement('li');
        li.textContent='商品 #'+pid+' · 货号 '+offer_id+' — '+titleOf(pid);
        if(retry_attempt_id) li.textContent+=' · 原提交 '+retry_attempt_id+' 已明确拒收，本次重新提交';
        confirmList.appendChild(li);
        rowMap.get(String(pid)).querySelector('.product-offer').textContent=offer_id;
      }
      snapshot=items;
      confirmShop.textContent='绑定店铺 '+data.shop;confirmShop.hidden=false;
      consentLabel.hidden=false;consent.disabled=false;submit.hidden=false;
      submit.textContent='确认并开始上架（'+snapshot.length+'）';
      confirmNote.textContent='';
    }catch{confirmNote.textContent='无法确认准备结果，请重新准备货号。';}
    finally{
      busy=false;refresh();
      if(snapshot.length)consent.focus();else review.focus();
    }
  };
  consent.onchange=()=>{submit.disabled=busy||!consent.checked||snapshot.length===0;};
  cancel.onclick=()=>{if(!busy){closeConfirm();review.focus();}};

  function stageNote(stage){
    return {imported:'已有本店商品 ID；导入成功不等于在售。',failed:'发布失败，已保存的商品资料仍保留。',
      uncertain:'最后一次发布未取得成功回执；请核对原任务，不要重复提交。',interrupted:'批量已中断，未获得最终结果。'}[stage]
      ||'仅显示最后一次执行记录，不代表当前仍在运行。';
  }
  function reasonFor(stage){
    if(stage==='imported')return '已导入 Ozon，不重复批量提交';
    if(stage==='failed')return '发布失败，请在商品记录中核对后处理';
    if(stage==='interrupted')return '已中断，请核对后再决定是否重新上架';
    return '导入结果待确认，请先核对原任务';
  }
  function applyResults(batch){
    for(const it of batch.items||[]){
      const tr=rowMap.get(String(it.pid));if(!tr||tr.dataset.batchId!==batch.batch_id)continue;
      const b=tr.querySelector('input[name=batch-product]');const can=!!it.can_publish;
      if(b){b.dataset.eligible=can?'1':'0';if(!can)selected=selected.filter(p=>p!==String(it.pid));}
      const cell=tr.querySelector('.product-status');
      if(cell){const strong=cell.querySelector('strong'),note=cell.querySelector('p.dim');
        if(strong)strong.textContent=STAGES[it.stage]||it.stage||strong.textContent;
        if(note)note.textContent=it.error||stageNote(it.stage);
      }
      const info=tr.querySelector('.product-info');let why=info.querySelector('.batch-why');
      if(!can){if(!why){why=document.createElement('div');why.className='dim batch-why';info.appendChild(why);}why.textContent=reasonFor(it.stage);}
      else if(why)why.remove();
    }
    refresh();
  }
  function renderResults(batch){
    results.textContent='';
    for(const it of batch.items||[]){
      const li=document.createElement('li');
      const a=document.createElement('a');a.href='/product/'+it.pid;a.textContent='商品 #'+it.pid+' '+(it.title||'');li.appendChild(a);
      const stage=document.createElement('span');stage.className='br-stage';
      stage.textContent=' · 货号 '+(it.offer_id||'未记录')+' — '+(STAGES[it.stage]||it.stage||'');li.appendChild(stage);
      if(it.stage==='imported'&&it.product_id){const s=document.createElement('span');s.className='dim';s.textContent='（本店商品 ID '+it.product_id+'，在售未核实）';li.appendChild(s);}
      if(it.moderation){const m=document.createElement('span');m.className=it.moderation==='declined'?'br-err':'br-stage';m.textContent=' · 审核'+({approved:'已通过',declined:'拒绝',pending:'中',unknown:'未核实'}[it.moderation]||it.moderation)+(it.sale==='selling'?'·在售':it.sale==='ready'?'·未在售':it.sale==='not_selling'?'·不在售':'');li.appendChild(m);}
      if(it.stage==='failed'&&it.error){const s=document.createElement('span');s.className='br-err';s.textContent='：'+it.error;li.appendChild(s);}
      if(it.stage==='uncertain'){const s=document.createElement('span');s.className='br-warn';
        s.textContent='：未取得成功回执'+(it.task_id?'（任务 '+it.task_id+'）':'')+'，请核对原任务，勿重复提交。';li.appendChild(s);
        const rl=document.createElement('a');rl.href='/product/'+it.pid+'#listing-actions';rl.textContent='核对原任务';rl.className='br-link';li.appendChild(rl);}
      if(it.stage==='interrupted'){const s=document.createElement('span');s.className='br-warn';s.textContent='：已中断，未获得最终结果，请核对后再决定是否重新上架。';li.appendChild(s);}
      results.appendChild(li);
    }
  }
  function renderBatch(batch){
    const total=batch.total||0,done=batch.completed||0,pct=total>0?Math.round(done*100/total):0;
    progress.max=Math.max(total,1);progress.value=done;
    progressText.textContent='已处理 '+done+' / '+total+'（'+pct+'%）';
    counts.textContent='';
    for(const [label,n,cls] of [['导入成功',batch.imported,'ok'],['失败',batch.failed,'bad'],['待确认',batch.uncertain,'warn'],['中断',batch.interrupted,'dim']]){
      const s=document.createElement('span');s.className='bc-'+cls;s.textContent=label+' '+(n||0);counts.appendChild(s);}
    const items=batch.items||[];const cur=items.find(i=>i.active)||items[done];
    current.textContent=batch.active?(cur?('正在处理：商品 #'+cur.pid+' '+(cur.title||'')+' — '+(STAGES[cur.stage]||cur.stage)):'正在处理…'):'';
    live.textContent=batch.active?('批量上架进行中：已处理 '+done+'/'+total+'（'+pct+'%）')
      :('批量上架已结束：已处理 '+done+'/'+total+'。处理完成不等于全部导入成功。');
    renderResults(batch);reload.hidden=true;
  }
  function schedulePoll(){clearTimeout(pollTimer);pollTimer=setTimeout(poll,1300);}
  function showReload(msg){reload.hidden=false;live.textContent=msg;}
  async function poll(){
    if(!batchId)return;
    let batch=null;
    try{const r=await fetch('/api/listing-batches/'+batchId,{cache:'no-store'});const d=await r.json();
      if(!r.ok||!d.ok)throw 0;batch=d.batch;}
    catch{showReload('暂时无法读取批量进度。请点击「重新读取进度」恢复查看；不会重新提交。');return;}
    if(!batch){showReload('未找到该批量任务，请刷新页面核对。');return;}
    renderBatch(batch);
    if(batch.active)schedulePoll();
    else{busy=false;refresh();applyResults(batch);live.textContent='批量上架已结束：处理完成不等于全部导入成功，请核对下方结果。';}
  }
  function startBatch(batch,submitted=false){
    if(submitted)for(const it of batch.items||[]){const tr=rowMap.get(String(it.pid));if(tr)tr.dataset.batchId=batch.batch_id;}
    unresolved=false;batchId=batch.batch_id;closeConfirm();panel.hidden=false;renderBatch(batch);
    if(batch.active){busy=true;refresh();schedulePoll();}
    else{busy=false;refresh();applyResults(batch);}
    panel.focus();
  }
  function matchesSubmission(batch){
    const items=batch.items||[];
    return batch.batch_id!==submittedAfter&&items.length===snapshot.length&&
      items.every((it,i)=>it.pid===snapshot[i].pid&&it.offer_id===snapshot[i].offer_id);
  }
  reload.onclick=async()=>{
    reload.disabled=true;
    const url=!unresolved&&batchId?('/api/listing-batches/'+batchId):'/api/listing-batches/latest';
    try{const r=await fetch(url,{cache:'no-store'});const d=await r.json();
      if(!r.ok||!d.ok)throw 0;
      if(unresolved&&(!d.batch||!matchesSubmission(d.batch))){showReload('尚未找到本次提交的任务；请刷新页面核对，不要重复提交。');return;}
      if(d.batch)startBatch(d.batch,unresolved);
      else{busy=false;refresh();reload.hidden=true;live.textContent='暂无批量任务记录。';}
    }catch{showReload('仍无法读取批量进度，请稍后再试或刷新页面；不要重复提交。');}
    finally{reload.disabled=false;}
  };
  async function lostPost(){
    unresolved=true;confirmNote.textContent='提交结果未确认，正在核对是否已启动…';
    try{const r=await fetch('/api/listing-batches/latest',{cache:'no-store'});const d=await r.json();
      if(r.ok&&d.ok&&d.batch&&matchesSubmission(d.batch)){startBatch(d.batch,true);return;}
    }catch{}
    confirmNote.textContent='提交结果未确认。请刷新页面或点击「重新读取进度」核对，不要连续提交。';
    submit.disabled=true;consent.disabled=true;panel.hidden=false;reload.hidden=false;
    live.textContent='提交结果未确认，请核对最新批量任务后再操作。';
  }
  submit.onclick=async()=>{
    if(busy||!consent.checked||snapshot.length===0)return;
    busy=true;refresh();submit.disabled=true;consent.disabled=true;
    submittedAfter=batchId;
    confirmNote.textContent='已确认，正在启动批量上架…';
    const body=new URLSearchParams({confirm:'publish'});
    for(const {pid,offer_id,retry_attempt_id} of snapshot){
      body.append('pid',pid);
      body.append('offer_id',offer_id);
      body.append('retry_attempt_id',retry_attempt_id || '');
    }
    let data=null,lost=false;
    try{
      const r=await fetch('/api/listing-batches',{method:'POST',headers:{'X-Review-Action':'publish'},body});
      try{data=await r.json();}catch{lost=true;}
      if(!lost&&r.status>=500)lost=true;
      if(!lost&&data&&data.ok&&data.batch){startBatch(data.batch,true);return;}
      if(!lost&&data&&data.ok===false){
        confirmNote.textContent=(data.error||'操作未成功')+'。请重新准备并核对货号。';
        snapshot=[];busy=false;refresh();review.focus();return;}
      lost=true;
    }catch{lost=true;}
    if(lost)await lostPost();
  };

  refresh();
  (async()=>{
    try{const r=await fetch('/api/listing-batches/latest',{cache:'no-store'});const d=await r.json();
      if(!r.ok||!d.ok)throw 0;
      busy=!!(d.batch&&d.batch.active);refresh();
      if(d.batch){batchId=d.batch.batch_id;panel.hidden=false;renderBatch(d.batch);
        if(d.batch.active)schedulePoll();else applyResults(d.batch);}
    }catch{panel.hidden=false;showReload('暂时无法读取已有批量任务，请先重新读取进度，再开始新的上架。');}
  })();
})();
"""
