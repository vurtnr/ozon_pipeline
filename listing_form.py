"""图审页内的 Ozon 上架表单；基础字段随页面渲染，仅类目属性和字典异步读取。"""
from html import escape
import json


def render(pid: int, metrics: dict, spec: dict, category: str,
           package_defaults: dict | None = None, *, offer_id: str | None = None) -> str:
    edits = spec.get("listing_edits") or {}
    pkg = package_defaults or {}
    dims = edits.get("dimensions_cm") or pkg.get("dimensions_cm") or {}
    weight = edits.get("weight_g") if edits.get("weight_g") is not None else pkg.get("weight_g")
    auto_note = (f'<p class="dim">包装重量/尺寸已按{escape(pkg["source"])}自动填入，可修改。</p>'
                 if pkg.get("source") and (edits.get("weight_g") is None
                                           or not edits.get("dimensions_cm")) else "")
    price = edits.get("pricing") or {}
    description = edits.get("description_ru") or spec.get("description_ru") or ""
    def esc(value):
        return escape(str(value)) if value is not None else ""

    def number(name, label, value=None, step="0.01", minimum="0", required=False):
        return (f'<label>{label}<input type="number" name="{name}" step="{step}" min="{minimum}"'
                f' value="{esc(value)}"{" required" if required else ""}></label>')

    def copy_tools(kind, action):
        return f'''<div class="copy-tools" id="{kind}-tools">
          <button type="button" class="text-btn" data-generate disabled>{action}</button>
          <span class="dim" role="status"></span>
          <div class="copy-suggestion" hidden><div data-preview lang="ru"></div>
            <p class="dim" data-unverified hidden>重新读取类目属性后可采用此草稿。</p>
            <button type="button" class="btn btn-ghost" data-apply>采用建议</button>
            <button type="button" class="text-btn" data-dismiss>不用这条</button>
          </div></div>'''

    title = edits.get("ozon_title", spec.get("ozon_title") or metrics.get("ozon_title"))
    description = edits.get("description_ru", spec.get("description_ru") or metrics.get("description_ru"))
    attrs = esc(json.dumps(edits.get("attributes") or [], ensure_ascii=False))
    return f'''<form id="listing-form" class="editbox" method="post" action="/edit"
      data-attrs="{attrs}" data-new="{int(not edits)}" data-pricing="{esc(json.dumps(price, ensure_ascii=False))}">
  <input type="hidden" name="pid" value="{pid}">
  <h2>上架参数</h2>
  <p class="dim">系统填写：货号 {esc(offer_id or '待分配')} · 本店币种 CNY · 税率 0%</p>
  <div class="sec">
    <label>商品标题（俄语，必填）<input name="ozon_title" maxlength="200" required value="{esc(title)}"></label>
    <label><span id="description-label">商品简介（俄语）</span><textarea name="description_ru" lang="ru" rows="4">{esc(description)}</textarea></label>
    <div id="tag-field" aria-busy="true">
      <label><span id="tag-label">主题标签（俄语，类目要求待核对）</span><textarea id="hashtags" lang="ru" rows="2" aria-describedby="tag-format" disabled></textarea></label>
      <small class="dim" id="tag-format">类目属性加载后可编辑或生成标签。</small>
      {copy_tools('tags', '按商品品类生成标签')}
    </div>
    <small class="dim" id="no-tag-field" hidden>此类目不支持自由文本主题标签。</small>
    <div id="rich-field" aria-busy="true">
      <label><span id="rich-label">富内容（JSON，类目要求待核对）</span><textarea id="rich-content" rows="8" spellcheck="false" aria-describedby="rich-note" disabled></textarea></label>
      <small class="dim" id="rich-note">模型编排俄语图文；可编辑 JSON。图片仅引用本商品图集，发布时才上传。富内容在 Ozon 展示时会替代简介，简介仍影响搜索。</small>
      {copy_tools('rich_content', '根据商品资料生成富内容')}
      <details id="rich-current"><summary>预览当前富内容</summary><div class="rich-preview" id="rich-current-preview" lang="ru"></div></details>
    </div>
    <small class="dim" id="no-rich-field" hidden>此类目没有可提交的 JSON 富内容属性。</small>
  </div>
  <fieldset class="sec"><legend>含包装尺寸与重量（必填）</legend>
    <p class="dim">按实际发货包装量三围，商品连包装一起称重，用于估算运费。也可填写供应商明确提供的包装数据。</p>
    <div class="grid4">
      {number('length', '长（cm）', dims.get('length'), '0.1', '0.1', True)}
      {number('width', '宽（cm）', dims.get('width'), '0.1', '0.1', True)}
      {number('height', '高（cm）', dims.get('height'), '0.1', '0.1', True)}
      {number('weight_g', '含包装毛重（g）', weight, '1', '1', True)}
    </div>
    {auto_note}
  </fieldset>
  <fieldset class="sec"><legend>销售价格</legend>
    <div class="grid2">
      {number('price_cny', '售价（元，必填）', price.get('price_cny'), minimum='0.01', required=True)}
      {number('old_price_cny', '划线价（元，选填）', price.get('old_price_cny'), minimum='0.01')}
    </div>
    <details id="calculator"><summary>用采购成本估算售价</summary>
      <div class="grid2">
        {number('cost', '采购价（元）', price.get('purchase_cny', (metrics.get('sourcing') or {}).get('price_cny')))}
        {number('rate', '汇率（₽ / ¥）', price.get('rate_cnyrub', 12.47), '0.0001')}
        {number('profit', '目标利润率（%）', 20, '0.1')}{number('oldrate', '划线折扣（%）', 50, '0.1')}
        {number('ad', '广告费率（%）', 0, '0.1')}{number('other', '其他费率（%）', 1, '0.1')}
      </div>
      <button type="button" class="btn btn-ghost" id="calc-price">计算并采用建议价</button>
      <p class="dim" id="price-note" role="status"></p>
    </details>
  </fieldset>
  <fieldset class="sec"><legend>类目属性</legend><p class="dim">{esc(category)}</p>
    <p class="attr-notice" id="attr-note" role="status">正在读取此类目的上架要求…</p>
    <button type="button" class="btn btn-ghost" id="retry-attrs" hidden>重新读取类目属性</button>
    <div id="required-attrs"></div>
    <details id="more-attrs"><summary>更多属性（待加载）</summary><div id="optional-attrs"><p class="dim">类目属性尚未加载，暂不能核对选填项。</p></div></details>
  </fieldset>
  <fieldset class="sec"><legend>核对最终上架资料</legend>
    <label class="slot-check"><input type="checkbox" name="checked_copy" value="1">我已对照实物和规格，确认标题、简介、卖点和属性有依据。</label>
  </fieldset>
  <div class="submit-listing">
    <p id="edit-note" class="dim" role="status">仅加入本地队列，不会立即发布到 Ozon。</p>
    <div><button type="submit" class="btn btn-ghost" value="save" formnovalidate>仅保存修改</button>
    <button type="submit" class="btn" id="enqueue" value="approve" disabled>保存并加入上架队列</button></div>
  </div>
  <noscript>请启用 JavaScript 以读取类目要求并提交审核。</noscript>
</form>'''


