const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const customerText = (s) => esc(String(s ?? '').replace(/\b(?:V|Ver\.)\d+(?:\.\d+)*(?=$|[^a-z0-9])/gi,'模型分析').replace(/资料包基线/g,'历史参考模型'));
let session = null, meta = null, busy = false, page = 1, total = 0, toastTimer, searchTimer, modelTimer, modelJobId;
const evidenceLabels = {internal:'站内数据',external:'公开来源',historical:'历史复盘',gap:'证据缺口',search:'搜索记录'};
const marketLabels = {search_interest:'搜索热度',social_trends:'社媒风格',retail_observe:'零售观察'};
let catalogueOpen=true;
try { catalogueOpen=localStorage.getItem('catalogue-collapsed')!=='true'; } catch {}
function setCatalogueOpen(open, returnFocus=false) {
  catalogueOpen=open;
  document.body.classList.toggle('catalogue-collapsed',!open);
  $('#catalogue').hidden=!open;
  $('#catalogue-tab').hidden=open;
  $('#catalogue-tab').setAttribute('aria-expanded',String(open));
  $('#catalogue-close').setAttribute('aria-expanded',String(open));
  try { localStorage.setItem('catalogue-collapsed',String(!open)); } catch {}
  if(returnFocus) $(open?'#search':'#catalogue-tab').focus();
}
$('#catalogue-tab').onclick=()=>setCatalogueOpen(true,true);
$('#catalogue-close').onclick=()=>setCatalogueOpen(false,true);
setCatalogueOpen(catalogueOpen);
async function api(path, data) {
  const r = await fetch(path, data === undefined ? {} : {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
  const body = await r.json(); if(r.status===401 && !path.startsWith('/api/auth/')) showLogin(); if (!r.ok) throw new Error(body.error || '请求失败'); return body;
}
function toast(message) { clearTimeout(toastTimer); $('#toast').textContent=message; $('#toast').hidden=false; toastTimer=setTimeout(()=>$('#toast').hidden=true,6500); }
function setBusy(value) { busy=value; $('#busy').hidden=!value; $('#send').disabled=value||!session; $('#override-btn').disabled=value||!session; document.querySelectorAll('.suggestions button,.case,#market,#filter,#prev,#next,#market-focus,#social-platform,[data-research]').forEach(b=>b.disabled=value); document.querySelectorAll('[data-research]').forEach(b=>b.disabled=value||!session); }
async function loadCases() {
  const result=await api(`/api/items?mode=${$('#filter').value}&q=${encodeURIComponent($('#search').value)}&page=${page}`); total=result.total;
  $('#case-count').textContent=total; $('#page-label').textContent=`/ ${Math.max(1,Math.ceil(total/30))}`; $('#page-input').value=page; $('#page-input').max=Math.max(1,Math.ceil(total/30));
  $('#case-list').innerHTML=result.items.map(i=>`<button class="case ${session?.item_id===i.item_id?'active':''}" data-item="${esc(i.item_id)}"><div class="case-top">${esc(i.item_id)}<span class="case-tag ${i.verdict==='放行'?'pass':'reject'}">${esc(i.verdict)}</span></div><div class="case-category">${esc(i.category)}</div><div class="case-bottom"><span>${i.batch} · 模型分析</span><span>${i.score===null?'—':i.score.toFixed(4)}</span></div></button>`).join('') || '<div class="rail-note">没有匹配的商品。</div>';
  return result;
}
async function openItem(id,market='GB') {
  if(busy) return; setBusy(true);
  try { session=await api('/api/sessions',{item_id:id,market}); history.replaceState(null,'',`/#${session.id}`); render(); await loadCases(); }
  catch(e){toast(e.message);} finally{setBusy(false);}
}
function sparkline(rows) {
  const observed=rows.filter(r=>r.demand_index!==''); if(observed.length<2) return '<div class="chart-note">需求指数不足两个观测点。</div>';
  const values=observed.map(r=>Number(r.demand_index)), min=Math.min(...values), max=Math.max(...values);
  const points=values.map((v,i)=>[20+i*460/(values.length-1),54-(v-min)/(max-min||1)*35]);
  return `<svg class="sparkline" viewBox="0 0 500 80" role="img" aria-label="截至上架批次的类目需求指数"><path d="M20 56 H480" stroke="#d4d4d4" fill="none"/><polyline points="${points.map(p=>p.join(',')).join(' ')}" fill="none" stroke="#222222" stroke-width="2"/>${points.map((p,i)=>`<circle cx="${p[0]}" cy="${p[1]}" r="3" fill="#222222"/><text x="${p[0]}" y="76" text-anchor="middle" font-size="9" fill="#666666">${observed[i].batch}</text><text x="${p[0]}" y="${p[1]-7}" text-anchor="middle" font-size="9" fill="#555555">${values[i].toFixed(0)}</text>`).join('')}</svg><div class="chart-note">滞后需求指数 · 截止 ${esc(rows.at(-1).batch)}</div>`;
}
function citations(refs=[]) { return refs.map(id=>`<button class="citation" data-evidence="${esc(id)}">${esc(id)} ↗</button>`).join(''); }
function decisionReasons(analysis){
  const e=analysis?.explanation;
  if(!e)return analysis?.provenance?.kind==='main_model'?'<p class="reason-pending">更新模型分析后可查看具体决策环节。</p>':'';
  const factors=(rows,direction)=>rows.map(f=>`<div class="reason-factor"><b>${esc(f.label)}</b><span>${direction} ${Math.abs(f.delta).toFixed(4)}</span><small>边际 ${f.before.toFixed(4)} → ${f.after.toFixed(4)}</small></div>`).join('');
  return `<section class="decision-reasons"><h3>${analysis.admission.decision==='驳回'?'为什么不放行':'为什么放行'}</h3><p>${esc(e.summary)}</p>${e.negative_factors.length?`<h4>主要下拉环节</h4>${factors(e.negative_factors,'−')}`:''}${e.positive_factors.length?`<h4>主要上拉环节</h4>${factors(e.positive_factors,'+')}`:''}<details><summary>查看完整边际变化</summary><p>按实际计算顺序展示，各步变化相加得到最终边际。</p>${e.steps.map(f=>`<div class="reason-step"><span>${esc(f.label)}</span><b>${f.delta>=0?'+':''}${f.delta.toFixed(4)}</b><small>${f.before.toFixed(4)} → ${f.after.toFixed(4)}</small></div>`).join('')}</details></section>`;
}
function decisionPath(analysis){
  const a=analysis?.admission,route=analysis?.routing;
  if(a?.margin==null)return '';
  const value=Number(a.margin);
  const explanation=value>=0?'边际达到放行门槛，决定为放行。':'边际低于放行门槛，决定为驳回。';
  const names={leaf_new:'叶类目未见',main_new:'主营类目未见',uncovered:'主营类目覆盖不足',leaf_missing:'叶类目缺失',main_missing:'主营类目缺失'};
  const conditions=Object.entries(route?.coverage||{}).filter(([,v])=>v).map(([k])=>names[k]).filter(Boolean);
  return `<div class="decision-metrics"><div><small>放行边际</small><strong>${value.toFixed(6)}</strong></div><div><small>放行门槛</small><strong>0</strong></div></div><p class="decision-reading">${explanation}</p><details class="decision-path"><summary>查看决策路径</summary><p>主模型边际：${Number(a.main_margin).toFixed(6)}</p>${route?.fallback?`<p>触发条件：${esc(conditions.join('、'))}</p><p>回退权重：${(route.fallback_weight*100).toFixed(1)}%</p><p>回退分支边际：${Number(route.fallback.margin).toFixed(6)}</p><p>最终边际 = ${(1-route.fallback_weight).toFixed(3)} × ${Number(a.main_margin).toFixed(6)} + ${route.fallback_weight.toFixed(3)} × ${Number(route.fallback.margin).toFixed(6)}</p>`:'<p>常规路径：采用主模型边际。</p>'}<p>训练批次：${esc((analysis.provenance.training_batches||[]).join('、'))}</p></details>`;
}
function render() {
  if(!session) return;
  const {item:r,baseline:b,prediction:p,history:h,trend,cold_start,model_analysis:analysis}=session.detail;
  $('#product').innerHTML=`<div class="product-main"><div class="product-visual"><svg viewBox="0 0 40 40" fill="none" stroke="currentColor" stroke-width="1.2"><path d="M8 12l12-6 12 6v17l-12 6-12-6zM8 12l12 6 12-6M20 18v17M14 9l12 6"/></svg></div><div><div class="product-name">${esc(r.item_id)}</div><div class="product-category">${esc(r.shop_main_cate||'未提供主营类目')}</div><div class="product-badges"><span class="badge">${esc(r.listing_batch)} 上架批次</span><span class="badge">${esc(r.fulfillment_mode)}</span>${cold_start?'<span class="badge amber">冷启动店铺</span>':''}</div></div><label class="product-market">目标市场<select id="market">${Object.entries(meta.markets).map(([k,v])=>`<option value="${k}" ${session.market===k?'selected':''}>${v}</option>`).join('')}</select></label></div>
  <div class="signals"><div class="signal"><small>${analysis?.ranking?.objective==='reference'?'参考分':'试销排序分'}</small><strong>${p?Number(p.score).toFixed(4):'待评估'}</strong><small>模型分析</small></div><div class="signal"><small>商品结论</small><strong>${esc(p?.decision||'待评估')}</strong><small>${esc(analysis?.provenance?.label||'模型分析')}</small></div><div class="signal"><small>店铺评分带</small><strong>${esc(r.score_band==='miss'?'缺失':r.score_band)}</strong><small>上架当日快照</small></div><div class="signal"><small>历史商品数</small><strong>${esc(h?.cum_sku??'缺失')} <span class="subtle">件</span></strong><small>${h?`截至 ${esc(h.batch)} 批次前`:'没有可用历史'}</small></div></div>
  ${analysis?.explanation?`<div class="decision-reasons"><b>${p.decision==='驳回'?'为什么不放行':'为什么放行'}</b><p>${esc(analysis.explanation.summary)}</p><button class="text-button" data-scroll="decision-panel">查看决策变化 ↗</button></div>`:''}
  <details class="product-details"><summary>查看商品字段与趋势</summary><div class="details-grid"><div><span>参考价格：</span>${esc(r.price||'缺失')}</div><div><span>属性条数：</span>${r.n_attr_rows==='-1'?'缺失':esc(r.n_attr_rows)}</div><div><span>店铺分层：</span>${esc(r.shop_level)}</div><div><span>素材标记：</span>${r.is_complete==='-1'?'未知':esc(r.is_complete)}</div><div><span>叶子类目：</span>${esc(r.cate_code)}</div><div><span>命中率带：</span>${esc(h?.hit_rate_band||'缺失')}</div></div><p class="attrs"><b>本地属性原文</b><br>${esc(r.attr_vals||'未提供')}</p>${b?`<p class="attrs"><b>历史参考归因</b><br>${esc(b.top3_reasons)}</p>`:''}${sparkline(trend)}</details>`;
  $('#market').onchange=(e)=>{if(session.messages.length||session.overrides.length) toast('已为新目标市场创建独立会话；旧会话仍可通过原链接访问。');openItem(r.item_id,e.target.value);};
  if(session.messages.length) $('#conversation').innerHTML=session.messages.map(m=>{
    const refs=[...new Set((m.claims||[]).flatMap(c=>c.citations||[]))];
    return `<div class="message ${m.role}"><div class="message-header">${m.role==='user'?'◉ &nbsp; 你的追问':'✦ &nbsp; 选品助手 <span class="ai-label">模型分析</span>'}<small>${m.latency_seconds?m.latency_seconds+'s':''}</small></div><div class="message-body">${customerText(m.content)}</div>${refs.length?`<div class="message-refs">${citations(refs)}</div>`:''}${(m.claims||[]).length?`<details class="message-evidence"><summary>展开引用依据</summary>${m.claims.map(c=>`<div class="claim ${c.type}"><span class="claim-label">${c.type==='fact'?(c.status==='来源摘要'?'来源摘要':'来源原文'):c.type==='inference'?'分析依据':'相关信息'}</span>${customerText(c.text)}<div>${citations(c.citations)}</div></div>`).join('')}</details>`:''}</div>`;
  }).join('');
  else $('#conversation').innerHTML='<div class="welcome"><span class="assistant-icon">✦</span><h2>这个决定，依据是什么？</h2><p>点击“解释当前决定”，或直接提出你的疑虑。</p></div>';
  const advice=session.advice || (p?{current:p.decision}:null);
  $('#advice').innerHTML=advice?`<div class="advice-block"><div class="advice-eyebrow">当前商品结论</div><div class="advice-value ${advice.current==='放行'?'pass':'reject'}">${esc(advice.current)}</div><div class="advice-original">${esc(analysis?.provenance?.label||'模型分析')}</div>${decisionReasons(analysis)}${decisionPath(analysis)}${advice.external_effect?`<div class="effect-box"><b>目标市场要求</b>${esc(advice.external_effect)}<div>${citations(advice.evidence_ids)}</div></div>`:''}</div>`:'<div class="empty small">点击「解释当前决定」，<br>比较站内信号与外部证据。</div>';
  $('#override-btn').disabled=busy;
  $('#override-history').innerHTML=session.overrides.map(o=>`<div class="human-record"><b>人工最终决定：${esc(o.decision)}</b><br>${esc(o.operator)} · ${esc(o.reason_code)} · ${new Date(o.time).toLocaleString('zh-CN')}<br>${esc(o.reason)}<div>${citations(o.evidence_ids)}</div></div>`).join('');
  $('#evidence-list').innerHTML=session.evidence.map(e=>`<button class="evidence-row" data-evidence="${e.id}"><span class="evidence-number">${e.id}</span><div class="evidence-info"><b>${esc(e.title)}</b><p>${evidenceLabels[e.kind]||e.kind} · ${e.kind==='external'?(e.retrieval_method==='search_summary'?'来源摘要':'已保存原文'):e.kind==='historical'?'历史记录':'已留存'}</p></div><span class="evidence-arrow">↗</span></button>`).join('');
  $('#evidence-stat').innerHTML=`${session.evidence.length} <em>条</em>`;
  $('#usage').textContent=`本次已保存 ${session.evidence.length} 条依据`;
  renderMarket();
  $('#export').href=`/api/sessions/${session.id}/export`; $('#export').download=`o1-session-${session.id.slice(0,8)}.zip`;$('#export').classList.remove('disabled');
  requestAnimationFrame(()=>$('#conversation').scrollTop=$('#conversation').scrollHeight);
}
async function chat(text, marketRequest) {
  if(busy||!session||!text.trim())return;
  setBusy(true);$('#question').value='';
  if(marketRequest) showPanel('market-panel');
  if(marketRequest) $('#market-results').innerHTML='<p class="market-empty"><span class="spinner"></span> 正在检索公开来源，整理风格、指标与使用场景…</p>';
  try{session=await api(`/api/sessions/${session.id}/chat`,{message:text,...(marketRequest?{market_request:marketRequest}:{})});render();if((session.messages.at(-1)?.observations||[]).length)showPanel('market-panel');}catch(e){toast(e.message);$('#question').value=text;if(marketRequest)$('#market-results').innerHTML=`<p class="market-empty">${esc(e.message)}</p>`;}finally{setBusy(false);}
}
function renderMarket() {
  const message=[...session.messages].reverse().find(m=>m.role==='assistant'&&((m.observations||[]).length||(m.tools||[]).some(t=>marketLabels[t.name])));
  if(!message){$('#market-results').innerHTML='<p class="market-empty">选一个方向开始查询。结果包含具体观察、选品启发和来源。</p>';return;}
  const ids=new Set([...(message.tools||[]).map(t=>t.evidence_id),...(message.observations||[]).map(o=>o.evidence_id)]);
  const sources=session.evidence.filter(e=>ids.has(e.id)&&marketLabels[e.market_channel]);
  const observations=message.observations||[];
  const represented=new Set(observations.map(o=>o.evidence_id));
  const cards=observations.map(o=>{
    const source=sources.find(e=>e.id===o.evidence_id);if(!source)return '';
    return `<article class="market-observation"><div class="market-source">${esc(marketLabels[o.channel])} · ${esc(source.publisher||source.source_group)}</div><h3>${customerText(o.title)}</h3><p>${customerText(o.reading)}</p>${o.application?`<p class="market-application"><b>选品启发</b>${customerText(o.application)}</p>`:''}<div class="market-dates">来源日期：${esc(source.information_time)}<br>检索：${esc(new Date(source.fetched_at).toLocaleString('zh-CN'))}</div><details><summary>查看来源摘录</summary><blockquote>${esc(o.quote)}</blockquote>${o.period_quote?`<blockquote><b>统计期间原文</b><br>${esc(o.period_quote)}</blockquote>`:''}</details>${citations([o.evidence_id])}</article>`;
  }).join('');
  const extra=sources.filter(e=>e.kind==='external'&&!represented.has(e.id)).map(e=>`<button class="market-source-link" data-evidence="${esc(e.id)}">${esc(e.publisher||e.source_group)} · ${esc(e.title)} ↗</button>`).join('');
  const status=sources.filter(e=>e.kind==='gap').map(e=>`<p class="market-status">${esc(e.source_group)}：${esc(e.text)}</p>`).join('');
  const topics=[...new Set(sources.map(e=>e.focus).filter(Boolean))].join(' / ');
  $('#market-results').innerHTML=`<div class="market-result-heading">${esc(topics)}<small>本轮观察 · 来源摘要与模型解读</small></div><div class="market-observations">${cards}</div>${extra}${status}`;
}
document.querySelectorAll('[data-research]').forEach(button=>button.onclick=()=>{
  const channel=button.dataset.research, focus=$('#market-focus').value.trim(), platform=$('#social-platform').value;
  const name=channel==='social_trends'&&platform!=='auto'?$('#social-platform').selectedOptions[0].text+' ':'';
  chat(`查询${focus||'当前主营品类'}的${name}${marketLabels[channel]}，给出具体关键词、风格或场景、观察时间及来源，并分析选品启发。`,{channel,focus,platform});
});
function evidenceUse(e) {
  const observation=session?.messages.flatMap(m=>m.observations||[]).find(o=>o.evidence_id===e.id);
  if(observation) return `用于分析${observation.title}。`;
  if(e.kind==='gap') return '记录本次查询尚未取得的信息。';
  if(e.kind==='historical') return '查看历史审核决定及人工调整理由。';
  const topic=e.focus||'该品类';
  if(e.purpose==='search_interest' && /市场规模|market size/i.test(e.text||'') && !/Google Trends|搜索指数|搜索量|search interest/i.test(e.text||''))
    return `用于了解${topic}市场规模研究的覆盖范围与预测区间。`;
  const uses={search_interest:`用于查找${topic}的搜索关注度及关键词变化依据。`,
    social_trends:`用于分析${topic}的流行风格、搭配与使用场景。`,
    retail_observe:`用于比较${topic}的零售品类结构与推荐主题。`,
    regulations:'用于核对目标市场的产品安全、标签与认证要求。',
    trend:'用于分析品类需求与消费趋势。',logistics:'用于核对进口、清关与运输要求。',
    battery:'用于核对带电商品的包装与货运要求。',ip:'用于查找商标与专利核查途径。',
    holidays:'用于安排市场活动与履约时间。',exchange:'用于换算价格与估算结算金额。',
    peer_compare:'用于比较商品在同类中的参考价格与预测得分位置。',
    shop_compare:'用于比较店铺评分与历史命中率在同类店铺中的位置。'};
  if(uses[e.purpose]) return uses[e.purpose];
  if(e.title==='站内类目趋势') return '用于分析上架批次前的需求变化与当批供给情况。';
  if(e.title==='不对称决策代价') return '用于比较误放与误拒不同档位商品的代价。';
  if(e.scope==='shop') return '用于分析店铺评分、经营规模与历史命中表现。';
  if(e.scope==='product') return '用于核对商品上架时的属性与素材记录。';
  if(e.scope==='prediction') return '用于查看当前商品的预测得分与决定。';
  if(e.kind==='internal') return '用于核对商品、店铺及当前判断的依据。';
  return e.supports?`用于分析${e.supports}。`:'用于查阅与当前问题相关的公开资料。';
}
function showEvidence(id) {
  const e=session?.evidence.find(e=>e.id===id);if(!e)return;
  $('#evidence-title').textContent=`${e.id} · ${e.title}`.replace(/\b(?:V|Ver\.)\d+(?:\.\d+)*(?=$|[^a-z0-9])/gi,'模型分析');
  const url=/^https?:\/\//.test(e.source);
  const fields=[['类型',e.retrieval_method==='search_summary'?'公开来源摘要':evidenceLabels[e.kind]],['来源',url?`<a href="${esc(e.source)}" target="_blank" rel="noreferrer noopener">${esc(e.source)}</a>`:(/predictions\/v\d+/i.test(e.source)?'商品数据 · 模型分析':customerText(e.source))],['查询词',esc(e.query||'本地工具读取')],['信息时间',esc(e.information_time||'商品上架批次 / 随包文件口径')],['抓取 / 读取时间',esc(new Date(e.fetched_at).toLocaleString('zh-CN'))],['资料用途',customerText(evidenceUse(e))],['快照 SHA256',esc(e.sha256)]];
  $('#evidence-body').innerHTML=`<dl class="evidence-meta">${fields.map(([k,v])=>`<dt>${k}</dt><dd>${v}</dd>`).join('')}</dl><pre class="evidence-quote">${customerText(e.text)}</pre>`;showPanel('evidence-panel');$('#evidence-dialog').hidden=false;$('#evidence-dialog').scrollIntoView({block:'nearest'});
}
function showPanel(id) {
  document.querySelectorAll('.detail-scroll > [role="tabpanel"]').forEach(panel=>panel.hidden=panel.id!==id);
  document.querySelectorAll('[data-panel]').forEach(button=>{button.setAttribute('aria-selected',String(button.dataset.panel===id));button.tabIndex=button.dataset.panel===id?0:-1;});
  $('.detail-scroll').scrollTop=0;
}
document.querySelectorAll('[data-panel]').forEach(button=>button.onkeydown=e=>{
  if(!['ArrowLeft','ArrowRight','Home','End'].includes(e.key))return;
  e.preventDefault();const tabs=[...document.querySelectorAll('[data-panel]')],i=tabs.indexOf(button);
  const index=e.key==='Home'?0:e.key==='End'?tabs.length-1:(i+(e.key==='ArrowRight'?1:-1)+tabs.length)%tabs.length;
  showPanel(tabs[index].dataset.panel);tabs[index].focus();
});
document.addEventListener('click',e=>{
  const tab=e.target.closest('[data-panel]');if(tab)showPanel(tab.dataset.panel);
  const nav=e.target.closest('[data-scroll]');if(nav){
    const id=nav.dataset.scroll;
    if(['product-panel','decision-panel','market-panel','evidence-panel'].includes(id))showPanel(id);
    else if(id==='analysis-panel')$('#question').focus();
    else if(id==='catalogue'){setCatalogueOpen(true);$('#search').focus();}
  }
  const c=e.target.closest('[data-close]');if(c){const el=$('#'+c.dataset.close);if(el instanceof HTMLDialogElement)el.close();else el.hidden=true;}
  const a=e.target.closest('[data-evidence]');if(a)showEvidence(a.dataset.evidence);
  const i=e.target.closest('[data-item]');if(i){showPanel('product-panel');openItem(i.dataset.item);}
  const q=e.target.closest('[data-question]');if(q)chat(q.dataset.question);
});
$('#chat-form').onsubmit=e=>{e.preventDefault();chat($('#question').value);};
$('#question').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();chat(e.target.value);}};
$('#guide-btn').onclick=()=>$('#guide-dialog').showModal();
$('#filter').onchange=()=>{page=1;loadCases().catch(e=>toast(e.message));};
$('#search').oninput=()=>{clearTimeout(searchTimer);searchTimer=setTimeout(()=>{page=1;loadCases().catch(e=>toast(e.message));},250);};
$('#page-input').onchange=()=>{page=Math.max(1,Math.min(Number($('#page-input').value)||1,Math.ceil(total/30)||1));loadCases().catch(e=>toast(e.message));};
$('#prev').onclick=()=>{if(page>1){page--;loadCases().catch(e=>toast(e.message));}};
$('#next').onclick=()=>{if(page*30<total){page++;loadCases().catch(e=>toast(e.message));}};
$('#verify').onclick=async()=>{if(!session)return;try{const r=await api(`/api/sessions/${session.id}/verify`);toast(`${r.ok?'✓':'!'} ${r.message}${r.ok?`：${r.events} 条事件，${r.snapshots} 份快照`:''}`);}catch(e){toast(e.message);}};
$('#override-btn').onclick=()=>{if(!session)return;$('#evidence-options').innerHTML=session.evidence.filter(e=>!['historical','gap','search'].includes(e.kind)).map(e=>`<label class="check"><input type="checkbox" name="evidence" value="${e.id}">${e.id} · ${esc(e.title)}</label>`).join('');$('#override-dialog').showModal();};
$('#override-form').onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target);const payload=Object.fromEntries(f);payload.confirmed=f.has('confirmed');payload.evidence_ids=f.getAll('evidence');const button=e.target.querySelector('button[type=submit]');button.disabled=true;try{session=await api(`/api/sessions/${session.id}/override`,payload);$('#override-dialog').close();e.target.reset();render();toast('人工决定已追加，原始建议与历史记录均已保留。');}catch(error){toast(error.message);}finally{button.disabled=false;}};
window.addEventListener('hashchange',async()=>{const id=location.hash.slice(1);if(document.body.classList.contains('login-screen')||!/^[a-f0-9]{32}$/.test(id)||id===session?.id)return;if(busy){history.replaceState(null,'',`/#${session.id}`);toast('本轮分析完成后再切换会话。');return;}setBusy(true);try{session=await api('/api/sessions/'+id);render();await loadCases();}catch(e){toast(e.message);}finally{setBusy(false);}});
async function loadWorkspace(){try{await loadModelStatus();meta=await api('/api/meta');$('#total-items').textContent=meta.item_count.toLocaleString();$('#decision-counts').innerHTML=`${meta.prediction_counts['放行'].toLocaleString()} <em>/ ${meta.prediction_counts['驳回'].toLocaleString()}</em>`;$('#model-name').textContent='模型分析'+(meta.key_configured?' · 已连接':' · 待连接');$('#reason-options').innerHTML=meta.reasons.map(r=>`<option value="${r.code}">${r.code} · ${esc(r.name)}</option>`).join('');const result=await loadCases();const id=location.hash.slice(1);if(/^[a-f0-9]{32}$/.test(id)){session=await api('/api/sessions/'+id);render();await loadCases();}else if(result.items.length){await openItem(result.items[0].item_id);}setBusy(false);}catch(e){toast(e.message);}}

