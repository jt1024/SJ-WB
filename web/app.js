/* 资讯库前端：移动优先单页，无构建步骤 */
const state = { user: null, view: 'inbox', articles: [], categories: [], stats: {}, current: null, level: '3', digest: null };

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const catName = (code, list = state.categories) => (list.find(c => c.code === code) || {}).display_name || code || '未分类';
const usageName = { '': '未标注', todo: '要跟进', reference: '可参考', outdated: '已过时', doubt: '存疑' };

async function api(path, method = 'GET', body) {
  const r = await fetch(path, {
    method, credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body)
  });
  const data = await r.json().catch(() => ({}));
  if (r.status === 401) { showAuth(); throw new Error('请先登录'); }
  if (!r.ok) throw new Error(data.detail || data.error || ('HTTP ' + r.status));
  return data;
}

let toastTimer;
function toast(msg) {
  const t = $('#toast'); t.textContent = msg; t.hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.hidden = true; }, 3200);
}

function showView(name) {
  state.view = name;
  ['auth', 'inbox', 'article', 'digest', 'settings'].forEach(v => { $('#view-' + v).hidden = (v !== name); });
  document.querySelectorAll('#tabs button').forEach(b => b.classList.toggle('active', b.dataset.view === name));
  if (name === 'digest') loadDigests();
  if (name === 'settings') loadSettings();
}

function showAuth() {
  state.user = null; $('#tabs').hidden = true; $('#logoutBtn').hidden = true; $('#themeBtn').hidden = true; $('#who').textContent = '';
  showView('auth');
}

function filterParams() {
  const p = new URLSearchParams();
  ['fState:state', 'fCategory:category', 'fUsage:usage', 'fQuery:q'].forEach(pair => {
    const [id, key] = pair.split(':'); const v = $('#' + id).value.trim();
    if (v) p.set(key, v);
  });
  return p.toString();
}

function renderStats() {
  const s = state.stats || {};
  $('#statBar').innerHTML = [
    ['收录', s.total || 0], ['待读', s.unread || 0], ['消化率', Math.round((s.digest_rate || 0) * 100) + '%'],
    ['A 级来源', (s.tiers || {}).A || 0], ['规则降级', (s.ai_modes || {}).degraded || 0]
  ].map(([k, v]) => `<span class="stat"><b>${esc(v)}</b><span class="stat-label">${esc(k)}</span></span>`).join('');
}

function card(a) {
  const badges = [
    `<span class="badge tier">${esc(a.source_tier || 'C')} 级 · ${esc(a.adapter_code || 'none')}</span>`,
    `<span class="badge cat cat-${esc(a.category_code)}">${esc(catName(a.category_code))}</span>`,
    a.ai_mode === 'degraded' ? '<span class="badge warn">本地规则降级</span>' : '',
    a.status === 'needs_body' ? '<span class="badge warn">待补全正文</span>' : '',
    a.status === 'pending' ? '<span class="badge">处理中…</span>' : '',
    a.usage_tag === 'todo' ? '<span class="badge ok">要跟进</span>' : '',
    a.read_state === 'expired' ? '<span class="badge warn">已降级 · 进周报</span>' : ''
  ].filter(Boolean).join('');
  const patch = a.status === 'needs_body' ? `
    <div class="panel" style="margin-top:9px">
      <textarea data-role="patch-body" placeholder="自动抓取失败（${esc(a.adapter_code)}），在此粘贴原文正文后可重新分析"></textarea>
      <div class="row"><button data-action="patch" data-id="${a.id}">提交正文并重新分析</button></div>
    </div>` : '';
  const opts = Object.entries(usageName).map(([v, n]) =>
    `<option value="${v}" ${a.usage_tag === v ? 'selected' : ''}>${n}</option>`).join('');
  return `<div class="card cat-${esc(a.category_code)}" data-id="${a.id}">
    <div class="card-top">${badges}</div>
    <h3 data-action="open" data-id="${a.id}">${esc(a.title || a.raw_url)}</h3>
    <div class="verdict">${esc(a.one_line_verdict || '（处理中，稍后显示结论）')}</div>
    <div class="meta">来源 ${esc(a.source_platform || '-')} · 作者 ${esc(a.author || '未提供')}
      ｜原文日期 ${esc(a.original_published_at || '未提供')}（${esc(a.original_date_source || '-')}）
      ｜本站收录 ${esc((a.collected_at || '').slice(0, 16))} · 约 ${a.read_minutes || 0} 分钟</div>
    <div class="actions">
      <button data-action="triage" data-id="${a.id}" data-decision="now">现在读</button>
      <button data-action="triage" data-id="${a.id}" data-decision="queue">排队</button>
      <button data-action="triage" data-id="${a.id}" data-decision="drop">丢弃</button>
      <button data-action="open" data-id="${a.id}">详情</button>
      <select data-action="usage" data-id="${a.id}">${opts}</select>
    </div>${patch}</div>`;
}

