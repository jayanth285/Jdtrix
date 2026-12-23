const $ = s => document.querySelector(s);
let S = null, seen = '', draft = null, month = new Date(), filter = 'all', brandFilter = 0;

/* ---------- helpers: text always goes in as text, never as HTML ---------- */
function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'style') el.style.cssText = v;
    else if (k === 'value' || k === 'checked' || k === 'muted') el[k] = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  el.append(...kids.flat(9).filter(k => k != null && k !== false));
  if (tag === 'select' && props && props.value != null) el.value = props.value;
  return el;
}
const ICONS = {
  home: '<path d="M4 11l8-7 8 7v8a1 1 0 0 1-1 1h-4v-6H9v6H5a1 1 0 0 1-1-1z"/>', cal: '<rect x="4" y="5" width="16" height="15" rx="2"/><path d="M4 10h16M8 3v4M16 3v4"/>',
  posts: '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M8 9h8M8 13h8M8 17h4"/>', brand: '<path d="M4 12V5a1 1 0 0 1 1-1h7l8 8-8 8z"/><circle cx="8.5" cy="8.5" r="1"/>',
  link: '<path d="M10 14a4 4 0 0 0 6 0l3-3a4 4 0 0 0-6-6l-1 1M14 10a4 4 0 0 0-6 0l-3 3a4 4 0 0 0 6 6l1-1"/>', pulse: '<path d="M3 12h4l3-7 4 14 3-7h4"/>',
  gear: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>', plus: '<path d="M12 5v14M5 12h14"/>', x: '<path d="M6 6l12 12M18 6L6 18"/>',
  help: '<circle cx="12" cy="12" r="8.5"/><path d="M9.7 9.5a2.4 2.4 0 1 1 3.3 2.2c-.7.3-1 .8-1 1.600M12 16.400v.1"/>',
  left: '<path d="M15 5l-7 7 7 7"/>', right: '<path d="M9 5l7 7-7 7"/>', moon: '<path d="M20 14A8 8 0 1 1 10 4a6.5 6.5 0 0 0 10 10z"/>', up: '<path d="M12 16V5M7 10l5-5 5 5M5 19h14"/>',
  wand: '<path d="M4 20L15 9M17 3v4M15 5h4M20 11v3M18.5 12.500h3"/>', facebook: '<path fill="currentColor" stroke="none" d="M13.6 21v-7.600h2.700l.5-3.200h-3.200V8.200c0-.9.4-1.7 1.8-1.700h1.500V3.700S15.7 3.5 14.4 3.500c-2.7 0-4.2 1.6-4.2 4.300v2.400H7.300v3.200h2.900V21z"/>',
  instagram: '<rect x="4" y="4" width="16" height="16" rx="5"/><circle cx="12" cy="12" r="3.6"/><circle cx="16.5" cy="7.5" r=".6"/>', fit: '<path d="M9 4H4v5M15 4h5v5M9 20H4v-5M15 20h5v-5"/>', film: '<rect x="4" y="5" width="16" height="14" rx="2"/><path d="M10 9l5 3-5 3z"/>'
};
function icon(n) { const t = document.createElement('template'); t.innerHTML = `<svg class="i" viewBox="0 0 24 24" aria-hidden="true">${ICONS[n]}</svg>`; return t.content.firstChild; }
const btn = (text, onclick, cls = '', ic) => h('button', { type: 'button', class: 'btn ' + cls, onclick }, ic && icon(ic), text);
const ibtn = (label, ic, onclick, cls = '') => h('button', { type: 'button', class: 'btn icon sm quiet ' + cls, 'aria-label': label, title: label, onclick }, icon(ic));
const field = (label, input, hint) => h('label', { class: 'f' }, label, input, hint && h('small', {}, hint));
function toast(text, bad) { const t = h('div', { class: 'toast' + (bad ? ' bad' : '') }, text); const box = $('#toasts'); box.append(t); if (box.showPopover) { if (box.matches(':popover-open')) box.hidePopover(); box.showPopover(); } setTimeout(() => t.remove(), bad ? 8000 : 3500); }
async function call(method, url, data, raw) {
  const o = { method, headers: { 'X-Jdtrix': '1' } };
  if (data instanceof Blob) { o.body = data; o.headers['Content-Type'] = data.type || 'application/octet-stream'; }
  else if (data !== undefined) { o.body = JSON.stringify(data); o.headers['Content-Type'] = 'application/json'; }
  let r;
  try { r = await fetch(url, o); } catch { throw new Error('Jdtrix is not running. Start it again, then reload this page.'); }
  if (!r.ok) {
    const d = (await r.json().catch(() => ({}))).detail;
    throw new Error(Array.isArray(d) ? d.map(e => `${e.loc.at(-1).toString().replaceAll('_', ' ')}: ${e.msg}`).join('. ') : d || `Something went wrong (${r.status})`);
  }
  return raw ? r : r.json();
}
const act = fn => async e => {      // buttons: disabled while working, errors shown
  const b = e?.currentTarget; if (b) b.disabled = true;
  try { await fn(e); } catch (x) { toast(x.message, true); } finally { if (b) b.disabled = false; }
};
const brand = id => S.brands.find(b => b.id === id), chan = id => S.channels.find(c => c.id === id);
const fmt = (d, o) => new Intl.DateTimeFormat(undefined, o).format(new Date(d));
const day = d => fmt(d, { weekday: 'short', day: 'numeric', month: 'short' }), time = d => fmt(d, { hour: 'numeric', minute: '2-digit' }), when = d => d ? `${day(d)}, ${time(d)}` : 'No date';
const same = (a, b) => new Date(a).toDateString() === new Date(b).toDateString();
const local = d => { d = new Date(d); return new Date(d - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 16); };
const title = p => p.title || p.caption.split('\n')[0] || 'Untitled post';
const STATUS = { draft: ['Draft', ''], scheduled: ['Scheduled', 'info'], publishing: ['Sending', 'warn'], published: ['Published', 'ok'], practice: ['Practice run', 'info'], attention: ['Needs attention', 'bad'] };
const DSTATUS = { queued: ['Waiting', 'info'], publishing: ['Sending', 'warn'], published: ['Published', 'ok'], simulated: ['Practice run, not posted', 'info'], failed: ['Failed', 'bad'], missed: ['Missed', 'bad'], unsure: ['Checking', 'warn'] };
const pic = m => `/files/media/${m.id}?v=${m.bytes}`;      // a new file never shows an older cached one
const pill = ([t, c]) => h('span', { class: 'pill ' + c }, t);
const thumb = (p, sq) => { const m = p.media[0]; return !m ? h('span', { class: 'thumb' + (sq ? ' sq' : '') }, icon('posts')) : m.kind === 'video' ? h('span', { class: 'thumb' }, icon('film')) : h('img', { class: 'thumb', src: pic(m), alt: '', loading: 'lazy' }); };
const kinds = p => [...new Set((p.deliveries.length ? p.deliveries.map(d => d.kind) : p.channel_ids.map(i => chan(i)?.kind)).filter(Boolean))].map(k => icon(k));

function dialog(head, body, foot, wide) {
  const d = h('dialog', { class: wide ? 'wide' : '', 'aria-label': head, onclose: () => { d.remove(); render(); } },
    h('div', { class: 'dh' }, h('h2', {}, head), ibtn('Close', 'x', () => d.close())), h('div', { class: 'db' }, body), foot && h('div', { class: 'df' }, foot));
  document.body.append(d); d.showModal(); return d;
}
function ask(head, text, yes, fn, danger) {
  const d = dialog(head, h('p', {}, text), [btn('Cancel', () => d.close()), btn(yes, act(async () => { await fn(); d.close(); }), danger ? 'danger' : 'primary')]);
}

