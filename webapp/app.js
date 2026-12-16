'use strict';
const tg = window.Telegram && window.Telegram.WebApp;
const IN_TG = !!(tg && tg.initData);
if (tg) {
  tg.ready(); tg.expand();
  try { tg.setHeaderColor('#060c16'); tg.setBackgroundColor('#060c16'); tg.disableVerticalSwipes && tg.disableVerticalSwipes(); } catch (e) {}
}
const params = new URLSearchParams(location.search);
const DEV = params.get('dev');

const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const hap = () => { try { tg && tg.HapticFeedback && tg.HapticFeedback.impactOccurred('light'); } catch (e) {} };

const S = {
  tab: 'catalog', me: null, cats: [],
  cat: 'all', sort: 'trust', q: '',
  items: null, fav: null, feed: null, board: null, boardTab: 'projects',
  pid: null, project: null, comments: null, replyTo: null, scroll: 0,
};

/* ───────── утилиты ───────── */
async function api(path, { method = 'GET', body } = {}) {
  const headers = { 'Content-Type': 'application/json' };
  if (tg && tg.initData) headers['X-Init-Data'] = tg.initData;
  else if (DEV) headers['X-Dev-User'] = DEV;
  const r = await fetch('/api' + path, { method, headers, body: body ? JSON.stringify(body) : undefined });
  if (!r.ok) {
    let m = 'Ошибка ' + r.status;
    try { const j = await r.json(); m = typeof j.detail === 'string' ? j.detail : 'Проверь введённые данные'; } catch (e) {}
    throw new Error(m);
  }
  return r.json();
}
const PALETTE = ['#1f7ae0', '#e84fb4', '#8b5cf6', '#e08a0b', '#0fa77a', '#e5484d', '#0aa3c2', '#f2682a'];
const color = s => { let h = 0; for (const ch of String(s)) h = (h * 31 + ch.codePointAt(0)) >>> 0; return PALETTE[h % PALETTE.length]; };
const catName = k => { const c = S.cats.find(x => x.key === k); return c ? `${c.emoji} ${c.name}` : k; };
const nameOf = u => u.first_name || u.username || 'Аноним';
function ago(ts) {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return 'только что';
  if (s < 3600) return Math.floor(s / 60) + ' мин назад';
  if (s < 86400) return Math.floor(s / 3600) + ' ч назад';
  return Math.floor(s / 86400) + ' дн назад';
}
let toastT;
function toast(msg) {
  const t = $('#toast'); t.textContent = msg; t.classList.add('show');
  clearTimeout(toastT); toastT = setTimeout(() => t.classList.remove('show'), 2400);
}
function openLink(url) {
  if (!url) return;
  const isTg = /^https?:\/\/(t|telegram)\.me\//.test(url);
  if (isTg && tg && tg.openTelegramLink) tg.openTelegramLink(url);
  else if (tg && tg.openLink) tg.openLink(url);
  else window.open(url, '_blank');
}
function syncItem(p) {
  for (const list of [S.items, S.fav]) {
    if (!list) continue;
    const i = list.findIndex(x => x.id === p.id);
    if (i >= 0) list[i] = p;
  }
}

/* ───────── иконки меню ───────── */
const ICONS = {
  catalog: '<path d="M3 9l1.5-5h15L21 9M3 9v11h18V9M3 9h18M9 20v-6h6v6"/>',
  feed: '<path d="M21 12a8 8 0 0 1-11.6 7.1L3 21l1.9-5.4A8 8 0 1 1 21 12z"/>',
  fav: '<polygon points="12 2.5 15 9 22 9.5 16.7 14.2 18.3 21 12 17.4 5.7 21 7.3 14.2 2 9.5 9 9"/>',
  rating: '<path d="M8 21h8M12 17v4M7 4h10v6a5 5 0 0 1-10 0V4zM7 6H4v2a3 3 0 0 0 3 3M17 6h3v2a3 3 0 0 1-3 3"/>',
};
const TABS = [['catalog', 'Каталог'], ['feed', 'Лента'], ['fav', 'Избранное'], ['rating', 'Рейтинг']];