function renderList() {
  const el = $('#articleList');
  el.innerHTML = state.articles.length ? state.articles.map(card).join('')
    : '<div class="empty">还没有资讯。把看到的分享链接粘到上方，剩下的交给系统。</div>';
}

/* 快照正文：先转义再解析受控 markdown 子集，杜绝原文 HTML 注入 */
function safeUrl(u) {
  return /^https?:\/\/[^\s<>"']+$/i.test(u) ? u : '';
}
function inlineMd(s) {
  return s
    .replace(/!\[([^\]]*)\]\(([^)\s]+)\)/g, (m, alt, url) => {
      const u = safeUrl(url);
      return u ? `<img src="${u}" alt="${alt}" loading="lazy" referrerpolicy="no-referrer">` : m;
    })
    .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (m, label, url) => {
      const u = safeUrl(url);
      return u ? `<a href="${u}" target="_blank" rel="noopener noreferrer">${label}</a>` : m;
    })
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
}
function renderMarkdown(text) {
  return String(text || '').split(/\n\s*\n/).map((block) => {
    const lines = block.split('\n').map(l => l.trim()).filter(Boolean);
    if (!lines.length) return '';
    if (lines[0] === '---') return '<hr>';
    if (lines.length === 1 && /^!\[[^\]]*\]\([^)]+\)$/.test(lines[0]))
      return `<figure>${inlineMd(esc(lines[0]))}</figure>`;
    const h = lines[0].match(/^(#{2,4})\s+(.+)$/);
    if (h) return `<h3>${inlineMd(esc(h[2]))}</h3>`;
    if (lines.every(l => /^[-*]\s+/.test(l)))
      return `<ul>${lines.map(l => `<li>${inlineMd(esc(l.replace(/^[-*]\s+/, '')))}</li>`).join('')}</ul>`;
    if (lines.every(l => /^>\s?/.test(l)))
      return `<blockquote>${lines.map(l => inlineMd(esc(l.replace(/^>\s?/, '')))).join('<br>')}</blockquote>`;
    return `<p>${lines.map(l => inlineMd(esc(l))).join('<br>')}</p>`;
  }).join('');
}