JS = r"""
const listing = document.getElementById('listing-form');
const byId = id => document.getElementById(id);
const field = name => listing.elements.namedItem(name);
const pid = field('pid').value;
const savedAttrs = JSON.parse(listing.dataset.attrs);
let pricing = JSON.parse(listing.dataset.pricing), attrsReady = false, dirty = false;
const dicts = new Map();
let tagAttr = null, richAttr = null, richMedia = new Map(), galleryRevision = 0;
byId('hashtags').value=(savedAttrs.find(a=>a.id===23171)?.values || []).map(v=>v.value || '').join(' ');
byId('rich-content').value=(savedAttrs.find(a=>a.id===11254)?.values || [])[0]?.value || '';
function canEnqueue(){
  const gallery = byId('review-gallery');
  const images = [...gallery.querySelectorAll('input[name=checked_image]')];
  const hasImage = images.length > 0;
  const hasPrimary = !!gallery.querySelector('.slot.has[data-slot="1"]');
  const required = Number(gallery.dataset.required);
  const missing = !hasPrimary ? '请补齐主图。' : required && images.length !== required
    ? '请补齐六张商品图，包括实测尺寸图。' : '';
  const unchecked = images.some(image=>!image.checked);
  const attrsUnavailable = listing.dataset.attrsState === 'error';
  for(const [kind, control, attr] of [['tags','hashtags',tagAttr],['rich_content','rich-content',richAttr]]){
    const tools=byId(kind+'-tools'), generate=tools.querySelector('[data-generate]');
    const needsImage=kind==='rich_content' && !hasImage;
    generate.disabled=!(attrsUnavailable || (attrsReady && attr)) || needsImage || generate.dataset.busy==='1';
    generate.title=needsImage?'暂无本商品图片':'';
    byId(control).disabled=!attrsReady || !attr;
    tools.querySelector('[data-apply]').disabled=!attrsReady || !attr;
    tools.querySelector('[data-unverified]').hidden=attrsReady;
  }
  for(const control of listing.querySelectorAll('#required-attrs input,#optional-attrs input')) control.disabled=!attrsReady;
  const reason = missing || (!attrsReady ? '须先读取类目属性。' : unchecked ? '请逐张核对商品图。'
    : !field('checked_copy').checked ? '请确认最终上架资料。' : '');
  byId('enqueue').disabled = !!reason;
  byId('enqueue').title = reason;
  if(byId('edit-note').className==='dim') byId('edit-note').textContent = reason || '仅加入本地队列，不会立即发布到 Ozon。';
}
function zoomSlot(button){
  const images = [...byId('review-gallery').querySelectorAll('.preview img')];
  openLightbox(images.map(img=>img.src),images.indexOf(button.querySelector('img')));
}
async function refreshGallery(id,modal){
  byId(modal).classList.remove('on');
  const note = byId('gallery-note');
  try{
    const response = await fetch('/review?pid='+id,{cache:'no-store'});
    const doc = new DOMParser().parseFromString(await response.text(),'text/html');
    const gallery = doc.querySelector('#review-gallery');
    if(!gallery || gallery.dataset.pid!==String(id)) throw Error();
    const current = byId('review-gallery');
    const checked = new Set([...current.querySelectorAll('input[name=checked_image]:checked')].map(input=>input.value));
    current.replaceChildren(...gallery.children);
    current.querySelectorAll('input[name=checked_image]').forEach(input=>{input.checked=checked.has(input.value);});
    galleryRevision++; canEnqueue();
    note.textContent='图片已更新，请核对新版本。上架参数已保留。';
  }catch{note.textContent='已生成，但图库未能更新。请先保存修改，再刷新页面；不必重复付费生成。';}
}
function makeAttr(a){
  const saved = savedAttrs.find(s => s.id === a.id);
  const row = document.createElement('div'); row.className = 'attr'; row.dataset.attr = a.id;
  const name = a.id === 4383 ? '商品净重（g，不含包装）' : a.name_cn || a.name;
  const dl = document.createElement('datalist'); dl.id = 'values-' + a.id;
  const choices = new Map(); dicts.set(a.id, choices);
  const color = a.id === 10096 && a.dictionary_id;
  let loadingColors = false, colorLabels;
  function filterColors(value = ''){
    const q = value.trim().toLowerCase();
    const matches = [...colorLabels.values()].filter(label => label.toLowerCase().includes(q));
    dl.replaceChildren(...matches.map(label => new Option(label,label)));
    hint.textContent = !colorLabels.size ? '此类目没有可选颜色。' : matches.length ? '' : '未找到匹配颜色，请换一个搜索词。';
  }
  async function loadColors(el){
    if(colorLabels){filterColors(el?.value); return;}
    if(loadingColors) return;
    loadingColors = true;
    try{
      const r = await (await fetch('/api/attr-values?' + new URLSearchParams({pid,attr:a.id}))).json();
      if(r.error) throw Error();
      colorLabels = new Map();
      for(const v of r.values){
        const label = v.value_cn ? v.value_cn+' · '+v.value : v.value;
        choices.set(label,{dictionary_value_id:v.id,value:v.value}); colorLabels.set(v.id,label);
      }
      for(const el of row.querySelectorAll('input')){
        const label = colorLabels.get(choices.get(el.value)?.dictionary_value_id);
        if(label) el.value = label;
      }
      const active = document.activeElement;
      filterColors(row.contains(active) && active.matches('input') ? active.value : '');
    }catch{hint.textContent = '颜色字典暂不可用，重新聚焦或输入可重试。';}
    finally{loadingColors = false;}
  }
 const first = listing.dataset.new === '1' && [8513,11650,23249].includes(a.id) ? '1' : '';
  const initial = saved?.values?.length ? saved.values : [{value:first}];
  function addInput(v, index){
    const label = document.createElement('label'); label.textContent = name + (index ? ' · ' + (index+1) : '');
    const el = document.createElement('input'); el.required = !!a.is_required && !index;
    el.value = v.value ?? (v.dictionary_value_id ? String(v.dictionary_value_id) : '');
    if(a.dictionary_id){
      el.setAttribute('list',dl.id); el.autocomplete = 'off';
      el.placeholder = color ? '输入中文或俄语，从候选颜色中选择' : a.id === 85 ? '搜索品牌；确无品牌请选 Нет бренда' : '输入并从候选值中选择';
      if(v.dictionary_value_id) choices.set(el.value,{dictionary_value_id:v.dictionary_value_id,value:el.value});
      let timer, edited=false;
      async function search(q, useDefault=false){
        if(q.length === 1){hint.textContent='至少输入两个字符搜索，也可从已有候选值中选择。'; return;}
        try{
          const r = await (await fetch('/api/attr-values?' + new URLSearchParams({pid,attr:a.id,q}))).json();
          if(useDefault ? edited || el.value : el.value.trim() !== q && (q || dl.options.length)) return;
          if(r.error) throw Error(r.error);
          dl.replaceChildren(...r.values.map(v => {choices.set(v.value,{dictionary_value_id:v.id,value:v.value}); return new Option(v.value,v.value);}));
          if(choices.has(el.value.trim())) el.setCustomValidity('');
          hint.textContent = r.values.length ? '' : '未找到匹配值，请换一个搜索词。';
          if(useDefault){
            const value=r.values.find(v=>v.value==='Нет бренда');
            if(value){el.value=value.value; hint.textContent='默认无品牌，可改选实际品牌；保存后生效。';}
            else hint.textContent='此类目未找到无品牌选项，请从品牌字典选择。';
          }
        }catch{hint.textContent = '字典暂不可用，重新输入可重试。';}
      }
      el.addEventListener('focus', color ? () => loadColors(el) : () => {if(!dl.options.length) search('');});
      el.addEventListener('input', ()=>{edited=true; if(color) loadColors(el); else {clearTimeout(timer); timer=setTimeout(()=>search(el.value.trim()),250);}});
      if(a.id===85 && !index && !v.dictionary_value_id && !el.value) search('Нет бренда',true);
    }
    if(a.id===4389 && !index && listing.dataset.new==='1' && !saved?.values?.length){
      const china={dictionary_value_id:90296,value:'Китай'}; // Ozon 国家字典1935：中国
      choices.set(china.value,china); el.value=china.value;
    }
    label.append(el); row.insertBefore(label, dl);
  }
  const hint = document.createElement('small'); hint.className = 'dim'; hint.setAttribute('role','status'); row.append(dl,hint);
  if(a.id === 4383) hint.textContent = a.is_required ? '只称商品本身，不要填发货毛重。' : '只称商品本身；没有核实净重可以留空，不要照抄发货毛重。';
  initial.forEach(addInput);
  if(color && saved?.values?.length) loadColors();
  if(a.is_collection){
    const add = document.createElement('button'); add.type='button'; add.className='text-btn'; add.textContent='添加一个值';
    add.onclick=()=>{const n=row.querySelectorAll('input').length; addInput({},n); if(n+1>=a.max_value_count && a.max_value_count>0) add.disabled=true; row.querySelector('label:last-of-type input').focus();}; row.append(add);
    add.disabled=a.max_value_count>0 && initial.length>=a.max_value_count;
  }
  row.dataset.dict = a.dictionary_id ? '1' : '0'; return row;
}
function renderRich(container, raw){
  container.replaceChildren(); container.classList.add('rich-preview');
  if(!raw.trim()){container.textContent='尚未填写富内容。'; return;}
  try{
    const data=JSON.parse(raw);
    if(!Array.isArray(data.content) || !data.content.length || data.version!==0.3) throw Error();
    for(const widget of data.content){
      for(const block of widget.blocks || [widget]){
        if(block.img?.src){
          const src=richMedia.get(block.img.src);
          if(src){const img=document.createElement('img'); img.src=src; img.alt=block.img.alt || '本商品图片'; img.loading='lazy'; container.append(img);}
          else{const note=document.createElement('small'); note.textContent='外部图片请在官方编辑器核对；本地不加载。'; container.append(note);}
        }
        for(const [key,tag] of [['title','h4'],['text','p']]){
          const lines=block[key]?.content;
          if(Array.isArray(lines)) for(const line of lines){
            if(typeof line!=='string') continue;
            const el=document.createElement(tag); el.textContent=line; container.append(el);
          }
        }
      }
    }
    if(!container.children.length) container.textContent='此布局请在 Ozon 官方编辑器预览。';
  }catch{container.textContent='JSON 无效：需要 version: 0.3 和非空 content 数组。';}
}
function bindCopy(kind, target){
  const tools=byId(kind+'-tools'), generate=tools.querySelector('[data-generate]');
  const note=tools.querySelector('[role=status]'), panel=tools.querySelector('.copy-suggestion');
  const preview=panel.querySelector('[data-preview]');
  // 标题、素材、目标或参考图在生成后发生变化，即使又改回同样的字也不覆盖。
  let revision=0, basedOn, suggested;
  const text=value=>kind==='tags'?value.join(tagAttr?.is_collection?'\n':' '):value;
  listing.addEventListener('input', ({target:el})=>{
    if(el===target || el===field('ozon_title') || el===field('description_ru')) revision++;
  });
  const snapshot=()=>revision+(kind==='rich_content'?galleryRevision:0);
  const initial=snapshot();
  function stale(){panel.hidden=true; note.textContent='表单内容已更改。已保留手动输入，可按新内容重新生成。';}
  function show(value, source){
    if(snapshot()!==source){stale(); return;}
    basedOn=source; suggested=value;
    if(kind==='rich_content') renderRich(preview,value); else preview.textContent=text(value);
    panel.hidden=false;
    note.textContent='建议尚未采用，请对照商品核实。';
  }
  generate.onclick=async ()=>{
    const source=snapshot(); panel.hidden=true; generate.disabled=true; generate.dataset.busy='1';
    note.textContent=kind==='tags'?'正在按品类生成标签…':'正在编排俄语图文富内容…';
    const body=new URLSearchParams({pid,kind,ozon_title:field('ozon_title').value,description_ru:field('description_ru').value});
    try{
      const r=await (await fetch('/api/copy-suggestion',{method:'POST',headers:{'X-Review-Action':'suggest'},body})).json();
      if(r.error) throw Error(r.error);
      if(kind==='rich_content') richMedia=new Map((r.rich_content_images || []).map(img=>[img.url,img.preview]));
      show(kind==='tags'?r.suggestion:JSON.stringify(r.suggestion,null,2),source);
    }catch(e){note.textContent='未生成建议，原文未更改。'+(e.message || '请重试或手动填写。');}
    finally{delete generate.dataset.busy; canEnqueue();}
  };
  panel.querySelector('[data-apply]').onclick=()=>{
    if(snapshot()!==basedOn){stale(); return;}
    target.value=text(suggested); target.dispatchEvent(new Event('input',{bubbles:true}));
    panel.hidden=true; note.textContent='已填入表单，可继续修改；尚未保存。'; target.focus();
  };
  panel.querySelector('[data-dismiss]').onclick=()=>{panel.hidden=true; note.textContent='未采用，原文未更改。'; generate.focus();};
  return value=>{if(panel.hidden && !generate.dataset.busy) show(value,initial);};
}
const showTags=bindCopy('tags',byId('hashtags'));
bindCopy('rich_content',byId('rich-content'));
byId('rich-current').ontoggle=()=>{if(byId('rich-current').open) renderRich(byId('rich-current-preview'),byId('rich-content').value);};
byId('rich-content').addEventListener('input',()=>{byId('rich-content').setCustomValidity(''); if(byId('rich-current').open) renderRich(byId('rich-current-preview'),byId('rich-content').value);});
async function loadAttrs(){
  attrsReady=false; listing.dataset.attrsState='loading';
  for(const id of ['tag-field','rich-field','more-attrs']) byId(id).hidden=false;
  for(const id of ['tag-field','rich-field']) byId(id).setAttribute('aria-busy','true');
  byId('no-tag-field').hidden=true; byId('no-rich-field').hidden=true;
  canEnqueue();
  byId('retry-attrs').hidden = true; byId('attr-note').textContent='正在读取此类目的上架要求…';
  try{
    const r=await (await fetch('/api/editor-data?pid='+pid)).json();
    if(r.attr_error || r.error) throw Error(r.attr_error || r.error);
    const ann = r.description_attribute;
    field('description_ru').required = !!ann?.is_required;
    byId('description-label').textContent = '商品简介（俄语，'+(ann ? ann.is_required ? '类目必填' : '选填' : '仅存本地，此类目无简介属性')+'）';
    tagAttr=r.tag_attribute; byId('tag-field').hidden=!tagAttr; byId('no-tag-field').hidden=!!tagAttr;
    if(tagAttr){
      const tags=byId('hashtags'), sep=tagAttr.is_collection?'\n':' ';
      tags.required=!!tagAttr.is_required;
      if(!tags.dataset.loaded){tags.value=(savedAttrs.find(a=>a.id===tagAttr.id)?.values || []).map(v=>v.value).join(sep); tags.dataset.loaded='1';}
      byId('tag-label').textContent='主题标签（俄语，'+(tags.required?'类目必填':'选填')+'）';
      byId('tag-format').textContent=tagAttr.is_collection?'每行一个 #标签。':'多个 #标签 用空格分隔，可增删或改写。';
      if(Array.isArray(r.tag_suggestion) && r.tag_suggestion.length) showTags(r.tag_suggestion);
    }
    richAttr=r.rich_content_attribute; byId('rich-field').hidden=!richAttr; byId('no-rich-field').hidden=!!richAttr;
    richMedia=new Map((r.rich_content_images || []).map(img=>[img.url,img.preview]));
    if(richAttr){
      const rich=byId('rich-content'); rich.required=!!richAttr.is_required;
      if(!rich.dataset.loaded){rich.value=(savedAttrs.find(a=>a.id===richAttr.id)?.values || [])[0]?.value || ''; rich.dataset.loaded='1';}
      byId('rich-label').textContent='富内容（JSON，'+(rich.required?'类目必填':'选填')+'）';
    }
    byId('required-attrs').replaceChildren(); byId('optional-attrs').replaceChildren();
    for(const a of r.attributes) byId(a.is_required ? 'required-attrs' : 'optional-attrs').append(makeAttr(a));
    byId('more-attrs').hidden=false;
    byId('more-attrs').querySelector('summary').textContent='更多属性（选填）';
    if(!byId('optional-attrs').children.length) byId('optional-attrs').textContent='本类目没有额外可展示的选填属性。';
    const n = byId('required-attrs').children.length;
    byId('attr-note').textContent = n ? '以下 '+n+' 项为当前类目必填。' : '当前类目没有额外必填属性。';
    attrsReady=true; listing.dataset.attrsState='ready';
  }catch(e){
    attrsReady=false; listing.dataset.attrsState='error';
    byId('attr-note').textContent=(e.message || '类目属性读取失败。')+' 已保留商品资料；请核对接口访问状态后重新读取。';
    byId('retry-attrs').hidden=false;
    byId('more-attrs').hidden=false;
    byId('more-attrs').querySelector('summary').textContent='更多属性（未能加载）';
    byId('tag-format').textContent='尚未核对类目是否支持标签。可生成草稿；已保存的内容保留。';
  }
  for(const id of ['tag-field','rich-field']) byId(id).setAttribute('aria-busy','false');
  canEnqueue();
}
function collectAttrs(){
  const rows=[...listing.querySelectorAll('[data-attr]')];
  const out=[];
  if(tagAttr){
    const text=byId('hashtags').value.trim();
    const parts=tagAttr.is_collection?text.split('\n').map(t=>t.trim()).filter(Boolean):[text.replace(/\s+/g,' ')];
    if(text) out.push({complex_id:0,id:tagAttr.id,values:parts.map(value=>({value}))});
  }
  if(richAttr){
    const rich=byId('rich-content'), value=rich.value.trim();
    if(value){
      try{const data=JSON.parse(value); if(data.version!==0.3 || !Array.isArray(data.content) || !data.content.length) throw Error();}
      catch{rich.setCustomValidity('请输入有效富内容 JSON：version 为 0.3，content 为非空数组'); rich.reportValidity(); return null;}
      out.push({complex_id:0,id:richAttr.id,values:[{value}]});
    }
  }
  for(const row of rows){
    const id=+row.dataset.attr, values=[];
    for(const el of row.querySelectorAll('input')){
      const value=el.value.trim(); if(!value) continue;
      if(row.dataset.dict === '1'){
        const choice=dicts.get(id).get(value);
        if(!choice){row.closest('details')?.setAttribute('open',''); el.setCustomValidity('请从 Ozon 字典候选值中选择'); el.reportValidity(); return null;}
        values.push(choice);
      }else values.push({value});
    }
    if(values.length) out.push({complex_id:0,id,values});
  }
  return out;
}
function priceNote(p){
  const ship=p?.logistics;
  const logistics=ship?.name ? `${ship.name}（计费 ${ship.billable_weight_g}g）` : '物流';
  const commission=p?.commission_pct!=null ? `佣金 ${p.commission_pct}%` : '佣金';
  byId('price-note').textContent = ship ? `售价 ¥${p.price_cny}（约 ₽${p.price_rub}），${logistics} ¥${ship.fee}，${commission} ¥${p.cate_fee}，尾程 ¥${p.wc_fee}，运输服务 ¥${p.ito_fee}，广告 ¥${p.ad_fee}，其他 ¥${p.other_fee}，毛利 ¥${p.profit_cny}。` : '';
}
const pricingFields=['cost','weight_g','length','width','height','rate','profit','oldrate','ad','other'];
const priceInputs=()=>new URLSearchParams(pricingFields.map(k=>[k==='weight_g'?'weight':k,field(k).value]));
let priceRevision=0;
byId('calc-price').onclick=async function(){
  if(!(field('cost').value>0 && field('weight_g').value>0 && field('rate').value>0)){
    byId('price-note').textContent='请先填写采购价、含包装重量和汇率。'; return;
  }
  this.disabled=true;
  const revision=priceRevision;
  byId('price-note').textContent='正在计算售价…';
  try{
    const r=await (await fetch('/api/price',{method:'POST',body:priceInputs()})).json();
    if(revision!==priceRevision || listing.inert) return;
    if(r.error) throw Error(r.error);
    pricing=r; field('price_cny').value=r.price_cny; field('old_price_cny').value=r.old_price_cny>r.price_cny?r.old_price_cny:''; priceNote(r); dirty=true;
  }catch(e){if(revision===priceRevision) byId('price-note').textContent='无法估价。'+e.message;}finally{this.disabled=false;}
};
listing.addEventListener('input', e=>{
  dirty=true; e.target.setCustomValidity?.('');
  if(e.target.name !== 'checked_copy' && e.target.name !== 'checked_image') field('checked_copy').checked = false;
  canEnqueue();
  if(pricingFields.includes(e.target.name) || ['price_cny','old_price_cny'].includes(e.target.name)){
    priceRevision++; pricing={}; priceNote(null);
  }
});
byId('review-gallery').addEventListener('change', canEnqueue);
window.addEventListener('beforeunload', e=>{if(dirty){e.preventDefault(); e.returnValue='';}});
const reasonForm = byId('actform');
reasonForm.elements.reason.onchange=()=>{reasonForm.elements.note.required=reasonForm.elements.reason.value==='其他';};
reasonForm.onsubmit=()=>{dirty=false;};
listing.addEventListener('invalid', e=>{
  e.target.closest('details')?.setAttribute('open','');
  byId('edit-note').textContent='请核对：'+(e.target.labels?.[0]?.textContent.trim() || '上架参数');
},true);
listing.onsubmit=async e=>{
  e.preventDefault(); const intent=e.submitter?.value || 'save';
  if(intent==='approve' && byId('enqueue').disabled) return;
  const fd=new URLSearchParams(new FormData(listing)); fd.set('intent',intent);
  if(attrsReady){const attrs=collectAttrs(); if(!attrs) return; fd.set('attributes',JSON.stringify(attrs));}
  const price={...pricing};
  for(const k of ['price_cny','old_price_cny']) {if(field(k).value) price[k]=Number(field(k).value); else delete price[k];}
  fd.set('pricing',JSON.stringify(price)); listing.inert=true;
  const note=byId('edit-note'); note.className='dim'; note.textContent='正在保存…';
  try{
    const r=await (await fetch('/edit',{method:'POST',body:fd})).json();
    if(!r.ok) throw Error(r.error || '保存失败，请重试');
    dirty=false; location.href=intent==='approve'?'/product/'+pid+'?queued=1':'/review?pid='+pid+'&edited=1';
  }catch(e){listing.inert=false; note.className='form-error'; note.textContent=e.message;}
};
byId('retry-attrs').onclick=loadAttrs; priceNote(pricing); canEnqueue(); loadAttrs();
"""