/* ───────── карточки ───────── */
function dotHtml(p) { return `<i class="dot ${p.online === 1 ? 'on' : p.online === 0 ? 'off' : ''}"></i>`; }
function trustRing(p, big) { return `<div class="trust ${p.level} ${big ? 'big' : ''}" style="--p:${p.trust}"><span>${p.trust}</span></div>`; }
function card(p) {
  return `<article class="pcard" data-act="open" data-id="${p.id}">
    <div class="ico" style="--c:${color(p.name)}">${esc(p.name.charAt(0).toUpperCase())}</div>
    <div>
      <div class="ptitle"><b>${esc(p.name)}</b>${dotHtml(p)}</div>
      <div class="pdesc">${esc(p.short_desc)}</div>
      <div class="pmeta"><span class="tag">${esc(catName(p.category))}</span>
        <span>👍 ${p.up}</span><span>💬 ${p.comments}</span>${p.flag ? '<span class="tag warn">⚠ жалобы на скам</span>' : ''}</div>
    </div>
    ${trustRing(p)}
  </article>`;
}

/* ───────── рендер вкладок ───────── */
const SORTS = [['trust', 'По доверию'], ['new', 'Новые'], ['popular', 'Популярные'], ['discussed', 'Обсуждаемые']];
const sorters = {
  trust: (a, b) => b.trust - a.trust || b.up - a.up,
  new: (a, b) => b.created_at - a.created_at,
  popular: (a, b) => (b.favs * 2 + b.up) - (a.favs * 2 + a.up),
  discussed: (a, b) => b.comments - a.comments,
};
function filtered() {
  const q = S.q.trim().toLowerCase();
  return (S.items || [])
    .filter(p => S.cat === 'all' || p.category === S.cat)
    .filter(p => !q || p.name.toLowerCase().includes(q) || p.short_desc.toLowerCase().includes(q))
    .sort(sorters[S.sort]);
}
function catalogView() {
  return `
  <section class="hero">
    <h1>Проекты для заработка</h1>
    <p>Рейтинг доверия строится на голосах людей, отзывах о выплатах и авто-мониторинге аптайма.</p>
    <div class="row"><button class="btn main" data-act="addproject">＋ Добавить проект</button></div>
  </section>
  <label class="search"><svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>
    <input id="q" type="search" placeholder="Найти проект" value="${esc(S.q)}" autocomplete="off"></label>
  <div class="chips">
    <button class="chip ${S.cat === 'all' ? 'on' : ''}" data-act="cat" data-key="all">Все</button>
    ${S.cats.map(c => `<button class="chip ${S.cat === c.key ? 'on' : ''}" data-act="cat" data-key="${c.key}">${c.emoji} ${esc(c.name)}</button>`).join('')}
  </div>
  <div class="chips small">
    ${SORTS.map(([k, n]) => `<button class="chip ${S.sort === k ? 'on' : ''}" data-act="sort" data-key="${k}">${n}</button>`).join('')}
  </div>
  <div id="list">${listHtml()}</div>`;
}
function listHtml() {
  if (!S.items) return '<div class="empty">Загрузка…</div>';
  const list = filtered();
  if (!list.length) return '<div class="empty">Ничего не найдено.<br>Добавь проект — он появится после модерации.</div>';
  return `<div class="found">Найдено: ${list.length}</div>` + list.map(card).join('');
}
function favView() {
  if (!S.fav) return '<div class="empty">Загрузка…</div>';
  return `<div class="title">Избранное</div><div class="found">Бот напишет тебе, если проект упадёт или вернётся онлайн.</div>` +
    (S.fav.length ? S.fav.map(card).join('') : '<div class="empty">Пока пусто.<br>Нажми ⭐ на странице проекта.</div>');
}
const FEED_ICON = { comment: '💬', project_added: '🆕', status_down: '🔴', status_up: '🟢' };
function feedView() {
  if (!S.feed) return '<div class="empty">Загрузка…</div>';
  const body = S.feed.map(i => {
    const proj = `<b>${esc(i.project_name)}</b>`;
    const txt = {
      comment: `<b>${esc(nameOf(i))}</b> о ${proj}: <q>${esc(i.text)}</q>`,
      project_added: `Новый проект ${proj}`,
      status_down: `${proj} не отвечает`,
      status_up: `${proj} снова онлайн`,
    }[i.type] || proj;
    return `<div class="fitem" data-act="open" data-id="${i.project_id}"><div class="fic">${FEED_ICON[i.type] || '•'}</div>
      <div><div class="ftxt">${txt}</div><div class="fago">${ago(i.ts)}</div></div></div>`;
  }).join('');
  return `<div class="title">Лента</div>` + (body || '<div class="empty">Здесь появятся комментарии и события проектов.</div>');
}
function ratingView() {
  const seg = `<div class="seg"><button class="${S.boardTab === 'projects' ? 'on' : ''}" data-act="seg" data-key="projects">Проекты</button>
    <button class="${S.boardTab === 'people' ? 'on' : ''}" data-act="seg" data-key="people">Люди</button></div>`;
  if (!S.board) return `<div class="title">Рейтинг</div>${seg}<div class="empty">Загрузка…</div>`;
  let body;
  if (S.boardTab === 'projects') {
    body = S.board.projects.length
      ? S.board.projects.map((p, i) => `<div class="prow"><div class="rank">${['🥇', '🥈', '🥉'][i] || i + 1}</div>${card(p)}</div>`).join('')
      : '<div class="empty">Рейтинг появится, когда люди начнут голосовать.</div>';
  } else {
    body = S.board.people.length
      ? S.board.people.map((u, i) => `<div class="pcard" style="grid-template-columns:30px 44px 1fr auto;cursor:default">
          <div class="rank">${['🥇', '🥈', '🥉'][i] || i + 1}</div>
          <div class="av" style="--c:${color(nameOf(u))};width:44px;height:44px">${esc(nameOf(u).charAt(0).toUpperCase())}</div>
          <div><b>${esc(nameOf(u))}${u.is_me ? ' (ты)' : ''}</b><div class="muted" style="font-size:12.5px">💬 ${u.comments} · ♥ ${u.likes}</div></div>
          <b style="color:var(--teal)">${u.karma}</b></div>`).join('')
      : '<div class="empty">Пиши комментарии и получай лайки — попадёшь в топ.</div>';
  }
  return `<div class="title">Рейтинг</div>${seg}${body}`;
}