function renderDetail() {
  const a = state.current; if (!a) return;
  const lv = state.level;
  let body = `<div class="detail">
    <span class="badge cat cat-${esc(a.category_code)}">${esc(catName(a.category_code))}</span> <span class="badge tier">${esc(a.source_tier)} 级来源</span>
    ${a.ai_mode === 'degraded' ? '<span class="badge warn">本地规则降级，未调用大模型</span>' : ''}
    <h2>${esc(a.title || a.raw_url)}</h2>
    <p class="meta">作者 ${esc(a.author || '未提供')} ｜来源 ${esc(a.source_platform || '-')}
      ｜原文日期 <b>${esc(a.original_published_at || '未提供')}</b>（${esc(a.original_date_precision || '-')} / ${esc(a.original_date_source || '-')}）
      ｜本站收录 ${esc(a.collected_at)}</p>
    <div class="tabs">
      <button data-action="level" data-level="3" class="${lv === '3' ? 'active' : ''}">3 分钟</button>
      <button data-action="level" data-level="15" class="${lv === '15' ? 'active' : ''}">15 分钟</button>
      <button data-action="level" data-level="full" class="${lv === 'full' ? 'active' : ''}">深读原文</button>
    </div>`;
  body += `<div class="block"><h4>一句话结论</h4><p>${esc(a.one_line_verdict || '—')}</p><h4>摘要</h4><p>${esc(a.summary || '—')}</p></div>`;
  if (lv !== '3') body += `<div class="block"><h4>智能解读</h4><p>${esc(a.interpretation || '—')}</p>
    <p class="meta">用途标签 ${esc(usageName[a.usage_tag] || '未标注')} ｜标签 ${esc((JSON.parse(a.tags || '[]') || []).join(' / ') || '—')}
    ｜模型 ${esc(a.ai_provider_code || '-')} / ${esc(a.ai_model_id || '-')} ｜prompt ${esc(a.prompt_version || '-')}</p></div>`;
  if (lv === 'full') {
    const md = a.content_markdown || '';
    const imgs = (md.match(/!\[/g) || []).length;
    body += `<div class="block"><div class="snapshot-head"><h4>原文全文（本站快照）</h4>
      <span class="meta">快照 v${esc(a.snapshot_version || 1)} ｜约 ${md.length} 字${imgs ? ' ｜' + imgs + ' 张图' : ''}</span></div>
      <article class="prose">${md ? renderMarkdown(md) : '<p class="empty">暂无正文，请返回补录</p>'}</article>
      <div class="row"><button data-action="refetch" data-id="${a.id}">重新抓取原文快照</button>
        <span class="hint">只刷新正文排版，不重算摘要与解读</span></div></div>`;
  }
  body += `<div class="row"><button class="primary" data-action="markDone" data-id="${a.id}">标记已读</button>
    <button data-action="recompute" data-id="${a.id}">手动重算这条</button>
    <a href="${esc(a.raw_url)}" target="_blank" rel="noopener"><button>打开原文链接</button></a></div></div>`;
  $('#articleDetail').innerHTML = body;
}

async function openArticle(id) {
  state.current = await api('/api/articles/' + id); state.level = '3';
  renderDetail(); showView('article');
}

async function refresh() {
  if (!state.user) return;
  try {
    state.stats = await api('/api/stats'); renderStats();
    if (state.view === 'inbox') {
      const draft = document.querySelector('[data-role=patch-body]');
      if (!draft || !draft.value) { state.articles = await api('/api/articles?' + filterParams()); renderList(); }
    }
  } catch (e) { /* 忽略轮询瞬时错误 */ }
}

async function boot() {
  $('#tabs').hidden = false; $('#logoutBtn').hidden = false;
  const themeBtn = $('#themeBtn');
  if (themeBtn) { themeBtn.hidden = false; themeBtn.textContent = document.documentElement.dataset.theme === 'dark' ? '亮色' : '暗色'; }
  $('#who').textContent = state.user.username + (state.user.role === 'admin' ? '（管理员）' : '');
  state.categories = await api('/api/categories');
  $('#fCategory').innerHTML = '<option value="">全部分类</option>' +
    state.categories.map(c => `<option value="${esc(c.code)}">${esc(c.display_name)}</option>`).join('');
  const health = await api('/api/health').catch(() => ({}));
  $('#modeBadge').textContent = health.model_mode === 'model' ? '模型已配置' : '本地规则降级模式';
  $('#modeBadge').className = 'badge ' + (health.model_mode === 'model' ? 'ok' : 'warn');
  showView('inbox'); await refresh();
}

async function loadDigests() {
  const list = await api('/api/digests');
  $('#digestList').innerHTML = list.length ? list.map(d => `<div class="card">
    <div class="card-top"><span class="badge">${esc(d.send_status)}</span></div>
    <h3>${esc(d.period_start.slice(0, 10))} — ${esc(d.period_end.slice(0, 10))}</h3>
    <div class="meta">渠道 ${esc((JSON.parse(d.channels || '[]') || []).join(' / ') || '未发送')} ｜${esc(d.sent_at || '未发送')}</div>
    <div class="actions"><button data-action="openDigest" data-id="${d.id}">查看内容</button>
    <button data-action="sendDigest" data-id="${d.id}">立即发送</button></div></div>`).join('')
    : '<div class="empty">还没有周报。</div>';
}

async function loadSettings() {
  const [models, channels, review, p0] = await Promise.all([
    api('/api/models'), api('/api/channels'), api('/api/categories/review'), api('/api/p0').catch(() => null)
  ]);
  $('#modelList').innerHTML = models.map(m => `<div class="card">
    <div class="card-top"><span class="badge ${m.enabled ? 'ok' : ''}">${m.enabled ? '启用中' : '停用'}</span>
      <span class="badge tier">${esc(m.protocol)}</span></div>
    <h3>${esc(m.provider_code)} / ${esc(m.model_id || '—')}</h3>
    <div class="meta">${esc(m.base_url || '本地规则')} ｜密钥 ${m.has_key ? '已配置' : '未配置'} ｜能力 ${esc(JSON.stringify(m.capabilities))}</div>
    <div class="actions"><button data-action="delModel" data-code="${esc(m.provider_code)}">删除</button></div></div>`).join('')
    || '<div class="empty">尚未配置模型。</div>';
  $('#channelList').innerHTML = channels.map(c => `<div class="card">
    <div class="card-top"><span class="badge ${c.enabled && c.user_enabled ? 'ok' : ''}">${c.enabled && c.user_enabled ? '已启用' : '未启用'}</span></div>
    <h3>${esc(c.label)}</h3><div class="meta">${c.configured ? '配置已保存（密钥不回显）' : '未配置'} ｜${esc(c.code)}</div></div>`).join('');

  const opts = state.categories.map(c => `<option value="${esc(c.code)}">${esc(c.display_name)}</option>`).join('');
  const rows = review.distribution.map(d => `<tr><td>${esc(d.name)}</td><td>${d.n}</td>
    <td><select id="map_${esc(d.code)}">${state.categories.map(c =>
      `<option value="${esc(c.code)}" ${c.code === d.code ? 'selected' : ''}>${esc(c.display_name)}</option>`).join('')}</select></td></tr>`).join('');
  $('#reviewBox').innerHTML = `<p>共 <b>${review.total}</b> 篇，已积累 <b>${review.weeks}</b> 周，未归类占比 <b>${Math.round(review.other_ratio * 100)}%</b>。
    触发条件：${review.triggered ? '<span class="badge warn">' + esc(review.triggers.join('；')) + '</span>' : '尚未触发（100 篇 / 8 周 / 未归类 > 15%）'}</p>
    <table><thead><tr><th>分类</th><th>篇数</th><th>替换为</th></tr></thead><tbody>${rows || '<tr><td colspan="3">暂无数据</td></tr>'}</tbody></table>
    <p class="hint">替换只更新分类码，不调用模型、不改动摘要与解读文本；可逆。</p>
    <div class="row"><button class="primary" data-action="applyReview">应用映射替换</button>
    <input id="rollbackId" placeholder="run_id（用于回滚）" style="width:210px">
    <button data-action="rollback">回滚</button></div>
    <p class="hint">AI 提议的新类目：${esc(review.suggestions.map(s => s.name + '(' + s.n + ')').join('、') || '暂无')}</p>`;

  if (p0) {
    const s = p0.summary;
    $('#p0Box').innerHTML = `<p>样本 ${s.total} 条，可提取正文 <b>${s.body_ok}</b> 条；
      字段可获取率：标题 ${Math.round(s.field_rates.title * 100)}%、正文 ${Math.round(s.field_rates.body * 100)}%、
      原文日期 ${Math.round(s.field_rates.published_at * 100)}%、作者 ${Math.round(s.field_rates.author * 100)}%。</p>
      <table><thead><tr><th>来源</th><th>分级</th><th>正文字数</th><th>说明</th></tr></thead><tbody>
      ${p0.rows.map(r => `<tr><td>${esc(r.group)}</td><td>${esc(r.tier)}</td><td>${r.body_chars ?? 0}</td><td>${esc(r.reason || r.status || '')}</td></tr>`).join('')}
      </tbody></table>`;
  } else $('#p0Box').textContent = '尚未运行 P0 实测（python scripts/p0_probe.py）。';
}

const actions = {
  async login() { const u = $('#authUser').value.trim(), p = $('#authPass').value;
    try { state.user = await api('/api/auth/login', 'POST', { username: u, password: p }); await boot(); toast('登录成功'); } catch (e) { toast(e.message); } },
  async register() { const u = $('#authUser').value.trim(), p = $('#authPass').value;
    try { const r = await api('/api/auth/register', 'POST', { username: u, password: p }); state.user = r.user; await boot(); toast('注册成功'); } catch (e) { toast(e.message); } },
  async logout() { await api('/api/auth/logout', 'POST', {}); showAuth(); },
  toggleTheme() {
    const cur = document.documentElement.dataset.theme === 'dark' ? 'dark' : '';
    const next = cur === 'dark' ? '' : 'dark';
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem('theme', next); } catch (e) {}
    const btn = $('#themeBtn'); if (btn) btn.textContent = next === 'dark' ? '亮色' : '暗色';
  },
  async add() { const input = $('#urlInput'), url = input.value.trim(); if (!url) return toast('请先粘贴链接');
    try { const r = await api('/api/articles', 'POST', { url }); input.value = '';
      toast(r.duplicate ? '这条已收录过' : '已收录，正在后台解析'); await refresh(); } catch (e) { toast(e.message); } },
  async open(el) { await openArticle(el.dataset.id); },
  back() { showView('inbox'); refresh(); },
  async triage(el) { await api(`/api/articles/${el.dataset.id}/triage`, 'POST', { decision: el.dataset.decision }); toast('已分流'); refresh(); },
  async markDone(el) { await api(`/api/articles/${el.dataset.id}/done`, 'POST', {}); toast('已标记已读'); showView('inbox'); refresh(); },
  async recompute(el) { const r = await api(`/api/articles/${el.dataset.id}/recompute`, 'POST', {}); toast(r.error || '已加入手动重算队列'); },
  async refetch(el) {
    toast('正在重新抓取原文快照…');
    const r = await api(`/api/articles/${el.dataset.id}/refetch`, 'POST', {});
    if (r.error) return toast(r.error);
    await openArticle(el.dataset.id); state.level = 'full'; renderDetail();
    toast(`快照已更新（${r.chars} 字 / ${r.images} 张图），摘要与解读未改动`);
  },
  async patch(el) { const box = el.closest('.card').querySelector('[data-role=patch-body]');
    const body = box.value.trim(); if (!body) return toast('请粘贴正文');
    await api(`/api/articles/${el.dataset.id}/body`, 'POST', { body }); toast('已提交，正在重新分析'); refresh(); },
  level(el) { state.level = el.dataset.level; renderDetail(); },
  async preview() { const d = await api('/api/digests/preview', 'POST', {}); state.digest = d;
    $('#digestText').textContent = d.content;
    $('#digestActions').innerHTML = `<div class="row"><button class="primary" data-action="sendDigest" data-id="${d.id}">立即发送到已启用渠道</button>
      <span class="hint">自动生成时按用户错峰 ${d.send_after ? '（计划 ' + esc(d.send_after) + '）' : '（预览模式不排队）'}</span></div>`;
    toast('已生成本期周报草稿'); },
  async openDigest(el) { const d = await api('/api/digests/' + el.dataset.id); $('#digestText').textContent = d.content;
    $('#digestActions').innerHTML = `<button class="primary" data-action="sendDigest" data-id="${d.id}">立即发送</button>`; },
  async sendDigest(el) { const r = await api(`/api/digests/${el.dataset.id}/send`, 'POST', {});
    toast(r.send_status === 'sent' ? '周报已发送' : ('发送未完成：' + (r.channels || '请检查渠道配置'))); loadDigests(); },
  async saveModel() { await api('/api/models', 'POST', {
      provider_code: $('#mCode').value.trim(), protocol: $('#mProtocol').value,
      base_url: $('#mBase').value.trim(), model_id: $('#mModel').value.trim(),
      api_key: $('#mKey').value, cost_hint: $('#mCost').value.trim(), enabled: true,
      capabilities: { json_mode: true, max_context: 32000 }
    }); $('#mKey').value = ''; toast('模型已保存并设为全局启用'); loadSettings(); },
  async testModel() { const r = await api('/api/models/test', 'POST', {}); toast(r.ok ? ('模型连通正常：' + (r.sample || '')) : (r.error || r.note)); },
  async delModel(el) { if (!confirm('删除该模型条目？')) return; await api('/api/models/' + encodeURIComponent(el.dataset.code), 'DELETE'); loadSettings(); },
  async saveFeishu() { await api('/api/channels/feishu/config', 'POST', { enabled: true,
      config: { webhook: $('#chFeishu').value.trim(), secret: $('#chFeishuSecret').value.trim() } }); toast('飞书配置已保存'); loadSettings(); },
  async testFeishu() { const r = await api('/api/channels/feishu/test', 'POST', {}); toast(r.ok ? r.detail : r.error); },
  async saveEmail() { await api('/api/channels/email/config', 'POST', { enabled: true,
      config: { host: $('#chHost').value.trim(), port: $('#chPort').value.trim(), user: $('#chUser').value.trim(),
        password: $('#chPass').value, from: $('#chFrom').value.trim(), to: $('#chTo').value.trim(), use_tls: 'ssl' } });
    toast('邮件配置已保存'); loadSettings(); },
  async testEmail() { const r = await api('/api/channels/email/test', 'POST', {}); toast(r.ok ? r.detail : r.error); },
  async applyReview() { const mapping = {};
    state.categories.forEach(c => { const sel = $('#map_' + c.code); if (sel && sel.value !== c.code) mapping[c.code] = sel.value; });
    if (!Object.keys(mapping).length) return toast('没有需要替换的分类');
    const r = await api('/api/categories/apply', 'POST', { mapping });
    toast(`已替换 ${r.changed} 条，run_id=${r.run_id}`); $('#rollbackId').value = r.run_id; },
  async rollback() { const r = await api('/api/categories/rollback', 'POST', { run_id: $('#rollbackId').value.trim() });
    toast(r.ok ? `已回滚 ${r.restored} 组映射` : r.error); }
};

document.addEventListener('click', async (e) => {
  const tab = e.target.closest('#tabs button[data-view]');
  if (tab) { showView(tab.dataset.view); return; }
  const el = e.target.closest('[data-action]');
  if (!el || ['INPUT', 'SELECT', 'TEXTAREA'].includes(el.tagName)) return;
  const fn = actions[el.dataset.action];
  if (!fn) return;
  try { await fn(el); } catch (err) { toast(err.message); }
});

document.addEventListener('change', async (e) => {
  const el = e.target;
  if (el.dataset.action === 'usage') {
    try { await api(`/api/articles/${el.dataset.id}/usage`, 'POST', { tag: el.value }); toast('用途标签已更新'); refresh(); }
    catch (err) { toast(err.message); }
  } else if (['fState', 'fCategory', 'fUsage', 'fQuery'].includes(el.id)) refresh();
});

$('#urlInput').addEventListener('keydown', (e) => { if (e.key === 'Enter') actions.add(); });

(async function init() {
  try { state.user = await api('/api/me'); await boot(); }
  catch (e) { showAuth(); }
  setInterval(refresh, 4000);
})();