/* ---------- shell ---------- */
const VIEWS = { overview: ['Overview', 'home', overview], design: ['Design', 'wand', designPage], calendar: ['Calendar', 'cal', calendar], posts: ['Posts', 'posts', posts], brands: ['Brands', 'brand', brands], accounts: ['Accounts', 'link', accounts], activity: ['Activity', 'pulse', activity], settings: ['Settings', 'gear', settings], help: ['Help', 'help', help] };
const route = () => location.hash.slice(2) || 'overview', go = r => { location.hash = '#/' + r; };
async function refresh(force) {
  const s = await call('GET', '/api/state'), key = JSON.stringify({ ...s, now: 0 });
  S = s;
  const typing = !force && $('#main').contains(document.activeElement) && document.activeElement.matches('input,textarea,select');
  if ((key !== seen && !typing) || force) { seen = key; if (!$('dialog') && (force || !['compose', 'design'].includes(route()))) render(); else shell(); }
}
function shell() {
  const r = route(), bad = S.posts.filter(p => p.status === 'attention').length, lost = S.channels.filter(c => c.status !== 'connected').length;
  const mode = S.settings.paused ? 'paused' : S.settings.practice ? 'practice' : 'on';
  $('#side').replaceChildren(h('div', { class: 'logo' }, h('img', { src: 'mark.svg', alt: '' }), 'Jdtrix'), btn('New post', () => compose(), 'primary', 'plus'),
    ...Object.entries(VIEWS).map(([k, [t, i]]) => h('a', { class: 'nav', href: '#/' + k, 'aria-current': r === k && 'page' }, icon(i), t, k === 'posts' && bad ? h('span', { class: 'count' }, bad) : k === 'accounts' && lost ? h('span', { class: 'count' }, lost) : null)),
    h('div', { class: 'foot' }, h('div', { class: 'live ' + mode }, h('i'), { on: 'Publishing is on', practice: 'Practice mode', paused: 'Publishing paused' }[mode]),
      h('div', { class: 'row between' }, h('span', { class: 'small soft' }, 'Version ' + S.version), ibtn('Switch light or dark', 'moon', () => { const t = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'; document.documentElement.dataset.theme = t; localStorage.setItem('theme', t); }))));
  $('#banner').replaceChildren(...(S.settings.paused ? [h('div', { class: 'warn' }, 'Publishing is paused. Nothing will be sent.', h('button', { onclick: act(() => setting({ paused: false })) }, 'Resume'))]
    : S.settings.practice && S.brands.length ? [h('div', {}, 'Practice mode: posts run through the full schedule, but nothing goes online.', h('button', { onclick: goLive }, 'Go live'))] : []));
}
function render() {
  if (!S) return; shell();
  const r = route(), m = $('#main');
  if (!S.brands.length && (r === 'overview' || !(r in VIEWS) && r !== 'compose')) { m.replaceChildren(welcome()); return; }
  if (!S.brands.length && ['design', 'compose'].includes(r)) { m.replaceChildren(h('p', { class: 'soft' }, 'Opening…')); starter().then(render, x => toast(x.message, true)); return; }
  document.title = (VIEWS[r]?.[0] || 'New post') + ' · Jdtrix';
  if (r === 'compose') { draft ? composer(m) : compose(); return; }
  m.replaceChildren(...[(VIEWS[r] || VIEWS.overview)[2]()].flat());
}
const STARTER = 'My brand';
let making = null;
function starter() {      // a placeholder brand, so designing and writing work straight away
  return making ||= (async () => { try { if (!S.brands.length) { await call('POST', '/api/brands', { name: STARTER }); S = await call('GET', '/api/state'); } } finally { making = null; } })();
}
const starterNote = b => b.name === STARTER && h('div', { class: 'note row wrap' }, h('span', { class: 'grow' }, 'This uses a placeholder brand. Add your business name, colours and logo when you are ready.'), btn('Add my details', () => brandForm(b), 'sm'));
async function setting(o) { await call('PUT', '/api/settings', o); await refresh(true); }
function goLive() {
  const n = S.posts.filter(p => p.deliveries.some(d => d.status === 'queued' && !chan(d.channel_id)?.demo)).length;
  if (!S.channels.some(c => !c.demo && c.status === 'connected')) { toast('Connect your Facebook or Instagram account first.', true); go('accounts'); return; }
  ask('Go live?', `Posts will be published for real on your connected accounts.${n ? ` ${n} scheduled post${n > 1 ? 's' : ''} will go out at the planned time.` : ''}`, 'Go live', () => setting({ practice: false }));
}
const head = (t, sub, ...right) => h('div', { class: 'head' }, h('div', {}, h('h1', {}, t), sub && h('p', {}, sub)), h('div', { class: 'row wrap' }, right));
const empty = (t, p, b) => h('div', { class: 'empty' }, h('h2', {}, t), h('p', {}, p), b);
const line = p => h('button', { class: 'item', onclick: () => detail(p.id) }, thumb(p), h('span', { class: 'grow' }, h('b', {}, title(p)),
  h('span', { class: 'row small soft' }, h('i', { class: 'dot', style: `background:${brand(p.brand_id).primary_color}` }), `${brand(p.brand_id).name} · ${when(p.scheduled_at)}`)), h('span', { class: 'row soft' }, kinds(p)), pill(STATUS[p.status]));

/* ---------- pages ---------- */
function welcome() {
  return h('div', { class: 'hello' }, h('h1', {}, 'Your posts, planned and published from your own computer.'),
    h('p', {}, 'Design a post, pick a time, and Jdtrix sends it to Facebook and Instagram. Your accounts and files stay on this computer.'),
    h('div', { class: 'row wrap' }, btn('Write a post', () => compose(), 'primary'), btn('Design an image', () => go('design'), '', 'wand'), btn('Add your brand', () => brandForm()), btn('Explore with a sample brand', act(async () => { await call('POST', '/api/sample'); await refresh(true); }))),
    h('p', { class: 'small' }, 'Practice mode is on, so nothing can go online until you choose to go live. ', h('a', { href: '#/help' }, 'How Jdtrix works')));
}
function overview() {
  const now = Date.now(), up = S.posts.filter(p => p.status === 'scheduled').sort((a, b) => a.scheduled_at.localeCompare(b.scheduled_at)), bad = S.posts.filter(p => p.status === 'attention');
  const wk = up.filter(p => new Date(p.scheduled_at) - now < 7 * 864e5).length, pub = S.posts.filter(p => p.deliveries.some(d => d.status === 'published' && now - new Date(d.done_at) < 30 * 864e5)).length;
  const stat = (n, t, f, c) => h('a', { href: '#/posts', class: c, onclick: () => { filter = f; } }, h('b', { class: 'num' }, n), h('span', { class: 'soft' }, t));
  const todo = [S.brands.some(b => b.name === STARTER) && ['Add your brand details', 'Your business name, colours and logo.', 'brands'], !S.channels.some(c => !c.demo) && ['Connect Facebook and Instagram', 'Link your own accounts so posts can be published.', 'accounts'], S.channels.some(c => !c.demo && c.status === 'connected' && !c.brand_id) && ['Link your accounts to a brand', 'Each account publishes for one brand.', 'accounts'], S.channels.some(c => c.status !== 'connected') && ['Reconnect an account', 'One or more accounts have lost access.', 'accounts']].filter(Boolean);
  return [head('Overview', fmt(now, { weekday: 'long', day: 'numeric', month: 'long' })),
    h('div', { class: 'card stats' }, stat(wk, 'Going out in 7 days', 'scheduled'), stat(S.posts.filter(p => p.status === 'draft').length, 'Drafts', 'draft'), stat(pub, 'Published in 30 days', 'published'), stat(bad.length, 'Need attention', 'attention', bad.length ? 'bad' : '')),
    h('div', { class: 'two' }, h('div', { class: 'stack gap' },
      bad.length ? h('section', { class: 'card' }, h('div', { class: 'top' }, h('h2', {}, 'Needs attention')), bad.slice(0, 5).map(line)) : null,
      h('section', { class: 'card' }, h('div', { class: 'top' }, h('h2', {}, 'Coming up'), h('a', { href: '#/calendar' }, 'Open calendar')), up.length ? up.slice(0, 7).map(line) : empty('Nothing scheduled', 'Write a post and choose when it goes out.', btn('New post', () => compose(), 'primary')))),
    h('div', { class: 'stack gap' }, todo.length ? h('section', { class: 'card' }, h('div', { class: 'top' }, h('h2', {}, 'Next steps')), todo.map(([t, d, r]) => h('button', { class: 'item', onclick: () => go(r) }, h('span', { class: 'grow' }, h('b', {}, t), h('span', { class: 'small soft' }, d)), icon('right')))) : null,
      h('section', { class: 'card' }, h('div', { class: 'top' }, h('h2', {}, 'Recent activity'), h('a', { href: '#/activity' }, 'See all')), S.events.length ? S.events.slice(0, 6).map(event) : empty('Nothing yet', 'What Jdtrix does will be listed here.'))))];
}
const event = e => h('div', { class: 'item' }, h('i', { class: 'dot', style: `background:var(--${{ ok: 'ok', error: 'bad', warn: 'warn' }[e.level] || 'info'})` }), h('div', { class: 'grow' }, h('div', {}, e.message), h('div', { class: 'small soft' }, when(e.at))));
function activity() { return [head('Activity', 'Everything Jdtrix has done, newest first.'), h('section', { class: 'card' }, S.events.length ? S.events.map(event) : empty('Nothing yet', 'Publishing results and account changes will be listed here.'))]; }
function posts() {
  const list = S.posts.filter(p => (filter === 'all' || p.status === filter) && (!brandFilter || p.brand_id === brandFilter));
  return [head('Posts', `${S.posts.length} in total`, brandSelect()),
    h('div', { class: 'seg', style: 'margin-bottom:16px;flex-wrap:wrap' }, [['all', 'All'], ...Object.entries(STATUS).map(([k, [t]]) => [k, t])].map(([k, t]) => h('button', { 'aria-pressed': String(filter === k), onclick: () => { filter = k; render(); } }, t))),
    h('section', { class: 'card' }, list.length ? list.map(line) : empty('No posts here', filter === 'all' ? 'Your first post is a click away.' : 'Try another filter.', filter === 'all' && btn('New post', () => compose(), 'primary')))];
}
const brandSelect = () => S.brands.length > 1 && h('select', { 'aria-label': 'Brand', style: 'width:auto', value: brandFilter, onchange: e => { brandFilter = +e.target.value; render(); } }, h('option', { value: 0 }, 'All brands'), S.brands.map(b => h('option', { value: b.id }, b.name)));
function calendar() {
  const first = new Date(month.getFullYear(), month.getMonth(), 1), start = new Date(first); start.setDate(1 - (first.getDay() + 6) % 7);
  const weeks = Math.ceil(((first.getDay() + 6) % 7 + new Date(first.getFullYear(), first.getMonth() + 1, 0).getDate()) / 7);
  const shift = n => { month = new Date(month.getFullYear(), month.getMonth() + n, 1); render(); };
  const days = Array.from({ length: weeks * 7 }, (_, i) => new Date(start.getFullYear(), start.getMonth(), start.getDate() + i));
  const cell = d => {
    const list = S.posts.filter(p => p.scheduled_at && same(p.scheduled_at, d) && (!brandFilter || p.brand_id === brandFilter)).sort((a, b) => a.scheduled_at.localeCompare(b.scheduled_at));
    const el = h('div', { class: `day${d.getMonth() !== month.getMonth() ? ' out' : ''}${same(d, Date.now()) ? ' today' : ''}`, ondragover: e => { e.preventDefault(); el.classList.add('over'); }, ondragleave: () => el.classList.remove('over'),
      ondrop: act(async e => { e.preventDefault(); el.classList.remove('over'); const p = S.posts.find(x => x.id === +e.dataTransfer.getData('text')); if (!p) return; const t = new Date(p.scheduled_at); t.setFullYear(d.getFullYear(), d.getMonth(), d.getDate()); await call('POST', `/api/posts/${p.id}/move`, { value: t.toISOString() }); toast('Moved to ' + when(t)); await refresh(true); }) },
      h('div', { class: 'n' }, h('span', {}, d.getDate()), (d >= new Date(new Date().toDateString())) && h('button', { class: 'add', 'aria-label': 'New post on ' + day(d), onclick: () => compose(null, d) }, icon('plus'))),
      list.map(p => h('button', { class: 'ev ' + p.status, draggable: p.status === 'scheduled' ? 'true' : 'false', title: `${title(p)} · ${STATUS[p.status][0]}`, ondragstart: e => e.dataTransfer.setData('text', p.id), onclick: () => detail(p.id) }, h('i', { class: 'dot', style: `background:${brand(p.brand_id).primary_color}` }), h('span', {}, `${time(p.scheduled_at)} ${title(p)}`))));
    return el;
  };
  return [head(fmt(month, { month: 'long', year: 'numeric' }), 'Drag a scheduled post to another day to move it.', brandSelect(), ibtn('Previous month', 'left', () => shift(-1)), btn('Today', () => { month = new Date(); render(); }, 'sm'), ibtn('Next month', 'right', () => shift(1))),
    h('section', { class: 'card cal' }, days.slice(0, 7).map(d => h('div', { class: 'dow' }, fmt(d, { weekday: 'short' }))), days.map(cell))];
}
function detail(id) {
  const p = S.posts.find(x => x.id === id), waiting = p.deliveries.length && p.deliveries.every(d => d.status === 'queued');
  let d; const done = fn => act(async () => { await fn(); d.close(); await refresh(true); });
  d = dialog(title(p), [h('div', { class: 'row wrap' }, pill(STATUS[p.status]), h('span', { class: 'soft' }, `${brand(p.brand_id).name} · ${when(p.scheduled_at)}`)),
    p.media.length ? h('div', { class: 'strip' }, p.media.map(m => h('figure', {}, m.kind === 'video' ? h('video', { src: pic(m), controls: true }) : h('img', { src: pic(m), alt: '' })))) : null,
    h('p', { style: 'white-space:pre-wrap;overflow-wrap:anywhere;max-height:180px;overflow:auto' }, [p.caption, p.hashtags].filter(Boolean).join('\n\n') || 'No caption'),
    p.deliveries.map(x => h('div', { class: 'stack note', style: 'gap:8px' }, h('div', { class: 'row' }, icon(x.kind), h('b', { class: 'grow' }, x.name), pill(DSTATUS[x.status])),
      x.error && h('div', { class: 'small' }, x.error), x.status === 'unsure' && h('div', { class: 'row wrap' }, h('span', { class: 'small grow' }, 'Jdtrix is checking the account. If you can see for yourself:'), btn('It is there', done(() => call('POST', `/api/deliveries/${x.id}/resolve`, { posted: true })), 'sm'), btn('It is not there', done(() => call('POST', `/api/deliveries/${x.id}/resolve`, { posted: false })), 'sm')),
      h('div', { class: 'row' }, x.url && /^https:\/\/(www\.)?(facebook|instagram)\.com\//.test(x.url) && h('a', { href: x.url, target: '_blank', rel: 'noopener' }, 'View post'),
        ['failed', 'missed', 'simulated'].includes(x.status) && btn(x.status === 'simulated' ? 'Send again' : 'Send now', done(() => call('POST', `/api/deliveries/${x.id}/retry`)), 'sm'))))],
    [btn('Delete', () => { d.close(); ask('Delete this post?', p.deliveries.some(x => x.status === 'published') ? 'It is removed from Jdtrix only. The published post stays online.' : 'The post and its files are removed from this computer. This cannot be undone.', 'Delete post', async () => { await call('DELETE', `/api/posts/${id}`); await refresh(true); }, true); }, 'quiet danger'),
      waiting && btn('Change date or time', () => { d.close(); pickWhen(brand(p.brand_id), p.scheduled_at, 'Save new time', async t => { await call('POST', `/api/posts/${id}/move`, { value: t.toISOString() }); toast('Moved to ' + when(t)); await refresh(); }); }, '', 'cal'),
      btn('Duplicate', done(async () => { await call('POST', `/api/posts/${id}/duplicate`); toast('Copied to drafts'); })), !p.locked && btn('Edit', () => { d.close(); compose(p); }, 'primary')]);
}

/* ---------- manual or AI ---------- */
let AI = null, aiJob = null;
async function checkAI() { AI = await call('GET', '/api/ai'); }
function aiSetup(again) {
  const cmd = 'ollama pull llama3.2:3b';
  return h('div', { class: 'stack' }, h('p', {}, h('b', {}, AI.running ? 'Ollama is running, but it has no model yet.' : 'AI is optional and needs Ollama, a free program that runs AI on this computer.'), ' There is no account or fee, and what you type stays on this computer.'),
    h('ol', { class: 'steps' }, h('li', {}, h('div', {}, h('h3', {}, 'Install Ollama'), h('p', { class: 'soft' }, 'Download it from ', ext('ollama.com/download', 'https://ollama.com/download'), ', install it and open it.'))),
      h('li', {}, h('div', {}, h('h3', {}, 'Download a model'), h('p', { class: 'soft' }, 'Open Terminal (or Command Prompt on Windows) and run this. It downloads about 2 GB, once.'), h('div', { class: 'row wrap', style: 'margin-top:8px' }, h('code', {}, cmd), btn('Copy', act(async () => { await navigator.clipboard.writeText(cmd); toast('Command copied'); }), 'sm')), h('p', { class: 'hint', style: 'margin-top:8px' }, 'Larger models write better but need more memory. Any model that can write text works.'))),
      h('li', {}, h('div', {}, h('h3', {}, 'Come back here'), h('div', { style: 'margin-top:6px' }, btn('Check again', act(async () => { await checkAI(); again(); if (!AI.models.length) toast(AI.running ? 'Ollama is running, but no model was found.' : 'Ollama is not running yet.', true); }), 'primary sm'))))));
}
function writeCard(D, apply, images) {
  const A = D.ai || (D.ai = { on: false, topic: '', tone: 'Friendly', slides: 3, language: 'English', images: true }), box = h('div', { class: 'stack' });
  const bind = k => ({ value: A[k], oninput: e => { A[k] = e.target.value; D.touched = true; } });
  const write = async () => {
    if (A.topic.trim().length < 3) throw new Error('Describe what the post is about first.');
    const job = aiJob = { D, start: Date.now(), before: D.caption }; draw();
    try {
      const out = await call('POST', '/api/ai/write', { brand_id: D.brand_id, model: AI.model, topic: A.topic, tone: A.tone, slides: +A.slides, language: A.language });
      if (D !== draft && D !== desk) return;      // the post was discarded meanwhile
      D.touched = true; await apply(out, job); aiJob = null; toast('Written. Check every claim before you publish.'); if (!$('dialog')) render();
    } finally { if (aiJob === job) aiJob = null; draw(); if (!box.isConnected && ['compose', 'design'].includes(route()) && !$('dialog')) render(); }
  };
  const start = act(async () => { if (D.caption?.trim() && D.caption !== A.caption) ask('Replace your caption?', 'The AI will write a new caption over the one you have.', 'Replace it', async () => { write().catch(x => toast(x.message, true)); }); else await write(); });
  function draw() {
    const pick = on => { A.on = on; draw(); if (on && !AI) checkAI().then(draw, x => toast(x.message, true)); };
    const top = h('div', { class: 'row between wrap' }, h('div', {}, h('h2', {}, 'How do you want to create it?'), h('p', { class: 'hint' }, A.on ? 'The AI writes a first version. You edit it before anything is scheduled.' : 'You write everything yourself.')), h('div', { class: 'seg' }, [[false, 'Manual'], [true, 'AI']].map(([v, t]) => h('button', { type: 'button', 'aria-pressed': String(A.on === v), onclick: () => pick(v) }, v && icon('wand'), t))));
    if (!A.on) { box.replaceChildren(top); return; }
    if (!AI) { box.replaceChildren(top, h('p', { class: 'soft' }, 'Looking for Ollama…')); return; }
    if (!AI.models.length) { box.replaceChildren(top, aiSetup(draw)); return; }
    if (aiJob) {
      const clock = h('span', { class: 'num' }), tick = () => { clock.textContent = `${Math.round((Date.now() - (aiJob?.start || Date.now())) / 1000)} s`; }; tick();
      const timer = setInterval(() => { clock.isConnected && aiJob ? tick() : clearInterval(timer); }, 1000);
      box.replaceChildren(top, h('div', { class: 'note row wrap' }, h('span', { class: 'grow' }, aiJob.D === D ? 'Writing on your computer… ' : 'Still writing for the other page… ', clock, h('br'), h('span', { class: 'small soft' }, 'The first time takes longest, often a minute or more, while the model loads.')), btn('Cancel', act(() => call('POST', '/api/ai/cancel')), 'sm'))); return;
    }
    const size = n => ` (${(n / 1e9).toFixed(1)} GB)`;
    box.replaceChildren(top, field('What is it about?', h('textarea', { rows: 3, maxlength: 1000, placeholder: 'For example: our new winter soup menu, served from noon, vegetarian options', ...bind('topic') }), 'Include the facts you want used, such as dates and prices. The AI is told not to make any up.'),
      h('div', { class: 'row wrap', style: 'align-items:flex-start' }, h('div', { class: 'grow' }, field('Images', h('select', bind('slides'), [[0, 'One image'], [3, 'Carousel, 3 points'], [4, 'Carousel, 4 points'], [5, 'Carousel, 5 points']].map(([v, t]) => h('option', { value: v }, t))))), h('div', { class: 'grow' }, field('Tone', h('select', bind('tone'), ['Friendly', 'Professional', 'Playful', 'Inspiring'].map(t => h('option', { value: t }, t))))),
        h('div', { class: 'grow' }, field('Caption language', h('input', { maxlength: 40, ...bind('language') }))), h('div', { class: 'grow' }, field('Model', h('select', { value: AI.model, onchange: e => { AI.model = e.target.value; } }, AI.models.map(m => h('option', { value: m.name }, m.name + size(m.size))))))),
      h('div', { hidden: !images }, h('label', { class: 'row' }, h('input', { type: 'checkbox', checked: A.images, onchange: e => { A.images = e.target.checked; } }), 'Also design the images from the text')), h('div', { class: 'row wrap' }, btn('Write it', start, 'primary', 'wand'), h('span', { class: 'hint' }, 'AI can be wrong. Read everything before you schedule it.')));
  }
  draw(); if (A.on && !AI) checkAI().then(draw, () => {});
  return h('section', { class: 'card pad' }, box);
}
const aiDesign = (old, out) => ({ style: 'bold', size: 'portrait', ...old, headline: out.headline, subtitle: out.subtitle, points: out.points, cta: out.cta });

/* ---------- date and time ---------- */
function pickWhen(b, start, yes, fn, warning) {
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone, two = local(start).split('T'), today = () => local(Date.now()).slice(0, 10);
  const date = h('input', { type: 'date', min: today(), value: two[0], oninput: show }), clock = h('input', { type: 'time', value: two[1], oninput: show }), note = h('div', { class: 'note', 'aria-live': 'polite' });
  const read = () => date.value && clock.value ? new Date(`${date.value}T${clock.value}`) : null;
  const set = t => { [date.value, clock.value] = local(t).split('T'); show(); }, usual = days => { const t = new Date(), [H, M] = b.post_time.split(':'); t.setDate(t.getDate() + days); t.setHours(H, M, 0, 0); return t; };
  const go = btn(yes, act(async () => { await fn(read()); d.close(); }), 'primary', 'cal');
  function show() { const t = read(), ok = t && t > new Date(); go.disabled = !ok; note.className = 'note' + (ok ? '' : ' warn'); note.textContent = ok ? `Goes out ${fmt(t, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })} at ${time(t)} (${zone}).` : t ? 'This time has passed. Choose a later one.' : 'Choose a date and a time.'; }
  const d = dialog('When should it go out?', [h('div', { class: 'row wrap' }, h('div', { class: 'grow' }, field('Date', date)), h('div', { class: 'grow' }, field('Time', clock))),
    h('div', { class: 'row wrap' }, btn('In 1 hour', () => set(Date.now() + 36e5), 'sm'), btn('Tomorrow', () => set(usual(1)), 'sm'), btn('In 2 days', () => set(usual(2)), 'sm'), btn('Next week', () => set(usual(7)), 'sm')), note, warning && h('div', { class: 'note warn' }, warning)], [btn('Cancel', () => d.close()), go]);
  show();
}

/* ---------- composer ---------- */
function nextTime(b, on) { const [H, M] = b.post_time.split(':'), t = on ? new Date(on) : new Date(); t.setHours(H, M, 0, 0); if (t <= new Date()) on ? t.setTime(Math.ceil((Date.now() + 9e5) / 9e5) * 9e5) : t.setDate(t.getDate() + 1); return t; }
function compose(p, on, seed) {
  if (!S.brands.length) { starter().then(() => compose(p, on, seed), x => toast(x.message, true)); return; }
  if (draft?.touched) {      // never throw away unsaved work silently
    if (!p && !on && !seed) { route() === 'compose' ? toast('Save or discard this post first.') : go('compose'); return; }
    ask('Discard unsaved changes?', `“${draft.title || draft.caption.slice(0, 50) || 'Untitled post'}” has not been saved.`, 'Discard and continue', async () => { draft = null; compose(p, on, seed); }, true); return;
  }
  const b = brand(p?.brand_id || seed?.brand_id || brandFilter) || S.brands[0], ok = b => S.channels.filter(c => c.brand_id === b.id && c.status === 'connected').map(c => c.id);
  draft = p ? { id: p.id, brand_id: p.brand_id, title: p.title, caption: p.caption, hashtags: p.hashtags, media: [...p.media], channels: p.channel_ids.filter(i => chan(i)?.brand_id === p.brand_id), at: new Date(p.scheduled_at || 0) > new Date() ? local(p.scheduled_at) : local(nextTime(b)) }
    : { id: null, brand_id: b.id, title: '', caption: '', hashtags: b.hashtags, media: [], channels: ok(b), at: local(nextTime(b, on)) };
  if (seed) Object.assign(draft, seed, { touched: true });
  draft.net = 'instagram'; draft.slide = 0;
  route() === 'compose' ? render() : go('compose');
}
function composer(m) {
  const D = draft, media = h('div', { class: 'stack' }), prev = h('div', { class: 'stack' }), issues = h('div', { 'aria-live': 'polite' }), count = h('small', { class: 'num' });
  const payload = action => ({ brand_id: D.brand_id, title: D.title, caption: D.caption, hashtags: D.hashtags, media: D.media.map(x => x.id), channels: D.channels, action, at: D.at ? new Date(D.at).toISOString() : null });
  let timer, ready = false; const changed = () => { if (ready) D.touched = true; drawPreview(); count.textContent = `${[D.caption, D.hashtags].filter(x => x.trim()).join('\n\n').length.toLocaleString()} of 2,200 characters for Instagram`; clearTimeout(timer); timer = setTimeout(check, 350); };
  const check = async () => { try { const list = await call('POST', '/api/posts/check', payload('draft')); issues.replaceChildren(...(list.length ? [h('div', { class: 'note warn' }, h('ul', {}, list.map(x => h('li', {}, x))))] : [])); } catch { /* shown on save */ } };
  const upload = act(async e => {
    for (const f of [...(e.dataTransfer || e.target).files]) { toast(`Adding ${f.name}`); D.media.push(await call('POST', '/api/media', f)); drawMedia(); } if (e.target.value) e.target.value = '';
  });
  const pick = h('input', { type: 'file', multiple: true, accept: 'image/png,image/jpeg,image/webp,video/mp4', hidden: true, onchange: upload });
  const swap = (i, j) => { [D.media[i], D.media[j]] = [D.media[j], D.media[i]]; drawMedia(); };
  function drawMedia() {
    const mini = (l, ic, f) => h('button', { type: 'button', title: l, 'aria-label': l, onclick: f }, icon(ic));
    const box = h('div', { class: 'drop', ondragover: e => { e.preventDefault(); box.classList.add('over'); }, ondragleave: () => box.classList.remove('over'), ondrop: e => { e.preventDefault(); upload(e); } }, btn('Design an image', () => studio(D, () => drawMedia()), 'primary', 'wand'), btn('Upload', () => pick.click(), '', 'up'), h('span', { class: 'small' }, 'or drop images or an MP4 here'));
    media.replaceChildren(D.media.length ? h('div', { class: 'strip' }, D.media.map((x, i) => h('figure', {}, x.kind === 'video' ? h('video', { src: pic(x), muted: true }) : h('img', { src: pic(x), alt: `Image ${i + 1}` }),
      h('div', { class: 'acts' }, i > 0 && mini('Move left', 'left', () => swap(i, i - 1)), x.kind === 'image' && (x.width / x.height < .795 || x.width / x.height > 1.915) && mini('Fit for Instagram', 'fit', act(async () => { D.media[i] = await call('POST', `/api/media/${x.id}/fit`); drawMedia(); })), mini('Remove', 'x', () => { D.media.splice(i, 1); drawMedia(); }), i < D.media.length - 1 && mini('Move right', 'right', () => swap(i, i + 1)))))) : '', box, pick);
    changed();
  }
  function drawPreview() {
    const b = brand(D.brand_id), c = D.channels.map(chan).find(c => c?.kind === D.net), text = [D.caption, D.hashtags].filter(x => x.trim()).join('\n\n'), n = D.media.length; D.slide = Math.max(0, Math.min(D.slide, n - 1));
    const x = D.media[D.slide], ig = D.net === 'instagram', words = h('div', { class: 'txt' }, text ? text.split(/(#[\p{L}\p{N}_]+)/u).map(s => s[0] === '#' && s.length > 1 ? h('span', { class: 'tag' }, s) : s) : h('span', { style: 'color:#777' }, 'Your caption will appear here.'));
    const turn = (d, side) => h('button', { type: 'button', style: side + ':10px', 'aria-label': d < 0 ? 'Previous image' : 'Next image', onclick: () => { D.slide += d; drawPreview(); } }, icon(d < 0 ? 'left' : 'right'));
    const shot = h('div', { class: 'shot' }, x ? x.kind === 'video' ? h('video', { src: pic(x), controls: true }) : h('img', { src: pic(x), alt: 'Preview' }) : ig ? 'Add an image or a video' : null, n > 1 && h('span', { class: 'cnt num' }, `${D.slide + 1}/${n}`), D.slide > 0 && turn(-1, 'left'), D.slide < n - 1 && turn(1, 'right'));
    prev.replaceChildren(h('div', { class: 'row between' }, h('h2', {}, 'Preview'), h('div', { class: 'seg' }, ['instagram', 'facebook'].map(k => h('button', { type: 'button', 'aria-pressed': String(D.net === k), onclick: () => { D.net = k; drawPreview(); } }, icon(k), k === 'instagram' ? 'Instagram' : 'Facebook')))),
      h('div', { class: 'phone' }, h('div', { class: 'who' }, b.logo ? h('img', { class: 'ava', src: `/files/logo/${b.id}?${b.logo}`, alt: '' }) : h('span', { class: 'ava', style: `background:${b.primary_color};color:#fff` }, b.name[0]), h('span', {}, ig && c ? c.name.replace('@', '') : c?.name || b.name, !ig && h('small', {}, D.at ? when(D.at) : 'Now'))), ig ? [shot, words] : [words, x && shot]), h('p', { class: 'hint' }, 'The look on Facebook and Instagram can differ slightly.'));
  }
  const [d0, t0] = (D.at || local(nextTime(brand(D.brand_id)))).split('T'), dateIn = h('input', { type: 'date', value: d0, oninput: planned }), timeIn = h('input', { type: 'time', value: t0, oninput: planned }), plan = h('p', { class: 'hint', 'aria-live': 'polite' });
  function planned() { D.at = dateIn.value && timeIn.value ? `${dateIn.value}T${timeIn.value}` : null; plan.textContent = !D.at ? 'Choose a date and a time.' : new Date(D.at) <= new Date() ? 'This time has passed. Choose a later one.' : `Planned for ${when(D.at)}. It goes out only after you click Schedule.`; if (ready) D.touched = true; drawPreview(); }
  const store = async action => { await call(D.id ? 'PUT' : 'POST', '/api/posts' + (D.id ? '/' + D.id : ''), payload(action === 'planned' ? 'draft' : action)); const at = D.at; draft = null; toast({ draft: 'Draft saved', planned: `Saved for ${when(at)} as a draft`, schedule: 'Scheduled for ' + when(at), now: S.settings.practice ? 'Practice run started' : 'Sending now' }[action]); await refresh(); go({ draft: 'posts', planned: 'calendar' }[action] || 'overview'); if (action === 'planned') month = new Date(at); }, save = action => act(() => store(action));
  const schedule = act(async () => {
    const alone = !D.channels.length, list = (await call('POST', '/api/posts/check', payload('draft'))).filter(x => !alone || !x.startsWith('Choose at least one account')); if (list.length) throw new Error(list.join(' '));
    pickWhen(brand(D.brand_id), D.at || nextTime(brand(D.brand_id)), alone ? 'Save with this date' : 'Schedule post', async t => { D.at = local(t); await store(alone ? 'planned' : 'schedule'); },
      alone && 'No account is chosen, so this is saved as a draft with your date. It will not go out by itself: connect an account, open the draft and click Schedule.');
  });
  const mine = S.channels.filter(c => c.brand_id === D.brand_id), bind = k => ({ value: D[k], oninput: e => { D[k] = e.target.value; changed(); } });
  m.replaceChildren(head(D.id ? 'Edit post' : 'New post', null, btn('Discard', () => ask('Discard changes?', 'What you wrote here will be lost.', 'Discard', async () => { draft = null; go('overview'); }, true), 'quiet'), btn('Save draft', save('draft')),
    btn('Publish now', () => { const real = D.channels.map(chan).filter(c => c && !c.demo); ask('Publish now?', S.settings.practice || !real.length ? 'Practice only: nothing will go online.' : `This goes online right away on ${real.map(c => c.name).join(' and ')}.`, 'Publish now', () => store('now')); }), btn('Schedule…', schedule, 'primary', 'cal')),
    h('div', { class: 'compose' }, h('div', { class: 'stack gap' }, starterNote(brand(D.brand_id)), writeCard(D, async (out, job) => {
        if (D.caption === job.before) { D.caption = D.ai.caption = out.caption; D.hashtags = out.hashtags; } else toast('Your caption was kept because you changed it.');
        D.title = out.headline.slice(0, 120); D.design = aiDesign(D.design, out);
        if (D.ai.images) { const made = await call('POST', '/api/design', { brand_id: D.brand_id, ...D.design }), old = D.ai.media || []; D.media = [...D.media.filter(m => !old.includes(m.id)), ...made]; D.ai.media = made.map(m => m.id); }
      }, true), issues,
      h('section', { class: 'card pad stack' }, h('div', { class: 'row wrap', style: 'align-items:flex-end' }, h('div', { class: 'grow' }, field('Brand', h('select', { value: D.brand_id, onchange: e => { const old = brand(D.brand_id); D.brand_id = +e.target.value; const b = brand(D.brand_id); if (D.hashtags === old.hashtags) D.hashtags = b.hashtags; D.channels = S.channels.filter(c => c.brand_id === b.id && c.status === 'connected').map(c => c.id); render(); } }, S.brands.map(b => h('option', { value: b.id }, b.name)))))
        ),
        h('div', { class: 'stack', style: 'gap:7px' }, h('h3', {}, 'Publish to'), mine.length ? h('div', { class: 'row wrap' }, mine.map(c => h('label', { class: 'chk' }, h('input', { type: 'checkbox', checked: D.channels.includes(c.id), disabled: c.status !== 'connected' && !D.channels.includes(c.id), onchange: e => { D.touched = true; D.channels = e.target.checked ? [...D.channels, c.id] : D.channels.filter(i => i !== c.id); changed(); } }), icon(c.kind), c.name))) : h('div', { class: 'note' }, 'No accounts are linked to this brand yet. ', h('a', { href: '#/accounts' }, 'Open accounts')))),
      h('section', { class: 'card pad stack' }, h('h2', {}, 'Date and time'), h('div', { class: 'row wrap' }, h('div', { class: 'grow' }, field('Date', dateIn)), h('div', { class: 'grow' }, field('Time', timeIn))), plan),
      h('section', { class: 'card pad stack' }, h('h2', {}, 'Images and video'), media),
      h('section', { class: 'card pad stack' }, field('Caption', h('textarea', { rows: 8, placeholder: 'What do you want to say?', ...bind('caption') })), field('Hashtags', h('textarea', { rows: 2, ...bind('hashtags') }), count), field('Name for your own reference', h('input', { maxlength: 120, ...bind('title') }), 'Only you see this.'))), h('div', { class: 'prev' }, prev)));
  drawMedia(); planned(); ready = true;
}
function studioParts(D) {
  const X = D.design || (D.design = { headline: '', subtitle: '', points: [], cta: '', style: 'bold', size: 'portrait' }); let slide = 0, total = 1, timer, turnNo = 0, url;
  const img = h('img', { alt: 'Design preview', hidden: true }), msg = h('div', { class: 'note' }, 'Write a headline to see your design.'), nav = h('div', { class: 'row between' }), pts = h('div', { class: 'stack' }), segs = h('div', { class: 'row wrap between' });
  const data = () => ({ brand_id: D.brand_id, ...X, points: X.points.filter(p => p.title.trim()) });
  const show = async () => {
    const no = ++turnNo; if (!X.headline.trim()) { img.hidden = true; nav.replaceChildren(); msg.hidden = false; msg.className = 'note'; msg.textContent = 'Write a headline to see your design.'; return; }
    try { const r = await call('POST', `/api/design/preview?slide=${slide}`, data(), true), blob = await r.blob(); if (no !== turnNo) return; total = +r.headers.get('X-Slides'); slide = Math.min(slide, total - 1); if (url) URL.revokeObjectURL(url); img.src = url = URL.createObjectURL(blob); img.hidden = false; msg.hidden = true;
      nav.replaceChildren(...(total > 1 ? [ibtn('Previous slide', 'left', () => { slide = (slide + total - 1) % total; show(); }), h('span', { class: 'soft num' }, `Slide ${slide + 1} of ${total}`), ibtn('Next slide', 'right', () => { slide = (slide + 1) % total; show(); })] : []));
    } catch (e) { if (no === turnNo) { msg.hidden = false; msg.className = 'note bad'; msg.textContent = e.message; } }
  };
  const later = () => { clearTimeout(timer); timer = setTimeout(show, 280); }, bind = (o, k) => ({ value: o[k], oninput: e => { o[k] = e.target.value; later(); } });
  const seg = (k, opts) => h('div', { class: 'seg', role: 'group', 'aria-label': k }, opts.map(([v, t]) => h('button', { type: 'button', 'aria-pressed': String(X[k] === v), onclick: () => { X[k] = v; draw(); show(); } }, t)));
  const draw = () => { segs.replaceChildren(seg('style', [['bold', 'Bold'], ['clean', 'Clean'], ['editorial', 'Editorial'], ['night', 'Night']]), seg('size', [['portrait', 'Portrait'], ['square', 'Square']]));
    pts.replaceChildren(...X.points.map((p, i) => h('div', { class: 'stack note', style: 'gap:8px' }, h('div', { class: 'row' }, h('input', { 'aria-label': `Slide ${i + 1} title`, placeholder: `Slide ${i + 1} title`, maxlength: 120, ...bind(p, 'title') }), ibtn('Remove slide', 'x', () => { X.points.splice(i, 1); draw(); later(); })), h('textarea', { rows: 2, 'aria-label': `Slide ${i + 1} text`, placeholder: 'A sentence or two', ...bind(p, 'text') }))), X.points.length < 8 && h('div', {}, btn('Add a slide', () => { X.points.push({ title: '', text: '' }); draw(); pts.querySelectorAll('input')[X.points.length - 1].focus(); }, 'sm', 'plus'))); };
  draw(); show();
  const body = h('div', { class: 'studio' }, h('div', { class: 'stack' }, segs, field('Headline', h('textarea', { rows: 2, maxlength: 200, ...bind(X, 'headline') })), field('Supporting line', h('input', { maxlength: 240, ...bind(X, 'subtitle') })), h('h3', {}, 'Slides'), h('p', { class: 'hint', style: 'margin-top:-10px' }, 'Add slides to make a carousel. Leave empty for a single image.'), pts, field('Call to action', h('input', { maxlength: 80, placeholder: 'Visit us this weekend', ...bind(X, 'cta') }))), h('div', { class: 'out stack' }, msg, img, nav));
  return { X, body, make: () => call('POST', '/api/design', data()) };
}
function studio(D, done) {
  const { X, body, make } = studioParts(D);
  const d = dialog('Design an image', body, [btn('Cancel', () => d.close()), btn('Add to post', act(async () => { D.media.push(...await make()); if (!D.title) D.title = X.headline.replaceAll('\n', ' ').slice(0, 120); D.touched = true; done(); d.close(); }), 'primary')], true);
}
let desk = null;
function designPage() {
  if (!brand(desk?.brand_id)) desk = { ...desk, brand_id: S.brands[0].id };
  const { X, body, make } = studioParts(desk);
  const save = act(async () => { const made = await make(), name = (X.headline.toLowerCase().match(/[a-z0-9]+/g) || ['design']).join('-').slice(0, 40); made.forEach((m, i) => setTimeout(() => h('a', { href: `/files/media/${m.id}`, download: `${name}-${i + 1}.jpg` }).click(), i * 350)); toast(`Saving ${made.length} image${made.length > 1 ? 's' : ''}`); });
  const use = act(async () => { const media = await make(); compose(null, null, { brand_id: desk.brand_id, media, ...(desk.caption && { caption: desk.caption }), title: X.headline.replaceAll('\n', ' ').slice(0, 120), channels: S.channels.filter(c => c.brand_id === desk.brand_id && c.status === 'connected').map(c => c.id), hashtags: desk.hashtags || brand(desk.brand_id).hashtags }); });
  return [head('Design', 'Type your message and pick a style. Your brand’s colours and logo are added for you.', S.brands.length > 1 && h('select', { 'aria-label': 'Brand', style: 'width:auto', value: desk.brand_id, onchange: e => { desk.brand_id = +e.target.value; desk.hashtags = ''; render(); } }, S.brands.map(b => h('option', { value: b.id }, b.name))), btn('Download', save), btn('Use in a post', use, 'primary')), h('div', { class: 'stack gap' }, starterNote(brand(desk.brand_id)), writeCard(desk, async out => { desk.design = aiDesign(desk.design, out); desk.caption = desk.ai.caption = out.caption; desk.hashtags = out.hashtags; }), h('section', { class: 'card pad' }, body))];
}

/* ---------- brands, accounts, settings ---------- */
function brands() {
  return [head('Brands', 'Colours, logo and defaults for each business you post for.', btn('Add brand', () => brandForm(), 'primary', 'plus')), S.brands.length ? h('div', { class: 'brands' }, S.brands.map(b => h('section', { class: 'card' }, h('div', { class: 'band', style: `background:linear-gradient(90deg,${b.primary_color} 78%,${b.accent_color} 78%)` }),
    h('div', { class: 'pad stack' }, h('div', { class: 'row' }, b.logo && h('img', { class: 'ava', src: `/files/logo/${b.id}?${b.logo}`, alt: '' }), h('div', { class: 'grow' }, h('h2', {}, b.name), h('p', { class: 'soft small' }, b.tagline || 'No tagline'))), h('p', { class: 'small soft' }, `${S.posts.filter(p => p.brand_id === b.id).length} posts · usually at ${b.post_time}`), h('div', { class: 'row soft' }, S.channels.filter(c => c.brand_id === b.id).map(c => icon(c.kind)), h('span', { class: 'grow' }), btn('Edit', () => brandForm(b), 'sm')))))) : h('section', { class: 'card' }, empty('No brands yet', 'Add the business you post for.', btn('Add brand', () => brandForm(), 'primary')))];
}
function brandForm(b) {
  const v = b ? { ...b } : { name: '', tagline: '', website: '', primary_color: '#14532D', accent_color: '#F2B84B', hashtags: '', post_time: '18:00' }, bind = k => ({ value: v[k], oninput: e => { v[k] = e.target.value; } }); let logo;
  const d = dialog(b ? 'Edit brand' : 'Add brand', [field('Name', h('input', { maxlength: 60, ...bind('name') })), field('Tagline', h('input', { maxlength: 120, ...bind('tagline') })), field('Website', h('input', { type: 'url', placeholder: 'https://', ...bind('website') }), 'Shown at the bottom of your designs.'),
    h('div', { class: 'row wrap gap' }, field('Main colour', h('input', { type: 'color', ...bind('primary_color') })), field('Accent colour', h('input', { type: 'color', ...bind('accent_color') })), field('Usual posting time', h('input', { type: 'time', ...bind('post_time') }))),
    field('Logo', h('input', { type: 'file', accept: 'image/png,image/jpeg,image/webp', onchange: e => { logo = e.target.files[0]; } }), 'PNG with a transparent background works best.'), field('Default hashtags', h('textarea', { rows: 2, ...bind('hashtags') }))],
    [b && btn('Delete', () => { d.close(); ask('Delete this brand?', `${b.name} and its settings will be removed. Its accounts stay connected.`, 'Delete brand', async () => { await call('DELETE', `/api/brands/${b.id}`); await refresh(true); }, true); }, 'quiet danger'), btn('Cancel', () => d.close()), btn('Save brand', act(async () => { const r = await call(b ? 'PUT' : 'POST', '/api/brands' + (b ? '/' + b.id : ''), v); if (logo) await call('PUT', `/api/brands/${r.id}/logo`, logo); await refresh(); d.close(); }), 'primary')]);
}
const ext = (t, u) => h('a', { href: u, target: '_blank', rel: 'noopener' }, t);
function accounts() {
  const st = S.settings, app = { app_id: st.meta_app_id, app_secret: '', config_id: st.meta_config_id }, bind = k => ({ value: app[k], oninput: e => { app[k] = e.target.value.trim(); } });
  const connect = act(async () => { const { url } = await call('POST', '/api/meta/connect'); window.open(url, '_blank', 'noopener'); connecting(); });
  const real = S.channels.filter(c => !c.demo);
  const copy = h('div', { class: 'row wrap', style: 'margin-top:8px' }, h('code', {}, S.redirect_uri), btn('Copy', act(async () => { await navigator.clipboard.writeText(S.redirect_uri); toast('Address copied'); }), 'sm'));
  const setup = h('details', { class: 'card pad', open: !S.meta_ready }, h('summary', { style: 'cursor:pointer;font-weight:620;font-size:16px' }, S.meta_ready ? 'Your Meta app' : 'Set up your own Meta app'), h('p', { class: 'soft', style: 'margin:6px 0 18px' }, 'Meta requires an app for publishing. Yours is free, belongs to you, and is only set up once. It takes about 15 minutes. ', h('a', { href: '#/help' }, 'Read the full guide')),
    h('ol', { class: 'steps' }, h('li', {}, h('div', {}, h('h3', {}, 'Create the app'), h('p', { class: 'soft' }, 'Open ', ext('Meta for Developers', 'https://developers.facebook.com/apps/'), ', choose Create app, and pick the business type. Add the use cases for managing Pages and for Instagram content.'))),
      h('li', {}, h('div', {}, h('h3', {}, 'Allow Jdtrix to receive the sign-in'), h('p', { class: 'soft' }, 'In Facebook Login settings, add this address to Valid OAuth Redirect URIs:'), copy)),
      h('li', {}, h('div', { class: 'stack' }, h('div', {}, h('h3', {}, 'Paste the app details'), h('p', { class: 'soft' }, 'Find them under App settings, Basic. The secret is kept in this computer’s password store.')), h('div', { class: 'row wrap', style: 'align-items:flex-start' }, h('div', { class: 'grow' }, field('App ID', h('input', { inputmode: 'numeric', autocomplete: 'off', ...bind('app_id') }))), h('div', { class: 'grow' }, field('App secret', h('input', { type: 'password', autocomplete: 'new-password', placeholder: S.meta_ready ? 'Saved' : '', ...bind('app_secret') })))), field('Login configuration ID (optional)', h('input', { inputmode: 'numeric', ...bind('config_id') }), 'Only if your app uses Facebook Login for Business.'), h('div', {}, btn('Save app details', act(async () => { await call('PUT', '/api/meta/app', app); toast('App details saved'); await refresh(true); }), 'primary')))),
      h('li', {}, h('div', {}, h('h3', {}, 'Switch the app to Live'), h('p', { class: 'soft' }, 'While a Meta app is in development mode, only people with a role on it can see its posts. Switch it to Live before you publish for real.')))));
  return [head('Accounts', 'Connect your own Facebook Pages and Instagram professional accounts.', real.some(c => c.status === 'connected') && btn('Disconnect all', () => ask('Disconnect all accounts?', 'Jdtrix forgets its access to your accounts. Scheduled posts will fail until you connect again.', 'Disconnect', async () => { await call('POST', '/api/meta/disconnect'); await refresh(true); }, true), 'quiet danger'), btn(real.length ? 'Connect again' : 'Connect Facebook and Instagram', connect, 'primary', 'link')),
    h('div', { class: 'stack gap' }, S.vault_error && h('div', { class: 'note bad' }, S.vault_error),
      S.channels.length ? h('section', { class: 'card' }, S.channels.map(c => h('div', { class: 'item wrap' }, icon(c.kind), h('div', { class: 'grow' }, h('b', {}, c.name), h('div', { class: 'small soft' }, c.error || (c.kind === 'facebook' ? 'Facebook Page' : 'Instagram account'))), c.demo ? pill(['Sample', '']) : pill(c.status === 'connected' ? ['Connected', 'ok'] : ['Lost access', 'bad']),
        h('select', { 'aria-label': 'Brand for ' + c.name, style: 'width:200px', value: c.brand_id || '', onchange: act(async e => { try { await call('PUT', `/api/channels/${c.id}/brand`, { brand_id: +e.target.value || null }); } finally { await refresh(true); } }) }, h('option', { value: '' }, 'Choose a brand'), S.brands.map(b => h('option', { value: b.id }, b.name))), btn('Test', act(async () => toast('Working: ' + (await call('POST', `/api/channels/${c.id}/test`)).name)), 'sm')))) : null, setup)];
}
function connecting() {
  const inp = h('input', { placeholder: 'https://localhost:…' }), before = S.events[0]?.id;
  const d = dialog('Finish signing in on Facebook', [h('p', {}, 'A Facebook tab has opened. Tick every Page and every Instagram account you want to use, including those you connected before. Anything left out loses access.'), h('p', { class: 'soft' }, 'At the end your browser may warn that the localhost page is not private. That page is Jdtrix on this computer: choose Advanced, then Proceed.'), field('If that page does not open, paste its full address here', inp)],
    [btn('Use pasted address', act(async () => { const r = await call('POST', '/api/meta/finish', { value: inp.value }); toast(`${r.connected} account(s) connected`); await refresh(); d.close(); })), btn('Done', act(async () => { await refresh(); if (S.events[0]?.id !== before) toast('Accounts updated'); d.close(); }), 'primary')]);
}
function settings() {
  const st = S.settings, row = (t, d, b) => h('div', { class: 'item' }, h('div', { class: 'grow' }, h('b', {}, t), h('span', { class: 'small soft' }, d)), b);
  return [head('Settings'), h('div', { class: 'stack gap', style: 'max-width:780px' }, h('section', { class: 'card' }, h('div', { class: 'top' }, h('h2', {}, 'Publishing')),
    row('Practice mode', st.practice ? 'On. Nothing goes online.' : 'Off. Posts are published for real.', st.practice ? btn('Go live', goLive, 'primary') : btn('Turn on', act(() => setting({ practice: true })))),
    row('Pause everything', 'Stops all sending until you resume. Posts that become too late are marked as missed.', btn(st.paused ? 'Resume' : 'Pause', act(() => setting({ paused: !st.paused })))),
    row('Latest acceptable delay', 'If the computer was off, posts later than this are marked as missed instead of going out.', h('select', { 'aria-label': 'Latest acceptable delay', style: 'width:140px', value: st.late_minutes, onchange: act(e => setting({ late_minutes: +e.target.value })) }, [[30, '30 minutes'], [120, '2 hours'], [360, '6 hours'], [1440, '1 day']].map(([v, t]) => h('option', { value: v }, t))))),
    h('section', { class: 'card' }, h('div', { class: 'top' }, h('h2', {}, 'Your data')), row('Backup', 'Posts, brands and images in one file. Sign-ins are not included.', h('a', { class: 'btn', href: '/api/backup', download: '' }, 'Download backup')), row('Location', 'Stored only on this computer.', h('code', {}, S.data_dir))),
    h('p', { class: 'note' }, 'Posts go out only while this computer is on and Jdtrix is running.'))];
}

/* ---------- help ---------- */
function help() {
  const ul = (...x) => h('ul', {}, x.map(i => h('li', {}, i))), ol = (...x) => h('ol', {}, x.map(i => h('li', {}, i))), p = (...x) => h('p', {}, x), b = t => h('b', {}, t), to = (t, r) => h('a', { href: '#/' + r }, t);
  const table = rows => h('dl', {}, rows.map(([k, v]) => [h('dt', {}, k), h('dd', {}, v)]));
  const topics = [
    ['Getting started', [ol(['Add your business in ', to('Brands', 'brands'), ': name, colours, logo and usual posting time. You can also start writing or designing first.'], ['Connect Facebook and Instagram in ', to('Accounts', 'accounts'), ', then choose a brand for each account.'], ['Click ', b('New post'), ', write it, and choose ', b('Schedule'), '.'], ['When a practice post looks right, choose ', b('Go live'), '.']),
      p('Jdtrix starts in practice mode. Posts go through the whole schedule, but nothing goes online until you go live.')]],
    ['Connect Facebook and Instagram', [p('You need a Facebook Page you manage. For Instagram you also need a professional account linked to that Page. Meta’s screens change now and then, so labels may differ slightly.'),
      ol(['Open ', ext('Meta for Developers', 'https://developers.facebook.com/apps/'), ' and choose ', b('Create app'), '. Pick the business type, and add the use cases for managing Pages and for Instagram content.'],
        ['Include these permissions: ', h('code', {}, 'pages_show_list, pages_read_engagement, pages_manage_posts, business_management, instagram_basic, instagram_content_publish'), '.'],
        ['In the app’s Facebook Login settings, add this to Valid OAuth Redirect URIs: ', h('code', {}, S.redirect_uri), '. It must match exactly.'],
        ['Copy the App ID and App secret from App settings, Basic, into ', to('Accounts', 'accounts'), ' and save. Never share the secret.'],
        ['Click ', b('Connect Facebook and Instagram'), '. Tick every Page and every Instagram account you want to use, including ones you connected before. Anything left out loses access.'],
        'Your browser may warn that the localhost page is not private. Choose Advanced, then Proceed, or paste the page’s full address into Jdtrix.',
        ['Back in Accounts, choose a brand for each account and click ', b('Test'), '.'], 'Switch the Meta app to Live. Until then, only people with a role on the app can see its posts.')]],
    ['Is it safe?', [p('You sign in on Facebook’s own site, so Jdtrix never sees your password. Facebook sends your browser back to Jdtrix on this computer with a one-time code, and Jdtrix swaps it for access to your Pages.'),
      ul('Access is kept in this computer’s password store, not in a file.', 'Facebook never connects to your computer. Jdtrix makes every connection outwards.', 'Other devices cannot open Jdtrix. Sign in from a browser on this same computer.', 'For Instagram images, Jdtrix first uploads an unpublished photo to your linked Page, because Instagram has to download it from a web address.')]],
    ['Make a post', [ol(['Click ', b('New post'), ', then choose the brand and the accounts.'], ['Add up to 10 images or one MP4 video. Use the arrows on the images to change their order.'], 'Write the caption and hashtags. The preview updates as you type.', ['Set the date and time in the post, then click ', b('Schedule'), ' to confirm. Or choose ', b('Publish now'), ' or ', b('Save draft'), '.']),
      ul('Instagram always needs an image or a video, and allows 2,200 characters and 30 hashtags.', ['If an image is too tall or wide for Instagram, use the ', b('Fit for Instagram'), ' button on it. Nothing is cropped.'], 'On Instagram, a video is published as a Reel.', 'Images can be up to 30 MB and videos up to 300 MB.')]],
    ['Design an image', [ol(['Open ', to('Design', 'design'), ', or click ', b('Design an image'), ' inside a post.'], 'Write a headline, then pick a style and a shape.', ['For a carousel, click ', b('Add a slide'), ' for each point.'], ['Click ', b('Use in a post'), ' or ', b('Download'), '. Inside a post, click ', b('Add to post'), '.']), p('Designs use ready-made layouts. They are made on this computer, and nothing is sent anywhere.'), p('Colours, logo and website come from the brand. Design text works with Latin letters only; captions can use any language.')]],
    ['Manual or AI', [p('Every post can be made in two ways. Switch between them at the top of ', to('Design', 'design'), ' or a new post.'), table([['Manual', 'You write everything. This is the default and needs nothing extra.'], ['AI', 'Describe the post, and the AI writes the headline, slides, caption and hashtags. You then edit them.']]),
      ul('What you type stays on this computer. Ollama’s cloud models are not used.', 'It writes text only. The images still come from the ready-made layouts.', 'AI can invent things. Check every claim, date and price before you schedule.', 'The first time takes longest. If it is always slow, use a smaller model.')]],
    ['Set up AI on your computer', [p('AI is optional. Jdtrix does not include it: you install ', ext('Ollama', 'https://ollama.com/download'), ', a free program that runs AI models on your own computer. You do this once.'),
      ol(['Download Ollama from ', ext('ollama.com/download', 'https://ollama.com/download'), ', install it and open it. It then runs in the background.'],
        ['Open Command Prompt on Windows, or Terminal on Mac and Linux, and run ', h('code', {}, 'ollama pull llama3.2:3b'), '. This downloads a model of about 2 GB.'],
        ['In Jdtrix, open ', b('New post'), ' or ', to('Design', 'design'), ' and switch to ', b('AI'), '. If the setup steps are still shown, click ', b('Check again'), '.'],
        ['Describe your post, choose a model and click ', b('Write it'), '.']),
      p(b('How they connect. '), 'Jdtrix finds Ollama by itself at ', h('code', {}, 'http://127.0.0.1:11434'), ', an address that exists only inside this computer. There is no key, account or address to enter. Jdtrix sends your description and the brand’s name, tagline and website to Ollama, and gets the text back.'),
      ul('Both programs must run on the same computer. Jdtrix cannot use Ollama on another one, or on a changed port.', ['To add a model, run ', h('code', {}, 'ollama pull'), ' with its name from ', ext('ollama.com/library', 'https://ollama.com/library'), '. To remove one, run ', h('code', {}, 'ollama rm'), ' with its name.'], 'The internet is needed only to install Ollama and download models.', 'Not working? Open Ollama, then click Check again.')]],
    ['Change, move or delete a post', [ul(['Click a post in ', to('Posts', 'posts'), ' or ', to('Calendar', 'calendar'), ' to open it.'], ['To change when it goes out, open it and click ', b('Change date or time'), '. You can also drag it to another day in the calendar.'], 'A post that has already been sent can’t be edited. Duplicate it to make a new version.', 'Deleting a published post removes it from Jdtrix only. Delete it on Facebook or Instagram as well if you want it gone.')]],
    ['What each status means', [table([['Draft', 'Saved, not scheduled.'], ['Scheduled', 'Waiting for its time.'], ['Sending', 'Being sent, or being checked after the connection dropped.'], ['Published', 'Online. Open the post for its link.'], ['Practice run', 'Went through the schedule in practice mode. It was not posted.'], ['Needs attention', 'It failed or was missed on at least one account. Open it to see why and to send it again.']]),
      p('If the connection drops halfway, Jdtrix looks on the account to see whether the post is there. It never sends it again by itself.')]],
    ['When something goes wrong', [table([['Missed', ['Jdtrix was closed or the computer was off. Posts later than the limit in ', to('Settings', 'settings'), ' are not sent. Open the post and choose Send now.']], ['AI is slow or stops', 'Close other programs or choose a smaller model. Make sure Ollama is running.'], ['Lost access', 'Click Connect again and tick every Page and Instagram account.'], ['URL blocked, or invalid redirect', 'The redirect address in your Meta app does not match the one shown above.'], ['No Instagram account appears', 'Make it a professional account, link it to the Page, then connect again.'], ['Others can’t see the post', 'Your Meta app is still in development mode. Switch it to Live.'], ['No password store (Linux)', 'Install and unlock GNOME Keyring or KWallet.'], ['Jdtrix does not open', ['Start it again with ', h('code', {}, 'start.bat'), ' on Windows or ', h('code', {}, './start.sh'), ' on Mac and Linux.']]]),
      p('Still stuck? ', ext('Report a problem', 'https://github.com/jayanth285/Jdtrix/issues'), '. That page is public, so leave out secrets and private details.')]],
    ['Keep it running, back up and update', [ul('Posts go out only while this computer is on, online and awake, and Jdtrix is running. Closing its window stops it.', ['Download a backup in ', to('Settings', 'settings'), '. Sign-ins are not included.'], ['To restore, close Jdtrix and unpack the backup into ', h('code', {}, S.data_dir), '. This replaces what is there.'], ['To update, close Jdtrix, download the latest version from ', ext('GitHub', 'https://github.com/jayanth285/Jdtrix'), ' and start it. Your posts and settings are stored separately, so they stay.'])]]
  ];
  return [head('Help', 'How to set up Jdtrix and use it every day.'), h('div', { class: 'help' },
    h('nav', { class: 'toc', 'aria-label': 'Help topics' }, topics.map(([t], i) => h('button', { type: 'button', onclick: () => { const x = $('#help-' + i); x.scrollIntoView({ block: 'start' }); x.focus({ preventScroll: true }); } }, t))),
    h('div', { class: 'stack gap' }, topics.map(([t, body], i) => h('section', { class: 'card pad guide', id: 'help-' + i, tabindex: '-1' }, h('h2', {}, t), body))))];
}
addEventListener('hashchange', () => { render(); $('#main').focus(); scrollTo(0, 0); });
refresh(true).catch(e => $('#main').replaceChildren(empty('Can’t reach Jdtrix', e.message)));
setInterval(() => { if (!document.hidden) refresh().catch(() => {}); }, 8000);