/* ───────── страница проекта ───────── */
function projectShell() {
  return `${IN_TG ? '' : '<div class="backrow"><button class="btn" data-act="back">← Назад</button></div>'}
    <div id="pp"></div><div id="cm"></div>`;
}
function paintProject() {
  const p = S.project, el = $('#pp');
  if (!el) return;
  if (!p) { el.innerHTML = '<div class="empty">Загрузка…</div>'; return; }
  const st = p.online === 1 ? `<i class="dot on"></i>Онлайн` : p.online === 0 ? `<i class="dot off"></i>Не отвечает` : `<i class="dot"></i>Проверяется…`;
  const extra = [p.uptime != null ? `аптайм 7д ${p.uptime}%` : '', p.online === 1 && p.latency ? `${p.latency} мс` : ''].filter(Boolean).join(' · ');
  const lvlText = { good: 'Высокое доверие', mid: 'Нужна осторожность', bad: 'Высокий риск' }[p.level];
  const total = p.paid + p.unpaid + p.scam;
  const seg = (n, c) => total ? `<i style="width:${n / total * 100}%;background:${c}"></i>` : '';
  const v = (k, emoji, label, n) => `<button class="btn ${p.my_verdict === k ? 'on' : ''}" data-act="verdict" data-v="${k}"><span>${emoji}</span><b>${n}</b>${label}</button>`;
  el.innerHTML = `
    <div class="phead"><div class="ico big" style="--c:${color(p.name)}">${esc(p.name.charAt(0).toUpperCase())}</div>
      <div><h2>${esc(p.name)}</h2><div class="pmeta"><span class="tag">${esc(catName(p.category))}</span></div>
      <div class="status">${st}${extra ? ' · ' + extra : ''}</div></div></div>
    <div class="actions">
      <button class="btn main" data-act="link" data-url="${esc(p.url)}">Открыть проект ↗</button>
      ${p.tg_url ? `<button class="btn" data-act="link" data-url="${esc(p.tg_url)}">✈️ Telegram</button>` : ''}
      <button class="btn ${p.my_fav ? 'on' : ''} ${p.tg_url ? '' : 'wide'}" data-act="fav">${p.my_fav ? '⭐ В избранном' : '☆ В избранное'}</button>
    </div>
    <div class="box"><div class="trustrow">${trustRing(p, true)}
      <div><div class="lvl ${p.level}">${lvlText}</div>
      <small>Индекс доверия из голосов, отзывов о выплатах и аптайма.${p.flag ? ' <b style="color:var(--bad)">Много жалоб на скам.</b>' : ''}</small></div></div></div>
    ${p.description ? `<div class="box"><h3>О проекте</h3><div class="desc">${esc(p.description)}</div></div>` : `<div class="box"><div class="desc">${esc(p.short_desc)}</div></div>`}
    <div class="box"><h3>Нравится проект?</h3><div class="votes">
      <button class="btn up ${p.my_vote === 1 ? 'on' : ''}" data-act="vote" data-v="1">👍 ${p.up}</button>
      <button class="btn dn ${p.my_vote === -1 ? 'on' : ''}" data-act="vote" data-v="-1">👎 ${p.down}</button></div></div>
    <div class="box"><h3>Платит ли проект?</h3>
      <div class="verd">${v('paid', '💸', 'Платит', p.paid)}${v('unpaid', '⏳', 'Не платит', p.unpaid)}${v('scam', '🚩', 'Скам', p.scam)}</div>
      <div class="bar">${seg(p.paid, 'var(--good)')}${seg(p.unpaid, 'var(--mid)')}${seg(p.scam, 'var(--bad)')}</div>
      <div class="hint">Голосуй только если реально пробовал. Повторное нажатие снимает голос.</div></div>`;
}
function commentHtml(c, isReply) {
  const n = nameOf(c);
  return `<div class="cm ${isReply ? 'reply' : ''}"><div class="av" style="--c:${color(n)}">${esc(n.charAt(0).toUpperCase())}</div>
    <div class="cb"><div class="ch"><b>${esc(n)}</b>${c.is_admin_author ? '<i class="adm">админ</i>' : ''}<span>${ago(c.created_at)}</span></div>
      <div class="ct">${esc(c.text)}</div>
      <div class="ca"><button class="${c.liked ? 'on' : ''}" data-act="like" data-id="${c.id}">♥ ${c.likes || ''}</button>
        <button data-act="reply" data-id="${c.id}">Ответить</button>
        ${c.can_delete ? `<button data-act="delcm" data-id="${c.id}">Удалить</button>` : ''}</div>
      ${isReply ? '' : (S.comments.filter(r => r.parent_id === c.id).map(r => commentHtml(r, true)).join(''))}
    </div></div>`;
}
function paintComments() {
  const el = $('#cm'); if (!el) return;
  const n = S.comments ? S.comments.length : (S.project ? S.project.comments : 0);
  let body;
  if (!S.comments) body = '<div class="empty">Загрузка…</div>';
  else {
    const roots = S.comments.filter(c => !c.parent_id).reverse();
    body = roots.length ? roots.map(c => commentHtml(c, false)).join('') : '<div class="empty">Пока тихо. Напиши первым — как у тебя с выплатами?</div>';
  }
  el.innerHTML = `<div class="box"><h3>Обсуждение · ${n}</h3>${body}</div>`;
}
function paintComposer() {
  const c = $('#composer');
  const rp = S.replyTo ? `<div class="rp"><span>Ответ для <b>${esc(S.replyTo.name)}</b></span><button data-act="cancelreply">✕</button></div>` : '';
  const keep = $('#ci') ? $('#ci').value : '';
  c.innerHTML = `${rp}<div class="crow"><input id="ci" maxlength="1000" placeholder="Написать комментарий…" autocomplete="off"><button class="send" data-act="send">➤</button></div>`;
  $('#ci').value = keep;
}

