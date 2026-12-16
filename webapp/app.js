'use strict';
const tg = window.Telegram && window.Telegram.WebApp;
const IN_TG = !!(tg && tg.initData);
if (tg) {
  tg.ready(); tg.expand();
  try { tg.setHeaderColor('#050505'); tg.setBackgroundColor('#050505'); tg.disableVerticalSwipes && tg.disableVerticalSwipes(); } catch (e) {}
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

/* ───────── набор иконок (жирные плоские, currentColor) ───────── */
const PIP = (x, y) => `M${x - 1.3} ${y}a1.3 1.3 0 1 0 2.6 0a1.3 1.3 0 1 0-2.6 0z`;
const IC = {
  /* категории */
  sms: '<path fill-rule="evenodd" d="M8 2h8a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2zM8.5 5v11h7V5h-7zm3.5 12.8a1.1 1.1 0 1 0 0 2.2 1.1 1.1 0 0 0 0-2.2z"/>',
  traffic: '<rect x="3" y="13" width="4.6" height="8" rx="1.3"/><rect x="9.7" y="8" width="4.6" height="13" rx="1.3"/><rect x="16.4" y="3" width="4.6" height="18" rx="1.3"/>',
  mining: '<path class="s" d="M4.5 20 13.2 4.5"/><path class="s" d="M7 6.5C10 3 16.5 3.2 19.5 8"/>',
  airdrop: '<path d="M12 3C7.2 3 3.6 6.4 3.1 11h17.8C20.4 6.4 16.8 3 12 3z"/><path class="s" style="stroke-width:1.8" d="M5 13l6 6.2M19 13l-6 6.2M12 13v6"/><rect x="9.4" y="18.6" width="5.2" height="3.4" rx="1"/>',
  tgapps: '<path fill-rule="evenodd" d="M7.2 7h9.6a5.2 5.2 0 0 1 5 4.1l.8 4.3a3.2 3.2 0 0 1-5.5 2.7L15 16.2H9l-2.1 1.9a3.2 3.2 0 0 1-5.5-2.7l.8-4.3A5.2 5.2 0 0 1 7.2 7zM6.4 9.4v1.4H5v1.6h1.4v1.4H8v-1.4h1.4v-1.6H8V9.4H6.4zm10.1 1.1a1 1 0 1 0 0 2 1 1 0 0 0 0-2zm2.4 1.6a1 1 0 1 0 0 2 1 1 0 0 0 0-2z"/>',
  bots: '<path fill-rule="evenodd" d="M12 2a1.5 1.5 0 0 1 .75 2.8V7H17a3 3 0 0 1 3 3v8a3 3 0 0 1-3 3H7a3 3 0 0 1-3-3v-8a3 3 0 0 1 3-3h4.25V4.8A1.5 1.5 0 0 1 12 2zM8.5 11.5a1.5 1.5 0 1 0 0 3 1.5 1.5 0 0 0 0-3zm7 0a1.5 1.5 0 1 0 0 3 1.5 1.5 0 0 0 0-3zM9 17.2h6v1.6H9v-1.6z"/>',
  tasks: '<path fill-rule="evenodd" d="M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zM6.5 12.2l1.7-1.7 2.4 2.4 5.2-5.1 1.7 1.7-6.9 6.9-4.1-4.2z"/>',
  games: `<path fill-rule="evenodd" d="M6 3h12a3 3 0 0 1 3 3v12a3 3 0 0 1-3 3H6a3 3 0 0 1-3-3V6a3 3 0 0 1 3-3z${PIP(8, 8)}${PIP(16, 8)}${PIP(12, 12)}${PIP(8, 16)}${PIP(16, 16)}"/>`,
  other: '<path d="M12 2l2.3 7.7L22 12l-7.7 2.3L12 22l-2.3-7.7L2 12l7.7-2.3z"/>',
  /* реакции */
  up: '<path d="M1 21h4V9H1v12zm22-11c0-1.1-.9-2-2-2h-6.31l.95-4.57.03-.32c0-.41-.17-.79-.44-1.06L14.17 1 7.59 7.59C7.22 7.95 7 8.45 7 9v10c0 1.1.9 2 2 2h9c.83 0 1.54-.5 1.84-1.22l3.02-7.05c.09-.23.14-.47.14-.73v-2z"/>',
  down: '<g transform="rotate(180 12 12)"><path d="M1 21h4V9H1v12zm22-11c0-1.1-.9-2-2-2h-6.31l.95-4.57.03-.32c0-.41-.17-.79-.44-1.06L14.17 1 7.59 7.59C7.22 7.95 7 8.45 7 9v10c0 1.1.9 2 2 2h9c.83 0 1.54-.5 1.84-1.22l3.02-7.05c.09-.23.14-.47.14-.73v-2z"/></g>',
  paid: '<path fill-rule="evenodd" d="M3 6h18a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1zm9 3a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM5 9.5h2v1H5zm12 4h2v1h-2z"/>',
  wait: '<path d="M6 2h12v4.5a2 2 0 0 1-.6 1.4L13.5 12l3.9 4.1a2 2 0 0 1 .6 1.4V22H6v-4.5a2 2 0 0 1 .6-1.4l3.9-4.1-3.9-4.1A2 2 0 0 1 6 6.5V2z"/>',
  flag: '<path d="M5 2.5a1 1 0 0 1 2 0v19a1 1 0 0 1-2 0z"/><path d="M8 3.5h11.5l-2.6 4.6 2.6 4.6H8z"/>',
  alert: '<path fill-rule="evenodd" d="M12 2.6 22.4 20.6H1.6L12 2.6zM11 9v5.2h2V9h-2zm0 6.6v2h2v-2h-2z"/>',
  /* интерфейс */
  chat: '<path d="M4 3h16a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2h-7l-5.2 4V18H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z"/>',
  heart: '<path d="M12 21.2S3.2 15.9 3.2 9.6A4.9 4.9 0 0 1 12 7a4.9 4.9 0 0 1 8.8 2.6c0 6.3-8.8 11.6-8.8 11.6z"/>',
  star: '<path d="M12 2.4l2.95 6.1 6.65.85-4.9 4.65 1.25 6.6L12 17.3l-5.95 3.3 1.25-6.6-4.9-4.65 6.65-.85z"/>',
  staro: '<path class="s" style="stroke-width:2" d="M12 2.4l2.95 6.1 6.65.85-4.9 4.65 1.25 6.6L12 17.3l-5.95 3.3 1.25-6.6-4.9-4.65 6.65-.85z"/>',
  out: '<path class="s" d="M7 17 17 7M8.5 7H17v8.5"/>',
  plus: '<path class="s" d="M12 5v14M5 12h14"/>',
  send: '<path fill-rule="evenodd" d="M21.5 3 2.5 10.4l6 2.3 2.3 7 3.1-3.3 4.8 3.6L21.5 3zM9.4 12.4l8.5-5.3-6.7 6.4-.4 3.2-1.4-4.3z"/>',
  /* вкладки */
  t_catalog: '<rect x="3" y="3" width="8" height="8" rx="2"/><rect x="13" y="3" width="8" height="8" rx="2"/><rect x="3" y="13" width="8" height="8" rx="2"/><rect x="13" y="13" width="8" height="8" rx="2"/>',
  t_rating: '<path d="M7 3h10v6a5 5 0 0 1-10 0V3z"/><path class="s" style="stroke-width:2" d="M7 5H4v2a3 3 0 0 0 3 3M17 5h3v2a3 3 0 0 1-3 3M12 14v4M8 21h8"/>',
};
IC.tg = IC.send; IC.check = IC.tasks; IC.spark = IC.other; IC.t_feed = IC.chat; IC.t_fav = IC.star;
const ic = (n, sz = 18) => `<svg class="ic" width="${sz}" height="${sz}" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">${IC[n] || ''}</svg>`;
const catHtml = k => { const c = S.cats.find(x => x.key === k); return c ? `${ic(k, 14)}<span>${esc(c.name)}</span>` : esc(k); };
const TABS = [['catalog', 'Каталог'], ['feed', 'Лента'], ['fav', 'Избранное'], ['rating', 'Рейтинг']];

/* ───────── карточки ───────── */
function dotHtml(p) { return `<i class="dot ${p.online === 1 ? 'on' : p.online === 0 ? 'off' : ''}"></i>`; }
function trustRing(p, big) { return `<div class="score ${p.level} ${big ? 'big' : ''}">${p.trust}</div>`; }
function card(p) {
  return `<article class="pcard" data-act="open" data-id="${p.id}">
    <div class="ico" style="--c:${color(p.name)}">${esc(p.name.charAt(0).toUpperCase())}</div>
    <div class="pmain">
      <div class="ptitle"><b>${esc(p.name)}</b>${dotHtml(p)}${p.flag ? '<span class="tag warn">скам?</span>' : ''}</div>
      <div class="pdesc">${esc(p.short_desc)}</div>
      <div class="pmeta"><span class="mc">${catHtml(p.category)}</span><i>·</i><span class="mc">${ic('up', 13)} ${p.up}</span><i>·</i><span class="mc">${ic('chat', 13)} ${p.comments}</span></div>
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
  <header class="top"><h1>Проекты</h1><button class="add" data-act="addproject">${ic('plus', 14)} Добавить</button></header>
  <label class="search"><svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>
    <input id="q" type="search" placeholder="Найти проект" value="${esc(S.q)}" autocomplete="off"></label>
  <div class="chips">
    <button class="chip ${S.cat === 'all' ? 'on' : ''}" data-act="cat" data-key="all">Все</button>
    ${S.cats.map(c => `<button class="chip ${S.cat === c.key ? 'on' : ''}" data-act="cat" data-key="${c.key}">${ic(c.key, 15)} ${esc(c.name)}</button>`).join('')}
  </div>
  <div class="sorts">
    ${SORTS.map(([k, n]) => `<button class="${S.sort === k ? 'on' : ''}" data-act="sort" data-key="${k}">${n}</button>`).join('')}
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
    (S.fav.length ? S.fav.map(card).join('') : '<div class="empty">Пока пусто.<br>Нажми на звезду на странице проекта.</div>');
}
const FEED_ICON = { comment: 'chat', project_added: 'spark', status_down: 'alert', status_up: 'check' };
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
    return `<div class="fitem" data-act="open" data-id="${i.project_id}"><div class="fic ${i.type}">${ic(FEED_ICON[i.type] || 'spark', 18)}</div>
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
      ? S.board.projects.map((p, i) => `<div class="prow"><div class="rank${i < 3 ? ' top' : ''}">${i + 1}</div>${card(p)}</div>`).join('')
      : '<div class="empty">Рейтинг появится, когда люди начнут голосовать.</div>';
  } else {
    body = S.board.people.length
      ? S.board.people.map((u, i) => `<div class="pcard" style="grid-template-columns:30px 44px 1fr auto;cursor:default">
          <div class="rank${i < 3 ? ' top' : ''}">${i + 1}</div>
          <div class="av" style="--c:${color(nameOf(u))};width:44px;height:44px">${esc(nameOf(u).charAt(0).toUpperCase())}</div>
          <div><b>${esc(nameOf(u))}${u.is_me ? ' (ты)' : ''}</b><div class="muted" style="font-size:12.5px">${ic('chat', 12)} ${u.comments} · ${ic('heart', 12)} ${u.likes}</div></div>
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
  const status = p.online === 1 ? '<i class="dot on"></i>Онлайн' : p.online === 0 ? '<i class="dot off"></i>Не отвечает' : '<i class="dot"></i>Проверяется';
  const lvl = { good: 'надёжный', mid: 'осторожно', bad: 'риск' }[p.level];
  const total = p.paid + p.unpaid + p.scam;
  const seg = (n, c) => total ? `<i style="width:${n / total * 100}%;background:${c}"></i>` : '';
  const v = (k, emoji, label, n) => `<button class="${p.my_verdict === k ? 'on' : ''}" data-act="verdict" data-v="${k}">${emoji}<span>${label}</span><b>${n}</b></button>`;
  el.innerHTML = `
    <section class="pf">
      <div class="pf-top"><span>${catHtml(p.category)}</span><span>${status}</span></div>
      <h2>${esc(p.name)}</h2>
      <p>${esc(p.short_desc)}</p>
      <div class="pf-act">
        <button class="pill" data-act="link" data-url="${esc(p.url)}">Открыть ${ic('out', 18)}</button>
        ${p.tg_url ? `<button class="pill sq" data-act="link" data-url="${esc(p.tg_url)}" aria-label="Telegram">${ic('tg', 20)}</button>` : ''}
        <button class="pill sq ${p.my_fav ? 'on' : ''}" data-act="fav" aria-label="Избранное">${ic(p.my_fav ? 'star' : 'staro', 20)}</button>
      </div>
    </section>
    <div class="stats">
      <div><span class="sc ${p.level}">${p.trust}</span><small>Доверие · ${lvl}</small></div>
      <div><b>${p.uptime != null ? p.uptime + '%' : '—'}</b><small>Аптайм 7 дн</small></div>
      <div><b>${p.online === 1 && p.latency ? p.latency + ' мс' : '—'}</b><small>Отклик</small></div>
    </div>
    ${p.flag ? `<div class="alert">${ic('alert', 16)} Много жалоб на скам. Будь осторожен с вводом средств.</div>` : ''}
    ${p.description ? `<p class="desc">${esc(p.description)}</p>` : ''}
    <div class="box">
      <div class="rrow"><span>Нравится проект?</span><div class="votes">
        <button class="${p.my_vote === 1 ? 'on up' : ''}" data-act="vote" data-v="1">${ic('up', 18)} ${p.up}</button>
        <button class="${p.my_vote === -1 ? 'on dn' : ''}" data-act="vote" data-v="-1">${ic('down', 18)} ${p.down}</button></div></div>
      <div class="rrow col"><span>Платит ли проект?</span>
        <div class="verd">${v('paid', ic('paid', 24), 'Платит', p.paid)}${v('unpaid', ic('wait', 24), 'Не платит', p.unpaid)}${v('scam', ic('flag', 24), 'Скам', p.scam)}</div>
        <div class="bar">${seg(p.paid, 'var(--good)')}${seg(p.unpaid, 'var(--mid)')}${seg(p.scam, 'var(--bad)')}</div></div>
      <div class="hint">Голосуй, только если пробовал сам. Повторное нажатие снимает голос.</div>
    </div>`;
}
function commentHtml(c, isReply) {
  const n = nameOf(c);
  return `<div class="cm ${isReply ? 'reply' : ''}"><div class="av" style="--c:${color(n)}">${esc(n.charAt(0).toUpperCase())}</div>
    <div class="cb"><div class="ch"><b>${esc(n)}</b>${c.is_admin_author ? '<i class="adm">админ</i>' : ''}<span>${ago(c.created_at)}</span></div>
      <div class="ct">${esc(c.text)}</div>
      <div class="ca"><button class="${c.liked ? 'on' : ''}" data-act="like" data-id="${c.id}">${ic('heart', 14)} ${c.likes || ''}</button>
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
  el.innerHTML = `<div class="cmwrap"><h3 class="ctitle">Обсуждение · ${n}</h3>${body}</div>`;
}
function paintComposer() {
  const c = $('#composer');
  const rp = S.replyTo ? `<div class="rp"><span>Ответ для <b>${esc(S.replyTo.name)}</b></span><button data-act="cancelreply">✕</button></div>` : '';
  const keep = $('#ci') ? $('#ci').value : '';
  c.innerHTML = `${rp}<div class="crow"><input id="ci" maxlength="1000" placeholder="Написать комментарий…" autocomplete="off"><button class="send" data-act="send">${ic('send', 20)}</button></div>`;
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
    <label class="f"><span>Категория</span><select id="f_cat">${S.cats.map(c => `<option value="${c.key}">${esc(c.name)}</option>`).join('')}</select></label>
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
  toast(r.status === 'approved' ? 'Проект добавлен' : 'Отправлено на модерацию');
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
      ${ic('t_' + k, 24)}${n}</button>`).join('');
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