let loginProvider='deepseek';
function showLogin(){
  clearTimeout(modelTimer);
  session=null;
  document.body.classList.add('login-screen');
  $('#login-panel').hidden=false;
  $('#api-key').value='';
  $('#question').value='';
  document.querySelectorAll('dialog[open]').forEach(d=>d.close());
}
function selectProvider(provider){
  loginProvider=provider;
  const other=provider==='other';
  document.querySelectorAll('[data-provider]').forEach(b=>{const selected=b.dataset.provider===provider;b.setAttribute('aria-selected',String(selected));b.tabIndex=selected?0:-1;});
  $('#login-fields').setAttribute('aria-labelledby','provider-'+provider);
  $('#other-fields').hidden=!other;
  ['#api-base','#api-model'].forEach(id=>{$(id).disabled=!other;$(id).required=other;});
  $('#provider-note').textContent=other?'支持兼容 OpenAI Chat Completions、可输出 JSON 的接口。此模式不提供 DeepSeek 联网搜索。':'使用 DeepSeek 官方接口，默认模型 deepseek-flash。';
  $('#api-key').value='';
  $('#login-error').hidden=true;
}
document.querySelectorAll('[data-provider]').forEach(b=>{
  b.onclick=()=>selectProvider(b.dataset.provider);
  b.onkeydown=e=>{if(['ArrowLeft','ArrowRight','Home','End'].includes(e.key)){e.preventDefault();selectProvider(e.key==='Home'?'deepseek':e.key==='End'?'other':loginProvider==='deepseek'?'other':'deepseek');$('#provider-'+loginProvider).focus();}};
});
$('#login-form').onsubmit=async e=>{
  e.preventDefault();
  const button=$('#login-submit');
  button.disabled=true;button.textContent='正在验证连接…';$('#login-error').hidden=true;
  document.querySelectorAll('[data-provider]').forEach(b=>b.disabled=true);
  try{
    await api('/api/auth/login',{provider:loginProvider,api_key:$('#api-key').value,base_url:$('#api-base').value,model:$('#api-model').value});
    $('#api-key').value='';
    $('#login-panel').hidden=true;document.body.classList.remove('login-screen');
    await loadWorkspace();
  }catch(error){$('#login-error').textContent=error.message;$('#login-error').hidden=false;}
  finally{button.disabled=false;button.innerHTML='连接并登录 <span>↗</span>';document.querySelectorAll('[data-provider]').forEach(b=>b.disabled=false);}
};
$('#logout-btn').onclick=async()=>{
  const button=$('#logout-btn');button.disabled=true;button.textContent='正在退出…';
  try{await api('/api/auth/logout',{});location.replace('/');}
  catch(error){toast(error.message);button.disabled=false;button.textContent='退出登录';}
};
(async()=>{
  try{
    const status=await api('/api/auth/status');
    $('#env-path').textContent=status.env_path;
    $('#env-path-base').textContent=status.env_path_base;
    if(status.authenticated){$('#login-panel').hidden=true;document.body.classList.remove('login-screen');await loadWorkspace();}
    else showLogin();
  }catch(error){$('#login-error').textContent=error.message;$('#login-error').hidden=false;}
})();

async function loadModelStatus(){
  clearTimeout(modelTimer);
  const status=await api('/api/model/status');
  const job=status.job;
  const labels={preparing:'正在准备当前批次数据…',predicting:'正在计算排序与放行结果…',validating:'正在校验并载入结果…'};
  $('#model-run').disabled=job?.state==='running';
  $('#model-run-status').textContent=job?.state==='running'?(labels[job.phase]||'正在运行模型…'):job?.state==='failed'?job.error:status.ready?`${status.query_batches.join('、')} · ${status.query_count.toLocaleString()} 件商品 · 模型结果已载入`:'尚未生成主体结果，可点击更新。';
  if(job?.state==='running'){modelJobId=job.id;modelTimer=setTimeout(()=>loadModelStatus().catch(e=>toast(e.message)),4000);}
  else if(job?.state==='completed' && modelJobId===job.id){
    modelJobId=null;
    if(session){session=await api('/api/sessions/'+session.id);render();}
    await loadCases();
    toast('模型结果已更新。');
  }
}
$('#model-run').onclick=async()=>{
  $('#model-run').disabled=true;
  try{const job=await api('/api/model/run',{});modelJobId=job.id;await loadModelStatus();}
  catch(error){toast(error.message);$('#model-run').disabled=false;}
};