async function openProject(id) {
  S.scroll = window.scrollY;
  S.pid = id; S.replyTo = null; S.comments = null;
  S.project = (S.items || []).concat(S.fav || []).find(p => p.id === id) || null;
  render();
  window.scrollTo(0, 0);
  try {
    const [p, c] = await Promise.all([api('/projects/' + id), api(`/projects/${id}/comments`)]);
    if (S.pid !== id) return;
    S.project = p; S.comments = c.items; syncItem(p);
    paintProject(); paintComments();
  } catch (e) { toast(e.message); closeProject(); }
}
function closeProject() {
  S.pid = null; S.project = null; S.comments = null; S.replyTo = null;
  render();
  window.scrollTo(0, S.scroll || 0);
}

/* ───────── шторка «Добавить проект» ───────── */
function openSheet() {
  const sh = $('#sheet'); sh.hidden = false;
  sh.innerHTML = `<div class="sheet-bg" data-act="closesheet"></div><div class="sheet-box">
    <h3>Добавить проект</h3>
    <label class="f"><span>Название</span><input id="f_name" maxlength="40" placeholder="Например, Rollercoin"></label>
    <label class="f"><span>Категория</span><select id="f_cat">${S.cats.map(c => `<option value="${c.key}">${c.emoji} ${esc(c.name)}</option>`).join('')}</select></label>
    <label class="f"><span>Ссылка на проект</span><input id="f_url" inputmode="url" placeholder="https://…"></label>
    <label class="f"><span>Telegram (необязательно)</span><input id="f_tg" placeholder="@username или t.me/…"></label>
    <label class="f"><span>Коротко, в чём суть (до 120 символов)</span><input id="f_short" maxlength="120"></label>
    <label class="f"><span>Подробнее: как зарабатывать, вывод, условия</span><textarea id="f_desc" maxlength="1500"></textarea></label>
    <button class="btn main block" data-act="submit">Отправить на модерацию</button></div>`;
  if (tg) tg.BackButton.show();
}
function closeSheet() { const sh = $('#sheet'); sh.hidden = true; sh.innerHTML = ''; syncBack(); }
async function submitProject() {
  const v = id => $(id).value.trim();
  const body = { name: v('#f_name'), category: $('#f_cat').value, url: v('#f_url'), tg_url: v('#f_tg'), short_desc: v('#f_short'), description: v('#f_desc') };
  if (body.name.length < 2 || !body.url || body.short_desc.length < 5) return toast('Заполни название, ссылку и описание');
  const r = await api('/projects', { method: 'POST', body });
  closeSheet();
  toast(r.status === 'approved' ? 'Проект добавлен ✅' : 'Отправлено на модерацию ✅');
  if (r.status === 'approved') { S.items = (await api('/projects')).items; render(); }
}

/* ───────── роутинг и рендер ───────── */
function syncBack() { if (tg) { (S.pid != null || !$('#sheet').hidden) ? tg.BackButton.show() : tg.BackButton.hide(); } }
function render() {
  const inProject = S.pid != null;
  $('#tabs').hidden = inProject;
  $('#composer').hidden = !inProject;
  const view = $('#view');
  if (inProject) {
    view.innerHTML = projectShell(); paintProject(); paintComments(); paintComposer();
  } else {
    $('#tabs').innerHTML = TABS.map(([k, n]) => `<button class="${S.tab === k ? 'on' : ''}" data-act="tab" data-key="${k}">
      <svg viewBox="0 0 24 24">${ICONS[k]}</svg>${n}</button>`).join('');
    view.innerHTML = { catalog: catalogView, feed: feedView, fav: favView, rating: ratingView }[S.tab]();
  }
  syncBack();
}
async function loadTab(tab) {
  if (tab === 'catalog') S.items = (await api('/projects')).items;
  if (tab === 'fav') S.fav = (await api('/favorites')).items;
  if (tab === 'feed') S.feed = (await api('/feed')).items;
  if (tab === 'rating') S.board = await api('/leaderboard');
}

/* ───────── действия ───────── */
const actions = {
  async tab(el) {
    S.tab = el.dataset.key; hap(); render(); window.scrollTo(0, 0);
    await loadTab(S.tab); if (S.pid == null) render();
  },
  open: (el) => openProject(+el.dataset.id),
  back: () => closeProject(),
  cat(el) { S.cat = el.dataset.key; hap(); render(); },
  sort(el) { S.sort = el.dataset.key; hap(); render(); },
  async seg(el) { S.boardTab = el.dataset.key; render(); },
  addproject: () => openSheet(),
  closesheet: () => closeSheet(),
  submit: () => submitProject(),
  link: (el) => openLink(el.dataset.url),
  async vote(el) {
    const v = +el.dataset.v; hap();
    S.project = await api(`/projects/${S.pid}/vote`, { method: 'POST', body: { value: S.project.my_vote === v ? 0 : v } });
    syncItem(S.project); paintProject();
  },
  async verdict(el) {
    const v = el.dataset.v; hap();
    S.project = await api(`/projects/${S.pid}/verdict`, { method: 'POST', body: { verdict: S.project.my_verdict === v ? null : v } });
    syncItem(S.project); paintProject();
  },
  async fav() {
    hap();
    S.project = await api(`/projects/${S.pid}/favorite`, { method: 'POST', body: { on: !S.project.my_fav } });
    syncItem(S.project); S.fav = null; paintProject();
    toast(S.project.my_fav ? 'Добавлено — напишу, если проект упадёт' : 'Убрано из избранного');
  },
  async like(el) {
    const id = +el.dataset.id, r = await api(`/comments/${id}/like`, { method: 'POST' });
    const c = S.comments.find(x => x.id === id); c.liked = r.liked; c.likes = r.likes; paintComments();
  },
  reply(el) {
    const c = S.comments.find(x => x.id === +el.dataset.id);
    S.replyTo = { id: c.id, name: nameOf(c) }; paintComposer(); $('#ci').focus();
  },
  cancelreply() { S.replyTo = null; paintComposer(); },
  async delcm(el) {
    if (tg && tg.showConfirm) {
      const ok = await new Promise(res => tg.showConfirm('Удалить комментарий?', res));
      if (!ok) return;
    } else if (!confirm('Удалить комментарий?')) return;
    await api('/comments/' + el.dataset.id, { method: 'DELETE' });
    await reloadComments();
  },
  async send() {
    const input = $('#ci'), text = input.value.trim();
    if (!text) return;
    await api(`/projects/${S.pid}/comments`, { method: 'POST', body: { text, parent_id: S.replyTo ? S.replyTo.id : null } });
    input.value = ''; S.replyTo = null; hap();
    await reloadComments(); paintComposer();
  },
};
async function reloadComments() {
  const c = await api(`/projects/${S.pid}/comments`);
  S.comments = c.items; S.project.comments = c.items.length; syncItem(S.project); paintComments();
}

document.addEventListener('click', async ev => {
  const el = ev.target.closest('[data-act]');
  if (!el || !actions[el.dataset.act]) return;
  try { await actions[el.dataset.act](el); } catch (e) { toast(e.message); }
});
document.addEventListener('input', ev => {
  if (ev.target.id === 'q') { S.q = ev.target.value; const l = $('#list'); if (l) l.innerHTML = listHtml(); }
});
document.addEventListener('keydown', ev => {
  if (ev.key === 'Enter' && ev.target.id === 'ci') { ev.preventDefault(); actions.send().catch(e => toast(e.message)); }
});
if (tg) tg.BackButton.onClick(() => { if (!$('#sheet').hidden) closeSheet(); else if (S.pid != null) closeProject(); });

/* ───────── старт ───────── */
(async function boot() {
  try {
    const me = await api('/me');
    S.me = me.user; S.cats = me.categories;
  } catch (e) {
    $('#tabs').hidden = true;
    $('#view').innerHTML = `<div class="empty" style="padding-top:30vh">${esc(e.message)}</div>`;
    return;
  }
  render();
  try { S.items = (await api('/projects')).items; } catch (e) { toast(e.message); }
  if (S.pid == null) render();
  const sp = (tg && tg.initDataUnsafe && tg.initDataUnsafe.start_param) || '';
  const deep = params.get('p') || (/^p_\d+$/.test(sp) ? sp.slice(2) : '');
  if (/^\d+$/.test(deep)) openProject(+deep);
})();
