'use strict';
const tg = window.Telegram && window.Telegram.WebApp;
const IN_TG = !!(tg && tg.initData);
if (tg) {
  tg.ready(); tg.expand();
  try { tg.setHeaderColor('#101110'); tg.setBackgroundColor('#101110'); tg.disableVerticalSwipes && tg.disableVerticalSwipes(); } catch (e) {}
}
const params = new URLSearchParams(location.search);
const DEV = params.get('dev');

const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const hap = () => { try { tg && tg.HapticFeedback && tg.HapticFeedback.impactOccurred('light'); } catch (e) {} };

const S = {
  tab: 'catalog', me: null, cats: [],
  section: null, catalogKind:'projects', cat: 'all', sort: 'new', q: '', flt: {},
  items: null, catalogError: null, supportReady: false, authorProjects: [], communityChats: [], fav: null, feed: null, board: null, boardTab: 'projects',
  deals: {}, dealSection: 'vibe', dealsEnabled: false, promoList: null, promoQuery: '', promoSearch: null,
  pid: null, project: null, comments: null, proofs: [], replyTo: null, scroll: 0,
  featured: [], profile: null, proofImg: null, live: null, liveFilter: "all", watch: {},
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
  banks: '<path d="M12 2 2 7v2h20V7L12 2zM4 10h3v8H4zm6.5 0h3v8h-3zm6.5 0h3v8h-3zM2 19h20v3H2z"/>',
  crypto_cards: '<path fill-rule="evenodd" d="M3 4h18a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zm0 4v3h18V8zM4 15v2h7v-2z"/>',
  other: '<path d="M12 2l2.3 7.7L22 12l-7.7 2.3L12 22l-2.3-7.7L2 12l7.7-2.3z"/>',
  /* реакции */
  up: '<path d="M1 21h4V9H1v12zm22-11c0-1.1-.9-2-2-2h-6.31l.95-4.57.03-.32c0-.41-.17-.79-.44-1.06L14.17 1 7.59 7.59C7.22 7.95 7 8.45 7 9v10c0 1.1.9 2 2 2h9c.83 0 1.54-.5 1.84-1.22l3.02-7.05c.09-.23.14-.47.14-.73v-2z"/>',
  down: '<g transform="rotate(180 12 12)"><path d="M1 21h4V9H1v12zm22-11c0-1.1-.9-2-2-2h-6.31l.95-4.57.03-.32c0-.41-.17-.79-.44-1.06L14.17 1 7.59 7.59C7.22 7.95 7 8.45 7 9v10c0 1.1.9 2 2 2h9c.83 0 1.54-.5 1.84-1.22l3.02-7.05c.09-.23.14-.47.14-.73v-2z"/></g>',
  paid: '<path fill-rule="evenodd" d="M3 6h18a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1zm9 3a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM5 9.5h2v1H5zm12 4h2v1h-2z"/>',
  wait: '<path d="M6 2h12v4.5a2 2 0 0 1-.6 1.4L13.5 12l3.9 4.1a2 2 0 0 1 .6 1.4V22H6v-4.5a2 2 0 0 1 .6-1.4l3.9-4.1-3.9-4.1A2 2 0 0 1 6 6.5V2z"/>',
  flag: '<path d="M5 2.5a1 1 0 0 1 2 0v19a1 1 0 0 1-2 0z"/><path d="M8 3.5h11.5l-2.6 4.6 2.6 4.6H8z"/>',
  calc: '<path fill-rule="evenodd" d="M6 2h12a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2zm1 2.5v3h10v-3H7zM7.5 11a1.2 1.2 0 1 0 0 2.4 1.2 1.2 0 0 0 0-2.4zm4.5 0a1.2 1.2 0 1 0 0 2.4 1.2 1.2 0 0 0 0-2.4zm4.5 0a1.2 1.2 0 1 0 0 2.4 1.2 1.2 0 0 0 0-2.4zM7.5 15.6a1.2 1.2 0 1 0 0 2.4 1.2 1.2 0 0 0 0-2.4zm4.5 0a1.2 1.2 0 1 0 0 2.4 1.2 1.2 0 0 0 0-2.4zm4.5 0a1.2 1.2 0 1 0 0 2.4 1.2 1.2 0 0 0 0-2.4z"/>',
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
IC.shield = '<path fill-rule="evenodd" d="M12 2l8 3v6c0 5-3.4 9.3-8 11-4.6-1.7-8-6-8-11V5l8-3zm-1.2 13.2 5.4-5.4-1.4-1.4-4 4-1.8-1.8-1.4 1.4 3.2 3.2z"/>';
IC.t_profile = '<circle cx="12" cy="8" r="4.6"/><path d="M3.5 21.5c.6-4.6 4-7.2 8.5-7.2s7.9 2.6 8.5 7.2z"/>';
IC.camera = '<path fill-rule="evenodd" d="M8.5 4 7.2 6H4a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-3.2l-1.3-2h-7zM12 9a4 4 0 1 1 0 8 4 4 0 0 1 0-8z"/>';
IC.bolt = '<path d="M13.5 2 4 13.5h6.2L9.5 22 20 9.8h-6.4z"/>';
IC.eye = '<path fill-rule="evenodd" d="M12 5C6.5 5 2.7 9 1.5 12c1.2 3 5 7 10.5 7s9.3-4 10.5-7C21.3 9 17.5 5 12 5zm0 3.5a3.5 3.5 0 1 1 0 7 3.5 3.5 0 0 1 0-7z"/>';
IC.users = '<circle cx="9" cy="8" r="3.8"/><path d="M1.5 20c.5-3.8 3.4-6 7.5-6s7 2.2 7.5 6z"/><circle cx="17.5" cy="9" r="3"/><path d="M17.5 14c3 0 5 1.8 5.5 6h-5.2c-.2-2.4-1-4.3-2.6-5.4.6-.4 1.4-.6 2.3-.6z"/>';
IC.copy = '<path d="M8 3h9a2 2 0 0 1 2 2v11h-2V5H8V3zm-3 4h9a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2z"/>';
IC.t_deals = '<path d="M3 8h18v4H3zM4.5 13h6.5v8H4.5zM13 13h6.5v8H13z"/><path class="s" style="stroke-width:2" d="M12 8C9 8 7 6.8 7 5.3S9.4 3 12 8c2.600-5 5-4.200 5-2.700S15 8 12 8z"/>';
IC.tg = IC.send; IC.check = IC.tasks; IC.spark = IC.other; IC.t_feed = IC.chat; IC.t_fav = IC.star;
const ic = (n, sz = 18) => `<svg class="ic" width="${sz}" height="${sz}" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">${IC[n] || ''}</svg>`;
const catHtml = k => { const c = S.cats.find(x => x.key === k); return c ? `${ic(k, 14)}<span>${esc(c.name)}</span>` : esc(k); };
const TABS = [['catalog', 'Проекты'], ['check', 'Проверка'], ['fav', 'Избранное'], ['profile', 'Профиль']];
const vbadge = (p, sz = 15) => p.verified ? `<span class="vb" title="Проверено командой">${ic('shield', sz)}</span>` : '';
const money = n => `${ic('star', 14)} ${n}`;
const dateStr = ts => new Date(ts * 1000).toLocaleDateString('ru-RU', { day: 'numeric', month: 'long' });

/* ───────── карточки ───────── */
function dotHtml(p) { return `<i class="dot ${p.online === 1 ? 'on' : p.online === 0 ? 'off' : ''}"></i>`; }
// без единого отзыва и внешних данных число ничего не значит; фишинг и жалобы показываем всегда
function noData(p) { return !(p.up + p.down + p.paid + p.unpaid + p.scam + (p.proofs || 0)) && !p.ext && !p.flag && p.online !== 0; }
function trustRing(p, big) { return `<div class="score ${noData(p) ? 'none' : p.level} ${big ? 'big' : ''}">${noData(p) ? '?' : p.trust}</div>`; }
function paymentLabel(p) {
  if (p.proofs > 0) return `Есть принятые скрины выплат · ${p.proofs}`;
  if (p.unpaid || p.scam) return 'Есть жалобы на выплаты';
  if (p.paid > 0) return `Отзывы «платит» · ${p.paid}, без пруфов`;
  return 'Выплаты не подтверждены';
}
function investmentLabel(p) {
  const inv = p.terms && p.terms.investment;
  if (p.editor_facts?.invest) {
    const label=({none:'Без вложений',small:'Вложения возможны',required:'Нужны вложения',unknown:'Неизвестно'})[p.editor_facts.invest];
    return label+' (по данным автора)'+(p.editor_facts.invest==='none'&&['mixed','deposit','required'].includes(inv)?'; источники указывают на вложения':'');
  }
  if (inv === 'mixed' || inv === 'deposit' || inv === 'required') return p.terms.investment_label || 'Условия вложений неясны';
  return ({none:'Без вложений (заявлено)',small:'Вложения возможны',required:'Нужны вложения'})[p.invest] || 'Вложения не указаны';
}
function card(p) {
  return `<article class="pcard" data-act="open" data-id="${p.id}">
    <div class="ico" style="--c:${color(p.name)}">${esc(p.name.charAt(0).toUpperCase())}</div>
    <div class="pmain">
      <div class="ptitle"><b>${esc(p.name)}</b>${vbadge(p)}${dotHtml(p)}${p.flag ? '<span class="tag warn">скам?</span>' : p.risk && p.risk.level === 'high' ? '<span class="tag warn">риск</span>' : ''}</div>
      <div class="pdesc">${esc(p.short_desc)}</div><small class="cardproof ${p.proofs ? 'hasproof' : ''}">${esc(paymentLabel(p))}</small>
      <div class="cardfacts"><span>${esc(investmentLabel(p))}</span><span>Мин. вывод: ${esc(p.min_out || 'не указан')}</span></div>
      <div class="pmeta"><span class="mc">${catHtml(p.category)}</span><i>·</i><span class="mc">${ic('up', 13)} ${p.up}</span><i>·</i><span class="mc">${ic('chat', 13)} ${p.comments}</span></div>
    </div>
    <span class="cardarrow" aria-hidden="true">›</span>
  </article>`;
}

/* ───────── подбор по вопросам ───────── */
const QUIZ = [
  { k: 'goal', q: 'Чего хочется?', o: [['play', 'Поиграть', 'игры и Mini Apps'], ['idle', 'Ничего не делать', 'майнинг, пассивный доход'], ['tasks', 'Выполнять задания', 'опросы, действия за деньги'],
      ['crypto', 'Крипта и дропы', 'эйрдропы, токены'], ['tg', 'Боты и Mini Apps', 'всё внутри Telegram'], ['any', 'Всё равно, лишь бы платили', '']] },
  { k: 'invest', q: 'Готов вкладывать деньги?', o: [['none', 'Нет, только без вложений', ''], ['small', 'Могу вложить немного', 'покажу и такие']] },
  { k: 'time', q: 'Сколько времени в день есть?', o: [['5', 'Пара минут', ''], ['30', 'Около получаса', ''], ['60', 'Час и больше', '']] },
];
function quizView() {
  const i = S.quiz.step, d = QUIZ[i];
  return `<header class="top"><h1>Подбор заработка</h1><button class="add" data-act="qskip">Пропустить</button></header>
    <div class="qdots">${QUIZ.map((_, n) => `<i class="${n <= i ? 'on' : ''}"></i>`).join('')}</div>
    <h2 class="qq">${esc(d.q)}</h2>
    ${d.o.map(([v, n, sub]) => `<button class="qopt ${S.quiz.a[d.k] === v ? 'on' : ''}" data-act="qa" data-k="${d.k}" data-v="${v}"><b>${esc(n)}</b>${sub ? `<span>${esc(sub)}</span>` : ''}</button>`).join('')}
    ${i ? `<button class="btn block" style="margin-top:12px" data-act="qback">Назад</button>` : ''}`;
}
function matchHtml() {
  if (S.matchOn === false || !S.match || !S.match.length) return '';
  return `<div class="fhead"><b>Подобрано для тебя</b><button class="btn sm" data-act="qagain">Изменить</button></div>
    ${S.match.slice(0, 5).map(p => `<article class="pcard" data-act="open" data-id="${p.id}">
      <div class="ico" style="--c:${color(p.name)}">${esc(p.name.charAt(0).toUpperCase())}</div>
      <div class="pmain"><div class="ptitle"><b>${esc(p.name)}</b>${vbadge(p)}</div>
        <div class="pdesc">${esc(p.why && p.why.length ? p.why.join(' · ') : p.short_desc)}</div></div>
      <div class="score ${p.match >= 70 ? "good" : "mid"}">${p.match}%</div></article>`).join('')}
    <div class="hint" style="margin:6px 0 14px">Процент — насколько подходит тебе с учётом доверия к проекту. Скам и проекты с высоким риском не показываю.</div>`;
}

/* ───────── рендер вкладок ───────── */
const SORTS = [['new', 'Новые'], ['popular', 'Популярные'], ['discussed', 'Обсуждаемые']];
const sorters = {
  new: (a, b) => b.created_at - a.created_at,
  popular: (a, b) => (b.favs * 2 + b.up) - (a.favs * 2 + a.up),
  discussed: (a, b) => b.comments - a.comments,
};
const CATALOG_GROUPS = [
  ['all','Все категории',null],
  ['games','Игры и мини-аппы',['games','tgapps']],
  ['tasks','Задания и боты',['tasks','bots']],
  ['passive','Пассивный доход',['sms','traffic','mining']],
  ['airdrop','Дропы',['airdrop']],
  ['other','Другое',['other']],
];
function categoryMatch(category, group) {
  if(group==='all')return true;
  return CATALOG_GROUPS.find(([key])=>key===group)?.[2]?.includes(category) || false;
}
function catalogKinds(){
  const rows=[['projects','Проекты','t_catalog'],['crypto_cards','Криптокарты','crypto_cards']];
  if((S.items||[]).some(p=>p.category==='banks'))rows.push(['banks','Банки','banks']);
  return rows;
}
function kindMatch(category,kind=S.catalogKind){
  return kind==='projects'?!['crypto_cards','banks','author','community'].includes(category):category===kind;
}
function catalogTitle(){return catalogKinds().find(([key])=>key===S.catalogKind)?.[1]||'Проекты';}
function catalogTabs(){
  return `<div class="catalog-sections" role="group" aria-label="Раздел каталога">${catalogKinds().map(([key,label,icon])=>`<button class="catalog-section ${S.catalogKind===key?'on':''}" data-act="catalogkind" data-key="${key}" aria-pressed="${S.catalogKind===key}">${ic(icon,19)}<span>${label}</span></button>`).join('')}</div>`;
}
function filtered() {
  const q = S.q.trim().toLowerCase();
  const tile = TILES.find(t => t.key === S.section);
  return (S.items || [])
    .filter(p => kindMatch(p.category))
    .filter(p => !tile || tile.test(p))
    .filter(p => S.catalogKind!=='projects'||categoryMatch(p.category,S.cat))
    .filter(p => S.catalogKind!=='projects'||!S.flt.none || (p.invest === 'none' && !['mixed','deposit','required'].includes(p.terms && p.terms.investment)))
    .filter(p => !q || [p.name,p.short_desc,p.description,p.url].some(x => String(x || '').toLowerCase().includes(q)))
    .sort(sorters[S.sort] || sorters.new);
}
/* разделы на главном экране: c — цвет точки и цифры */
const TILES = [
  { key: 'none', name: 'Без<br>вложений', c: '#f4f1ea', test: p => p.invest === 'none' },
  { key: 'mine', name: 'Проверено<br>мной', c: '#f4f1ea', test: p => /вывел|выводил/i.test(p.checked || '') },
  { key: 'tasks', name: 'Задания<br>и видео', c: '#f4f1ea', test: p => p.category === 'tasks' },
  { key: 'passive', name: 'Пассивный<br>доход', c: '#f4f1ea', test: p => p.category === 'sms' || p.category === 'traffic' },
  { key: 'games', name: 'Игры<br>и майнинг', c: '#f4f1ea', test: p => p.category === 'games' || p.category === 'mining' },
];
const ART_SYMBOL = {sms:'📱',traffic:'⚡',mining:'⛏️',airdrop:'🪂',tgapps:'🎮',bots:'🤖',tasks:'🎯',games:'🕹️',banks:'🏦',crypto_cards:'💳',other:'✨'};
function projectArt(p, small=false) {
  const id=Number(p.id);
  const symbol=ART_SYMBOL[p.category] || ART_SYMBOL.other;
  // Image source is our read-only public-art endpoint for approved projects.
  // Failed/unavailable source leaves a clearly generic category illustration.
  return `<span class="project-art ${small?'project-art-small':''}" aria-hidden="true"><span>${symbol}</span><img class="project-art-img" src="/api/projects/${id}/art" alt="" loading="lazy" decoding="async"></span>`;
}
function mosaicCard(p, index=0) {
  const id = Number(p.id), cat = S.cats.find(c=>c.key === p.category);
  const label = cat ? cat.name : 'Проект';
  const financial=['crypto_cards','banks'].includes(p.category);
  const warning = Boolean(p.flag || p.scam || p.unpaid || (p.risk && p.risk.level === 'high'));
  return `<article class="mosaic-card" style="--tile-color:${color(p.name)};--tile-i:${Math.min(index,9)}" data-act="open" data-id="${id}">
    <div class="mosaic-top">${projectArt(p)}
      ${S.me?.is_admin?adminDots(id):''}
      <button class="mosaic-star ${p.my_fav?'on':''}" data-act="tilefav" data-id="${id}" aria-label="${p.my_fav?'Убрать из избранного':'В избранное'}" aria-pressed="${!!p.my_fav}">${ic(p.my_fav?'star':'staro',20)}</button>
    </div>
    <button class="mosaic-name" data-act="open" data-id="${id}">${esc(p.name)} ${vbadge(p,12)}</button>
    <div class="mosaic-cat">${esc(label)} ${dotHtml(p)}</div>
    <div class="mosaic-info"><div class="mosaic-pay ${warning?'warn':p.proofs?'confirmed':''}">${esc(warning?'Есть сигналы риска':financial?(p.short_desc||'Условия и отзывы'):p.proofs?'Скрины выплат · '+p.proofs:p.paid?'Отзывы о выплатах · '+p.paid:'Выплаты не подтверждены')}</div>
      ${!financial&&(p.min_out || p.invest==='none')?`<div class="mosaic-terms">${p.invest==='none'&&!['mixed','required','deposit'].includes(p.terms&&p.terms.investment)?'Без вложений · ':''}${p.min_out?'Мин. вывод: '+esc(p.min_out):'заявлено'}</div>`:''}</div>
    <div class="mosaic-actions"><button data-act="open" data-id="${id}" aria-label="Подробнее о ${esc(p.name)}">Подробнее ${ic('out',13)}</button><button data-act="tilereviews" data-id="${id}" aria-label="Обсуждение ${esc(p.name)}">${ic('chat',13)} Отзывы <small>${p.comments || 0}</small></button></div>
  </article>`;
}
function adminDots(id) {
  return `<button class="admin-dots" data-act="adminmenu" data-id="${Number(id)}" aria-label="Редактировать или скрыть проект" title="Редактировать или скрыть проект">✎</button>`;
}
function adminManagement(){
  guardAdmin();
  showSheet(`<h3>Управление каталогом</h3>
    <button class="btn block" data-act="addproject">Добавить карточку</button>
    <button class="btn block" data-act="adminarchive">Скрытые проекты</button>
    <p class="muted">Скрытые проекты не показываются пользователям. Это не отметка «скам»; отзывы и ссылки сохраняются.</p>
    <p class="muted">${S.supportReady?'Чат поддержки подключён.':'Чат поддержки не подключён: создай закрытую группу, добавь Radarapps и отправь /supportchat в группе.'}</p>`);
}
function suggestSheet(){
  showSheet(`<h3>Предложить проект</h3>
    <p class="muted">Знаешь интересный проект? Отправь его команде Radarapps. Он появится в каталоге только после решения владельца.</p>
    ${S.supportReady?`<label class="f"><span>Ссылка или @бот *</span><input id="suggest_url" inputmode="url" maxlength="300" placeholder="https://… или @бот"></label>
    <label class="f"><span>Название (необязательно)</span><input id="suggest_name" maxlength="80" placeholder="Название проекта"></label>
    <label class="f"><span>Что о нём знаешь? (необязательно)</span><textarea id="suggest_note" maxlength="500" placeholder="Условия, выплаты, личный опыт"></textarea></label>
    <p class="muted">Ссылка, текст и твой публичный @username будут отправлены в закрытый чат поддержки. Не отправляй пароли, сид-фразы, коды и данные карты.</p>
    <button class="btn main block" data-act="sendsuggestion">Отправить предложение</button>`:'<div class="hint">Чат поддержки ещё подключается. Попробуй позже.</div>'}`);
}
async function sendSuggestion(el){
  if(el.disabled)return;
  const value=id=>$(id)?.value.trim()||'';
  const url=value('#suggest_url');
  if(url.length<3)return toast('Введи ссылку или @бот');
  el.disabled=true;
  try{
    const r=await api('/suggestions',{method:'POST',body:{url,name:value('#suggest_name'),note:value('#suggest_note')}});
    if(!r.ok)throw new Error('Отправка не подтверждена');
    closeSheet();toast('Предложение отправлено в поддержку');
  }finally{el.disabled=false;}
}
function communityHtml() {
  if (S.catalogKind!=='projects'||S.cat!=='all'||S.flt.none||S.section) return '';
  const q=S.q.trim().toLowerCase(), chats=S.communityChats.filter(p=>!q||[p.name,p.short_desc,p.url].some(v=>String(v||'').toLowerCase().includes(q)));
  if (!chats.length && !S.me?.is_admin) return '';
  return `<section class="own-projects communities"><div class="section-top"><h3>Полезные чаты</h3>${S.me?.is_admin?'<button class="btn" data-act="addchat">+ Добавить чат</button>':''}</div><p class="muted">Общайся, обменивайся опытом и находи единомышленников.</p>${chats.map(p=>`<article class="author-card community-card">${projectArt(p,true)}<div><b>${esc(p.name)}</b><small>${esc(p.short_desc)}</small></div><button class="btn main" data-act="link" data-url="${esc(p.url)}">Вступить</button>${S.me?.is_admin?adminDots(p.id):''}</article>`).join('')}${!chats.length?'<p class="muted">Добавь ссылки на свои чаты, чтобы они появились у пользователей.</p>':''}</section>`;
}
function catalogData(r) {
  S.catalogError=null; S.items=r.items||[];S.featured=r.featured||[];S.authorProjects=r.author_projects||[];S.communityChats=r.community_chats||[];
  if(!catalogKinds().some(([key])=>key===S.catalogKind))S.catalogKind='projects';
}

function homeView() {
  return `
  <header class="brandbar mosaic-brand"><div><div class="brandmark">RADAR<em>APPS</em></div><div class="brandtag">Радар проектов · отзывы</div></div><div class="brand-scout" aria-hidden="true"><div class="cat-orbit"></div><div class="cat-sweep"></div><img class="brandcat" src="/rabbit-idle.webp" alt="" width="280" height="302"></div></header>

  ${catalogTabs()}
  <button class="btn catalog-propose block" data-act="suggestproject">${ic('plus',19)} Предложить проект</button>
  ${catalogFilters(false)}
  <div class="promo-shortcut"><button data-act="openpromos">Промокоды →</button></div>
  <div id="feat">${featHtml()}</div>
  <div id="list">${listHtml()}</div>
  <div id="community-chats">${communityHtml()}</div>

  <button class="liveentry" data-act="tab" data-key="live"><span class="radarmini"></span><span><b>ЖИВОЙ РАДАР</b><small>Сигналы сообщества</small></span><i>→</i></button>
  <button class="btn block sosbottom" data-act="sos">Попал на скам? Что делать →</button>`;
}
const SOS_STEPS = [
  ['Останови платежи','Не доплачивай за вывод, «налог», разблокировку или возврат. Не переходи по новым ссылкам и не подписывай транзакции.'],
  ['Деньги и банковская карта','Заморозь карту, если её данные утекли. Свяжись с банком через официальное приложение или номер на карте, сообщи о мошенничестве и попроси остановить перевод или оспорить операцию. Для криптоперевода обратись в биржу или сервис, укажи сеть, адрес и TXID. Возврат не гарантирован.'],
  ['Криптокошелёк','Отключи подозрительный сайт. Если подписывал разрешения, проверь и отзови их через официальные инструменты своей сети: просто отключить сайт недостаточно. Если раскрыл сид-фразу или ключ, создай новый независимый кошелёк на чистом устройстве и перенеси оставшиеся средства, если это безопасно. Не используй старый и не пополняй его ради комиссии при автоматическом списании.'],
  ['Telegram и пароли','С доверенного устройства зайди в Настройки → Устройства и заверши незнакомые сеансы. Включи двухэтапную проверку, защити почту восстановления, смени повторно использованные пароли. Предупреди контакты, если мошенники пишут от твоего имени.'],
  ['Доступ к устройству','Если предоставил удалённый доступ, отключи устройство от интернета, удали программу удалённого доступа и проверь устройство. Меняй пароли с другого, чистого устройства.'],
  ['Собери доказательства','Сохрани переписку, ссылки, чеки, даты, суммы, адреса и TXID. Пожалуйся на аккаунт или канал в Telegram, обратись в полицию или подразделение по киберпреступлениям своей страны. Не публикуй данные карты, пароли и сид-фразы.'],
];
function sosHtml(){
  return `<h3>Попал на скам?</h3><p class="sos-lead">Действуй по ситуации. Чем раньше остановишь ущерб, тем лучше.</p>
    <ol class="sos-steps">${SOS_STEPS.map(([title,body])=>`<li><div><b>${esc(title)}</b><p>${esc(body)}</p></div></li>`).join('')}</ol>
    <div class="sos-warning"><b>Не плати за «гарантированный возврат».</b><p>Мошенники часто связываются с пострадавшими повторно, обещая вернуть средства за комиссию.</p></div>
    <button class="btn block" data-act="closesheet">Понятно</button>`;
}
function sosSheet() { showSheet(sosHtml()); }
function catalogFilters(tile) {
  const options = (values, selected) => values.map(([key,name]) => `<option value="${esc(key)}"${key===selected?' selected':''}>${esc(name)}</option>`).join('');
  const projects=S.catalogKind==='projects', placeholder=projects?'Найти проект или бота':S.catalogKind==='crypto_cards'?'Найти криптокарту':'Найти банк';
  return `<label class="search"><svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>
    <input id="q" type="search" placeholder="${placeholder}" value="${esc(S.q)}" autocomplete="off"></label>
  <div class="catalog-controls ${!projects?'cards-controls':tile?'is-section':''}">
    ${projects&&!tile?`<label class="catalog-select"><select id="catalog-category" aria-label="Категория">${options(CATALOG_GROUPS.map(([key,name])=>[key,name]),S.cat)}</select><span aria-hidden="true">⌄</span></label>`:''}
    ${projects?`<button class="catalog-toggle ${S.flt.none?'on':''}" data-act="flt" data-key="none" aria-pressed="${!!S.flt.none}">Без вложений</button>`:''}
    <label class="catalog-select catalog-sort"><select id="catalog-sort" aria-label="Сортировать">${options(SORTS,sorters[S.sort]?S.sort:'new')}</select><span aria-hidden="true">⌄</span></label>
  </div>`;
}
function catalogView() {
  if (!S.section) return homeView();
  const tile=TILES.find(t=>t.key===S.section);
  return `<header class="top"><h1>${tile ? tile.name.replace('<br>',' ') : 'Все проекты'}</h1><button class="add" data-act="home">← Все проекты</button></header>
  ${catalogFilters(tile)}<div id="list">${listHtml()}</div>`;
}
function featHtml() {
  const featured=S.featured.filter(p=>kindMatch(p.category));
  if (!featured.length || S.cat !== 'all' || S.flt.none || S.q.trim()) return '';
  return `<div class="fhead"><b>Рекомендуем</b><span class="adtag">Реклама</span></div>
    <div class="fscroll">${featured.map(p => `<article class="fcard" data-act="open" data-id="${p.id}">
      <div class="ico" style="--c:${color(p.name)}">${esc(p.name.charAt(0).toUpperCase())}</div>
      <div class="fb"><b>${esc(p.name)}${vbadge(p, 14)}</b><span>${esc(p.short_desc)}</span></div>
      ${trustRing(p)}</article>`).join('')}</div>`;
}
function catalogLoadingHtml() {
  if(S.catalogError) return `<div class="box catalog-retry"><p>Не удалось загрузить проекты.</p><button class="btn block" data-act="reloadcatalog">Повторить</button></div>`;
  return `<div class="found"><span>${catalogTitle()}</span></div><div class="mosaic-grid catalog-skeleton" role="status" aria-label="Загрузка проектов" aria-busy="true">${Array.from({length:6},()=>'<div class="mosaic-card skeleton-card" aria-hidden="true"><i class="skeleton-icon"></i><i class="skeleton-line"></i><i class="skeleton-line short"></i><i class="skeleton-footer"></i></div>').join('')}</div>`;
}
function listHtml() {
  if (!S.items) return catalogLoadingHtml();
  const list = filtered();
  if (!list.length) return (S.q.trim() && communityHtml()) ? '<div class="found">В каталоге заработка нет результатов</div>' : '<div class="empty rabbit-empty-box">'+radarRabbit('empty')+'<span>'+(S.q.trim()?'Ничего не найдено.<br>Попробуй другой запрос.':S.catalogKind==='crypto_cards'?'Криптокарт пока нет.':S.catalogKind==='banks'?'Банков пока нет.':'В этом разделе пока нет проектов.')+'</span></div>';
  const arrival = S.revealMosaic;
  if (arrival) S.revealMosaic = false;
  return `<div class="found"><span>${catalogTitle()}</span>${S.catalogKind==='projects'&&!S.q&&!S.section&&S.cat==='all'&&!S.flt.none&&(S.communityChats.length||S.me?.is_admin)?'<button class="own-jump" data-act="chatjump">Чаты ↓</button>':''}<small>${list.length}</small></div><div class="mosaic-grid ${arrival?'mosaic-arrival':''}">${list.map(mosaicCard).join('')}</div>`;
}
const DEAL_SECTIONS = [['vibe', '🤖 Вайбкодерам'], ['ua', '🇺🇦 Акции Украины']];
function dealCard(d) {
  return `<section class="box deal">
    ${d.brand ? `<small class="muted">${esc(d.brand)}</small>` : ''}
    <b class="dtitle">${esc(d.title)}</b>
    ${d.how ? `<div class="muted">${esc(d.how)}</div>` : ''}
    <div class="hint">${d.until_ts ? `До ${dateStr(d.until_ts)}` : `Добавлено ${ago(d.ts)}`}</div>
    ${d.code ? `<button class="btn block" data-act="copycode" data-code="${esc(d.code)}">${ic('copy', 16)} ${esc(d.code)}</button>` : ''}
    ${d.url ? `<button class="btn main block" data-act="link" data-url="${esc(d.url)}">Забрать ${ic('out', 14)}</button>` : ''}</section>`;
}
function dealsView() {
  const list = S.deals[S.dealSection];
  return `<div class="title">Халява</div>
    <div class="chips">${DEAL_SECTIONS.map(([k, n]) => `<button class="chip ${S.dealSection === k ? 'on' : ''}" data-act="dealsec" data-key="${k}">${n}</button>`).join('')}</div>
    ${S.me && S.me.is_admin ? '<button class="btn block" style="margin-bottom:10px" data-act="dealrefresh">🔄 Обновить</button>' : ''}
    ${!list ? '<div class="empty">Загрузка…</div>' : list.length ? list.map(dealCard).join('') : '<div class="empty">Пока пусто.<br>Скоро здесь появятся бонусы и акции.</div>'}
    <div class="hint">Условия проверяй на сайте того, кто даёт бонус. Не вводи пароли и сид-фразы ради «подарков».</div>`;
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
const LIVE_NAMES = {withdrawal:'Проблема с выводом',terms:'Изменились условия'};
// Для пруфа это дата получения скриншота, не самой выплаты или решения модератора.
function liveDateSuffix(p, relative=false) {
  if (!p.signal_ts) return '';
  return ' · '+(p.state==='proof'?'скрин получен ':'сигнал получен ')+(relative?ago(p.signal_ts):dateStr(p.signal_ts));
}
function liveView() {
  const R = S.live;
  if (!R) return '<div class="title">Живой радар</div><div class="empty">Загрузка…</div>';
  const all = R.items || [];
  const filter = S.liveFilter || 'all';
  const items = all.filter(p => filter === 'all' || (filter === 'watch' ? p.watching : p.state === filter));
  const points = items.slice(0, 36).map((p, i) => {
    const age = p.signal_ts ? Math.max(0,(R.ts-p.signal_ts)/86400) : 30;
    const rad = 12 + 32 * Math.min(age/30,1), angle = i * 2.39996323;
    const x = 50 + rad*Math.cos(angle), y = 50 + rad*Math.sin(angle);
    return `<button class="signalpoint ${p.state}" style="left:${x.toFixed(2)}%;top:${y.toFixed(2)}%" data-act="open" data-id="${p.id}" aria-label="${esc(p.name)}: ${esc(p.label)}"></button>`;
  }).join('');
  const options = [['all','Все'],['proof','Пруфы'],['alert','Тревожные'],['stale','Мало данных'],['watch','Слежу']];
  const rows = items.map(p => `<article class="signalcard">
      <button class="signalopen" data-act="open" data-id="${p.id}"><i class="signalbadge ${p.state}"></i><div><b>${esc(p.name)}</b><small>${esc(p.label)}${liveDateSuffix(p,true)}</small>
      ${p.proof_ts ? `<small>Последний принятый скрин получен: ${dateStr(p.proof_ts)}</small>` : ''}
      ${p.complaints ? `<small>Жалоб за 30 дней: ${p.complaints} (от пользователей)</small>`:''}
      </div><span>→</span></button>
      ${p.signals.map(s => `<div class="signalnote"><b>${esc(s.label)} · ${dateStr(s.ts)}</b><div>${esc(s.note)}</div><small>Сообщение принято модератором</small></div>`).join('')}
      <div class="signalactions"><button class="btn sm" data-act="watchlive" data-id="${p.id}">${p.watching ? '✓ Слежу' : '+ Следить'}</button><button class="btn sm" data-act="sharesignal" data-id="${p.id}">${ic('send',14)} Поделиться</button></div>
    </article>`).join('');
  const queue = (R.pending || []).map(s => `<section class="box"><b>${esc(s.name)} · ${esc(LIVE_NAMES[s.kind] || s.kind)}</b><p>${esc(s.note)}</p><div class="two"><button class="btn main" data-act="reviewsignal" data-kind="approve" data-id="${s.id}">Принять</button><button class="btn" data-act="reviewsignal" data-kind="reject" data-id="${s.id}">Отклонить</button></div></section>`).join('');
  return `<header class="top"><h1>ЖИВОЙ<br>РАДАР</h1><button class="add" data-act="tab" data-key="catalog">← Каталог</button></header>
    <p class="muted">Чем ближе точка к центру, тем свежее событие. Если даты нет, точка у края. Цвет — не гарантия безопасности.</p>
    <div class="livemap">${points}<div class="mapcenter"></div></div>
    <div class="radarlegend"><span><i class="signalbadge proof"></i> Свежий пруф</span><span><i class="signalbadge stale"></i> Мало данных</span><span><i class="signalbadge alert"></i> Сигнал риска</span></div>
    <div class="chips">${options.map(([k,n])=>`<button class="chip ${filter===k?'on':''}" data-act="livefilter" data-key="${k}">${n}</button>`).join('')}</div>
    <div class="homeheading"><h2>Сигналы</h2><small>${items.length} проектов</small></div>
    ${queue ? '<h3>На модерации</h3>'+queue : ''}
    ${rows || '<div class="empty">Здесь пока нет сигналов.</div>'}
    <div class="hint">Пруф принят модератором, но может относиться к прошлой выплате. Жалоба ещё не доказывает скам. Не отправляй деньги ради теста.</div>`;
}
function signalSheet() {
  showSheet(`<h3>Отправить сигнал</h3><p class="muted">Сообщи о своём опыте. Не выкладывай номера карт, кошельков, телефоны, пароли, сид-фразы или коды.</p>
    <button class="btn main block" data-act="proofsheet">Получил выплату · приложить пруф</button>
    <label class="f"><span>Тип события</span><select id="live_kind"><option value="withdrawal">Проблема с выводом</option><option value="terms">Изменились условия</option></select></label>
    <label class="f"><span>Что именно произошло? Когда? (10–300 символов)</span><textarea id="live_note" maxlength="300"></textarea></label>
    <button class="btn block" data-act="sendsignal">На модерацию</button><div class="hint">Сигнал публикуется только после решения модератора.</div>`);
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
          <div><b>${esc(nameOf(u))}${u.is_me ? ' (ты)' : ''}</b>${u.pro ? '<i class="adm">PRO</i>' : ''}<div class="muted" style="font-size:12.5px">${esc(u.title)} · ${ic('chat', 12)} ${u.comments} · ${ic('heart', 12)} ${u.likes}</div></div>
          <b style="color:var(--accent)">${u.karma}<small class="xpu">XP</small></b></div>`).join('')
      : '<div class="empty">Пиши комментарии и получай лайки — попадёшь в топ.</div>';
  }
  return `<div class="title">Рейтинг</div>${seg}${body}`;
}

/* ───────── страница проекта ───────── */
function projectShell() {
  return `${IN_TG ? '' : '<div class="backrow"><button class="btn" data-act="back">← Назад</button></div>'}
    <div id="pp"></div><div id="cm"></div>`;
}
function safetyTips(p) {
  const t = ['Не вводи пароли, сид-фразу и коды из SMS или Telegram.'];
  if (p.category === 'airdrop') t.push('Не подключай основной кошелёк: заведи отдельный, пустой.');
  if (p.category === 'bots' || p.category === 'tgapps') t.push('Не привязывай к боту основную карту и кошелёк.');
  if (p.category === 'sms') t.push('Узнай у оператора, сколько стоят SMS и звонки по твоему тарифу.');
  if (p.category === 'traffic' || p.category === 'mining') t.push('Ставь программы только с официального сайта и помни: они используют твоё устройство и интернет.');
  if (p.invest === 'small' || p.invest === 'required') t.push('Вкладывай только то, что не жалко потерять, и проверь вывод на малой сумме.');
  t.push('Просят заплатить, чтобы вывести деньги? Не плати.');
  return t;
}
function paintProject() {
  const p = S.project, el = $('#pp');
  if (!el) return;
  if (!p) { el.innerHTML = '<div class="empty">Загрузка…</div>'; return; }
  if (['author','community'].includes(p.category)) {
    el.innerHTML=`<section class="pf"><div class="pf-top"><span>От автора Radarapps</span></div><h2>${esc(p.name)}</h2><p>${esc(p.short_desc)}</p><p class="muted">Не относится к каталогу заработка.</p><button class="pill" data-act="link" data-url="${esc(p.url)}">Открыть ${ic('out',18)}</button></section>`;
    return;
  }
  const financial=['crypto_cards','banks'].includes(p.category);
  const status = p.online === 1 ? '<i class="dot on"></i>Онлайн' : p.online === 0 ? '<i class="dot off"></i>Не отвечает' : '<i class="dot"></i>Ещё не проверялся';
  const lvl = { good: 'надёжный', mid: 'осторожно', bad: 'риск' }[p.level];
  const total = p.paid + p.unpaid + p.scam;
  const seg = (n, c) => total ? `<i style="width:${n / total * 100}%;background:${c}"></i>` : '';
  const v = (k, emoji, label, n) => `<button class="${p.my_verdict === k ? 'on' : ''}" data-act="verdict" data-v="${k}">${emoji}<span>${label}</span><b>${n}</b></button>`;
  el.innerHTML = `
    <section class="pf">
      <div class="pf-top"><span>${catHtml(p.category)}</span><span>${status}</span></div>
      <h2>${esc(p.name)}${vbadge(p, 26)}</h2>${p.featured ? '<span class="adtag dark">Реклама</span>' : ''}
      <p>${esc(p.short_desc)}</p>
      <div class="pf-act">
        <button class="pill" data-act="link" data-hit="1" data-url="${esc(p.url)}">Открыть ${ic('out', 18)}</button>
        ${p.tg_url ? `<button class="pill sq" data-act="link" data-url="${esc(p.tg_url)}" aria-label="Telegram">${ic('tg', 20)}</button>` : ''}
        <button class="pill sq ${p.my_fav ? 'on' : ''}" data-act="fav" aria-label="Избранное">${ic(p.my_fav ? 'star' : 'staro', 20)}</button>
      </div>
    </section>
    ${S.me?.is_admin?'<button class="btn main block edit-info" data-act="adminedit" data-id="'+Number(p.id)+'">Обновить информацию</button>':''}
    ${financial?'':passportHtml(p)}
    ${financial&&!p.proofs?'':proofsHtml(p)}
    ${shotsHtml(p)}
    ${p.description ? `<details class="box"><summary>Подробное описание</summary><p class="desc">${esc(p.description)}</p></details>` : ''}
    <button class="btn block" data-act="scan">${ic('shield',18)} Проверить проект</button>
    ${SIMPLE ? '' : riskHtml(p)}
    ${p.flag ? `<div class="alert">${ic('alert', 16)} Много жалоб на скам. Будь осторожен с вводом средств.</div>` : ''}
    <div class="box">
      <div class="rrow"><span>${financial?'Нравится сервис?':'Нравится проект?'}</span><div class="votes">
        <button class="${p.my_vote === 1 ? 'on up' : ''}" data-act="vote" data-v="1">${ic('up', 18)} ${p.up}</button>
        <button class="${p.my_vote === -1 ? 'on dn' : ''}" data-act="vote" data-v="-1">${ic('down', 18)} ${p.down}</button></div></div>
      ${financial?'':`<div class="rrow col"><span>Платит ли проект?</span>
        <div class="verd">${v('paid', ic('paid', 24), 'Платит', p.paid)}${v('unpaid', ic('wait', 24), 'Не платит', p.unpaid)}${v('scam', ic('flag', 24), 'Скам', p.scam)}</div>
        <div class="bar">${seg(p.paid, 'var(--good)')}${seg(p.unpaid, 'var(--mid)')}${seg(p.scam, 'var(--bad)')}</div></div>`}
      <div class="hint">Голосуй, только если пробовал сам. Повторное нажатие снимает голос.</div>
    </div>
    ${SIMPLE ? '' : extHtml(p)}
    ${SIMPLE ? '' : siteHtml(p)}
    ${SIMPLE || financial ? '' : earnHtml(p)}
    ${ownerHtml(p)}
    <button class="ownlink" data-act="watchproject">${S.watch[p.id] ? '✓ Слежу за изменениями' : '+ Следить за изменениями'}</button>
    <button class="ownlink" data-act="signalsheet">Сообщить об изменениях условий</button>`;
}
let SIMPLE = true;
const INV = { none: 'Не требуются', small: 'Небольшие', required: 'Нужны' };
const GEO = { ua: '🇺🇦 Только Украина', world: '🌍 Украина и другие' };
const DIFF = { low: 'Низкая', mid: 'Средняя', high: 'Высокая' };
function passportHtml(p) {
  const manual=p.editor_facts||{};
  const known = manual.history || (p.known_since ? 'Упоминался с ' + p.known_since : 'История неизвестна');
  const t = [['Выплаты', paymentLabel(p)], ['Минимальный вывод', p.min_out || 'Не указано'],
    ['Вложения', investmentLabel(p)], ['История проекта', known]];
  if (p.pay_speed) t.push(['Скорость вывода', p.pay_speed]);
  if (manual.countries || p.geo) t.push(['Страны', manual.countries || GEO[p.geo] || 'Не проверено']);
  const how = manual.how || (p.site && p.site.how) || p.short_desc || 'Не описано';
  return `<section class="box pass"><h3 class="ctitle">Условия проекта</h3>
    <div class="ptiles">${t.map(([k,v])=>`<div><small>${esc(k)}</small><b>${esc(v)}</b></div>`).join('')}</div>
    ${manual.payouts?'<div class="hint editor-note">О выплатах от автора: '+esc(manual.payouts)+'</div>':''}
    <h3 class="ctitle" style="margin:16px 0 6px">Что надо делать</h3><p class="desc">${esc(how)}</p>
    ${p.checked ? `<details><summary>Что проверено</summary><p class="desc">${esc(p.checked)}</p></details>` : ''}
    <div class="hint">${Object.keys(manual).length?"Часть условий указана автором каталога. ":""}Условия могут быть заявлениями проекта. Дата упоминания не доказывает непрерывную работу; выплаты не гарантированы.</div></section>`;
}
function shotsHtml(p) {
  const sh = p.shots || [];
  if (!sh.length) return S.me && S.me.is_admin ? `<div class="hint" style="margin:0 2px 12px">Скринов пока нет. Добавь: /shots ${p.id} и пришли фото боту.</div>` : '';
  return `<h3 class="ctitle" style="margin:4px 2px 8px">Скриншоты</h3><div class="shots">${sh.map((id, i) => `<img src="/api/shots/${id}/img" loading="lazy" alt="Скриншот ${i + 1}" data-act="shot" data-i="${i}">`).join('')}</div>`;
}
const RISK_LBL = { low: 'низкий', mid: 'средний', high: 'высокий', unknown: 'мало данных' };
function riskHtml(p) {
  const r = p.risk; if (!r) return '';
  const cls = { low: 'good', mid: 'mid', high: 'bad', unknown: '' }[r.level];
  const rows = r.reasons.map(x => `<li class="${x.bad ? 'bad' : x.info ? 'info' : 'ok'}">${x.bad ? '!' : x.info ? 'i' : '✓'} ${esc(x.t)}</li>`).join('');
  return `<div class="box risk">
    <div class="rrow"><span><b>Индекс риска скама</b></span><span class="rsc ${cls}">${r.level === 'unknown' ? '—' : r.score}<small>/100 · ${RISK_LBL[r.level]}</small></span></div>
    <div class="rbar"><i class="${cls}" style="width:${r.level === 'unknown' ? 0 : Math.max(r.score, 3)}%"></i></div>
    <div style="margin-top:8px">${domainHtml(p)}</div>${rows ? `<ul class="rlist">${rows}</ul>` : ''}
    <div class="hint">Считается по отзывам, пруфам, возрасту сайта и доступности. Это подсказка, а не гарантия: вкладывай только то, что не жалко потерять.</div>
    <button class="btn main block" style="margin-top:12px" data-act="scan">${ic('shield', 18)} Анализ проекта</button>
    <button class="btn block" style="margin-top:8px" data-act="calc">${ic('calc', 18)} Калькулятор заработка</button></div>`;
}
const TONE = { neg: ['bad', 'жалобы'], pos: ['good', 'платит'], mixed: ['mid', 'спорно'], neu: ['', 'упоминание'], promo: ['', 'реклама?'] };
function domainHtml(p) {
  const d = p.domain;
  if (!d) return `<div class="crow2"><span>Сайт</span><b class="sm">Telegram, домена нет</b></div>`;
  const ageCls = d.age_days == null ? 'bad' : d.age_days < 90 ? 'bad' : d.age_days < 365 ? 'mid' : 'good';
  const reg = d.created ? ` (с ${new Date(d.created * 1000).toLocaleDateString('ru-RU', { month: '2-digit', year: 'numeric' })})` : '';
  const ssl = p.ssl_state === 1 ? 'есть' : p.ssl_state === -1 ? 'с ошибкой' : 'не проверен';
  return `<div class="crow2"><span>Домен</span><b class="sm">${esc(d.host)}</b></div>
    <div class="crow2"><span>Возраст домена</span><b class="sm extv ${ageCls}" style="padding:0;background:none">${d.age ? esc(d.age) + reg : 'не удалось определить'}</b></div>
    <div class="crow2"><span>HTTPS</span><b class="sm">${ssl}</b></div>`;
}
function tgBlock(p) {
  const t = p.ext && p.ext.tg; if (!t || !t.kind) return '';
  const K = { bot: 'бот', channel: 'канал', group: 'чат', user: 'аккаунт' };
  const flag = t.scam ? '<span style="color:var(--bad)">SCAM</span>' : t.fake ? '<span style="color:var(--bad)">FAKE</span>' : t.verified ? 'подтверждён' : 'нет';
  const rows = [['Тип', K[t.kind] || t.kind], t.title ? ['Название', esc(t.title)] : null,
    t.subs ? ['Подписчики', t.subs.toLocaleString('ru-RU')] : null,
    t.age_days != null ? ['Возраст канала', t.age_days >= 365 ? Math.floor(t.age_days / 365) + ' г.' : t.age_days + ' дн.'] : null,
    ['Метка Telegram', flag]].filter(Boolean);
  return `<div class="box" style="margin:0 0 10px">${rows.map(([a, b]) => `<div class="crow2"><span>${a}</span><b class="sm">${b}</b></div>`).join('')}
    ${t.about ? `<div class="hint" style="margin:6px 0 0">Описание: ${esc(t.about.slice(0, 200))}${t.about.length > 200 ? '…' : ''}</div>` : ''}</div>`;
}
function tgList(w) {
  const l = w.tg_posts && w.tg_posts.list; if (!l || !l.length) return '';
  const extra = w.tg_posts.found - l.length;
  return `<details style="margin-top:8px"><summary class="hint" style="cursor:pointer">Все посты из Telegram: ${w.tg_posts.found}</summary>
    ${l.map(x => `<button class="ownlink" data-act="link" data-url="${esc(x.url)}" style="display:block;text-align:left"><span class="extv ${TONE[x.tone][0]}" style="font-size:10px;padding:1px 6px;margin-right:6px">${TONE[x.tone][1]}</span>${esc(x.title)} ${ic('out', 12)}</button>`).join('')}
    ${extra > 0 ? `<div class="hint">Ещё ${extra} постов не показаны.</div>` : ''}</details>`;
}
function termsWarningHtml(p) {
  const t = p.terms || {}, rate = t.high_return;
  if (!rate || !Number.isFinite(rate.daily_percent) || !Number.isFinite(rate.percent) || !Number.isFinite(rate.hours)) return '';
  const f = x => x.toLocaleString('ru-RU', { maximumFractionDigits: 4 });
  return `<div class="box" style="margin:10px 0;border:1px solid var(--mid)"><b style="color:var(--mid)">⚠ Обещание высокой доходности</b>
    <p class="desc" style="margin:6px 0">${f(rate.percent)}% за ${f(rate.hours)} ч. ≈ <b>${f(rate.daily_percent)}% в сутки</b> без капитализации, если ставка повторяется.</p>
    ${rate.evidence ? `<p class="hint" style="margin:6px 0">${esc(rate.evidence)}</p>` : ''}
    <div class="hint">Это заявленный доход, не подтверждение выплаты и не доказательство скама.</div></div>`;
}
function scanResultHtml(p, meta) {
  const r = p.risk, cls = { low: 'good', mid: 'mid', high: 'bad', unknown: '' }[r.level];
  const verdict = p.status_text || { low: 'Явных признаков скама не найдено', mid: 'Есть тревожные признаки, будь осторожен', high: 'Высокий риск скама, лучше не вкладывать', unknown: 'Данных пока мало для уверенной оценки' }[r.level];
  const rows = r.reasons.map(x => `<li class="${x.bad ? 'bad' : x.info ? 'info' : 'ok'}">${x.bad ? '!' : x.info ? 'i' : '✓'} ${esc(x.t)}</li>`).join('');
  const w = p.ext && p.ext.web;
  const web = w ? `<div class="crow2" style="display:block"><b class="sm" style="max-width:none;text-align:left">В сети: ${esc(({ positive: 'в основном положительно', mixed: 'мнения разные', negative: 'пишут о проблемах', no_data: 'независимых данных не нашли' })[w.verdict])}</b>
      ${w.summary ? `<div class="muted" style="margin-top:4px">${esc(w.summary)}</div>` : ''}
      ${w.payout_status ? `<div class="hint" style="margin:6px 0"><b>Выплаты:</b> ${({ confirmed: 'люди подтверждают, что деньги выводят', complaints: 'жалуются, что не выводят', disputed: 'мнения разные', unknown: 'независимых данных о выводе нет' })[w.payout_status]}</div>` : ''}
      ${w.withdrawals && w.withdrawals.length ? `<div class="hint" style="margin:6px 0"><b>Что известно о выводе:</b><br>${w.withdrawals.map(x => '• ' + esc(x)).join('<br>')}</div>` : ''}
      ${w.search_failed ? `<div class="hint" style="margin:4px 0;color:var(--mid)">Поисковик с сервера не ответил, отзывы проверить не удалось. Попробуй позже.</div>` : w.found != null ? `<div class="hint" style="margin:4px 0">Найдено страниц: ${w.found}, с упоминанием сайта: ${w.checked || 0}${w.tg_posts ? `. Постов в Telegram: ${w.tg_posts.found}${w.tg_posts.wd ? `, про выводы: ${w.tg_posts.wd}` : ''}${w.tg_posts.promo ? ` (реклама: ${w.tg_posts.promo})` : ''}` : ''}</div>` : w.checked != null ? `<div class="hint" style="margin:4px 0">Проверено страниц в сети: ${w.checked}</div>` : ''}
      ${(w.sources || []).map(x => `<button class="ownlink" data-act="link" data-url="${esc(x.url)}" style="display:block;text-align:left">${x.tone ? `<span class="extv ${TONE[x.tone][0]}" style="font-size:10px;padding:1px 6px;margin-right:6px">${TONE[x.tone][1]}</span>` : ''}${esc(x.title)} ${ic('out', 12)}</button>`).join('')}${tgList(w)}</div>` : `<div class="hint">Отзывы в сети найти не удалось: поисковик не ответил. Попробуй позже.</div>`;
  const when = meta && meta.cached ? 'Проверка свежая, показан недавний результат.' : 'Данные только что обновлены.';
  const state=r.level==='high'||r.level==='mid'?'risk':(r.level==='low' && ((p.proofs||0)>0 || w?.payout_status==='confirmed'))?'done':'unknown';
  return `<div class="scanres"><div class="result-mascot">${radarRabbit(state)}</div><div class="rsc ${cls}"><span class="big">${r.level === 'unknown' ? '?' : r.score}</span><small>${r.level === 'unknown' ? '' : '/100 '}· риск ${RISK_LBL[r.level]}</small></div>
    <p><b>${esc(verdict)}</b></p><div class="box" style="margin:0 0 10px">${domainHtml(p)}</div>${tgBlock(p)}${rows ? `<ul class="rlist">${rows}</ul>` : ''}${termsWarningHtml(p)}${web}
    ${p.status_text && (p.site || (p.terms && p.terms.investment !== 'unknown')) ? siteHtml(p) : ''}${p.catalog_id ? `<button class="btn block" style="margin-top:10px" data-act="open" data-id="${p.catalog_id}">Открыть в каталоге: голоса и отзывы людей</button>` : ''}
    ${extChecks(p)}
    <div class="hint">${when} Это автоматическая оценка по открытым данным, а не гарантия. Вкладывай только то, что не жалко потерять.</div>
    <button class="btn block" style="margin-top:10px" data-act="closesheet">Понятно</button></div>`;
}
// State artwork from the approved brandbook/expression sheet. No network model calls.
const RABBIT_STATES = new Set(['idle','scan','done','unknown','risk','loading','empty']);
function radarRabbit(state='idle') {
  if (!RABBIT_STATES.has(state)) state='idle';
  return `<div class="cat-radar rabbit-${state} ${state==='scan'?'cat-scan':''}" aria-hidden="true"><span class="cat-orbit"></span><span class="cat-sweep"></span><img src="/rabbit-${state}.webp" alt="" width="252" height="340"></div>`;
}
function checkSheet(prefill) {
  showSheet(`<div class="cat-intro"><div><h3>Проверка на скам</h3><p class="muted">На слуху. Не на веру.</p></div>${radarRabbit()}</div><p class="muted">Вставь ссылку на сайт или Telegram-бота. Радар проверит доступность, открытые источники, отзывы и признаки риска.</p>
    <label class="f"><span>Ссылка</span><input id="chk_url" type="url" inputmode="url" autocapitalize="off" autocomplete="off" placeholder="example.com или t.me/name_bot" value="${esc(prefill || '')}"></label>
    <button class="btn main block" data-act="runcheck">${ic('shield',18)} Проверить проект</button>
    <div class="hint">Проверка может занять до двух минут. Отсутствие жалоб не означает, что проект безопасен.</div>
    <button class="btn block sosbottom" data-act="sos">Попал на скам? Что делать →</button>`);
  setTimeout(()=>{const i=$('#chk_url');if(i&&!prefill)i.focus();},150);
}
/* ожидание: радар и подсказки, что обычно проверяется (это не настоящий ход проверки) */
const SCAN_STEPS = ['Смотрю домен', 'Читаю сайт', 'Сверяю с базами фишинга', 'Ищу отзывы', 'Почти готово, ещё немного'];
function scanWait(title) {
  showSheet(`<h3>${title}</h3><div class="scanwait">${radarRabbit("scan")}<p class="muted" id="scanstep">${SCAN_STEPS[0]}…</p><div class="hint">Это может занять до двух минут, не закрывай окно.</div></div>`);
  let n = 0;
  const el = $('#scanstep'), t = setInterval(() => {
    if (!el.isConnected) return clearInterval(t);
    n = Math.min(n + 1, SCAN_STEPS.length - 1); el.textContent = SCAN_STEPS[n] + '…';
  }, 7000);
}
/* открытые сервисы проверки: ведём на страницу именно этого сайта */
function extChecks(p) {
  let host = '';
  try { host = new URL(p.url).hostname.replace(/^www\./, ''); } catch (e) { return ''; }
  if (!host || host === 't.me' || host === 'telegram.me') return '';
  const h = encodeURIComponent(host);
  const links = [['ScamAdviser', `https://www.scamadviser.com/check-website/${h}`], ['Trustpilot: отзывы', `https://www.trustpilot.com/review/${h}`], ['VirusTotal', `https://www.virustotal.com/gui/domain/${h}`]];
  return `<div class="box extchecks"><b>Проверить ещё на других сайтах</b>${links.map(([n, u]) => `<button class="btn block" data-act="link" data-url="${u}">${n} ${ic('out', 13)}</button>`).join('')}
    <div class="hint">Это чужие сервисы, их оценки мы не контролируем. Если сайта нет в базах, это ещё не значит, что он честный.</div></div>`;
}
async function runCheck() {
  const url = ($('#chk_url')||{}).value?.trim();
  if (!url || url.length<3) throw new Error('Вставь ссылку');
  await deepCheck(url);
}
async function deepCheck(url) {
  scanWait('Проверка проекта');
  const waitBox=$('.sheet-box');
  try {const r=await api('/check',{method:'POST',body:{url}});if(waitBox?.isConnected)waitBox.innerHTML=`<h3>${esc(r.key)}</h3>${scanResultHtml(r,{cached:r.cached})}`;}
  catch(e){if(!waitBox?.isConnected)return;checkSheet(url);const box=$('.sheet-box');if(box)box.insertAdjacentHTML('beforeend',`<div class="alert">${esc(e.message)}</div>`);}
}
async function runScan() {
  scanWait('Проверка на скам');
  try {
    const p = await api(`/projects/${S.pid}/scan`, { method: 'POST' });
    const meta = p.scan; delete p.scan;
    S.project = p; syncItem(p);
    const box = $('.sheet-box'); if (!box) return;
    box.innerHTML = `<h3>Проверка на скам</h3>${scanResultHtml(p, meta)}`;
    paintProject();
  } catch (e) { closeSheet(); toast(e.message); }
}
function calcSheet() {
  showSheet(`<h3>Калькулятор заработка</h3>
    <p class="muted">Считает по твоим цифрам, не обещание дохода. Валюта любая, одна и та же во всех полях.</p>
    <label class="f"><span>Сколько зарабатываешь в день</span><input id="c_day" type="number" inputmode="decimal" min="0" placeholder="Например, 0.5"></label>
    <label class="f"><span>Минимум для вывода</span><input id="c_min" type="number" inputmode="decimal" min="0" placeholder="Например, 5"></label>
    <label class="f"><span>Комиссия вывода, %</span><input id="c_fee" type="number" inputmode="decimal" min="0" max="99" value="0"></label>
    <label class="f"><span>Вложение (если есть)</span><input id="c_inv" type="number" inputmode="decimal" min="0" value="0"></label>
    <label class="f"><span>Активных дней в месяц</span><input id="c_days" type="number" inputmode="numeric" min="1" max="31" value="30"></label>
    <div id="c_out" class="calcout"></div>`);
  const p = S.project || {}, e = p.earn || {}, w = p.site || {};
  const set = (id, v) => { const el = $('#' + id); if (el && v != null) el.value = v; };
  const notes = [];
  if (e.median != null) { set('c_day', e.median); notes.push(`заработок в день: средний по отчётам людей (${e.n})`); }
  const mw = w.min_withdrawal;
  if (mw && /^(USD|USDT|\$)$/.test(mw.currency)) { set('c_min', mw.amount); notes.push('минимум вывода: по данным сайта'); }
  else if (mw) notes.push(`минимум вывода на сайте: ${usd(mw.amount)} ${mw.currency}, пересчитай в свою валюту`);
  if (w.fee_percent != null) { set('c_fee', w.fee_percent); notes.push('комиссия: по данным сайта'); }
  if (notes.length) $('#c_out').insertAdjacentHTML('beforebegin', `<div class="hint" style="margin:0 0 10px">Подставлено: ${notes.join('; ')}.</div>`);
  calcPaint();
}
function calcPaint() {
  const out = $('#c_out'); if (!out) return;
  const n = id => Math.max(0, parseFloat(($('#' + id) || {}).value) || 0);
  const day = n('c_day'), min = n('c_min'), fee = Math.min(n('c_fee'), 99) / 100, inv = n('c_inv');
  const days = Math.min(Math.max(n('c_days'), 1), 31);
  if (!day) { out.innerHTML = '<div class="hint">Введи, сколько зарабатываешь в день.</div>'; return; }
  const f = x => (Math.round(x * 100) / 100).toLocaleString('ru-RU');
  const rows = [];
  const d2w = min ? Math.ceil(min / (day * (days / 30))) : 0;
  if (min) rows.push(['До первого вывода', d2w + ' дн.']);
  const month = day * days * (1 - fee);
  rows.push(['В месяц (после комиссии)', f(month)], ['За год', f(month * 12)]);
  if (inv > 0) {
    rows.push(['Окупаемость вложения', month > 0 ? Math.ceil(inv / (month / 30)) + ' дн.' : '—']);
    rows.push(['Прибыль за год', f(month * 12 - inv)]);
  }
  out.innerHTML = rows.map(([a, b]) => `<div class="crow2"><span>${a}</span><b>${b}</b></div>`).join('') +
    '<div class="hint">Реальный доход часто меняется: проверь отзывы и пруфы выплат на странице проекта.</div>';
}
const usd = x => (Math.round(x * 100) / 100).toLocaleString('ru-RU');
function siteHtml(p) {
  const s = p.site || {}; const t = p.terms || {};
  if (!p.site && (!t.investment || t.investment === 'unknown')) return '';
  const rows = [];
  if (s.min_withdrawal) rows.push(['Минимум вывода', `${usd(s.min_withdrawal.amount)} ${esc(s.min_withdrawal.currency)}`]);
  if (s.withdraw_methods && s.withdraw_methods.length) rows.push(['Способы вывода', s.withdraw_methods.map(esc).join(', ')]);
  if (s.fee_percent != null) rows.push(['Комиссия вывода', s.fee_percent + '%']);
  if (t.investment && t.investment !== 'unknown') {
    rows.push(['Условия входа', esc(t.investment_label)]);
    if (t.deposit_evidence) rows.push(['Депозит упоминается', esc(t.deposit_evidence)]);
  } else if (s.needs_investment != null) rows.push(['Условия входа', s.needs_investment ? 'Вложения заявлены' : 'Бесплатный старт заявлен; платные условия неясны']);
  if (s.investment_details) rows.push(['Условия по словам проекта', esc(s.investment_details)]);
  if (s.claimed_income) rows.push(['Обещает по доходу', esc(s.claimed_income)]);
  const pg = s.page;
  if (pg && !pg.js_empty) {
    const c = pg.contacts, l = pg.legal;
    const cs = [c.email && 'почта', c.telegram && 'Telegram', c.phone && 'телефон', c.company && 'реквизиты'].filter(Boolean);
    rows.push(['Контакты на сайте', cs.length ? cs.join(', ') : '<span style="color:var(--bad)">не найдены</span>']);
    const ls = [l.terms && 'правила', l.privacy && 'политика'].filter(Boolean);
    rows.push(['Правила и политика', ls.length ? ls.join(', ') : '<span style="color:var(--bad)">не найдены</span>']);
    if (pg.claims && pg.claims.length) rows.push(['Громкие обещания', `<span style="color:var(--bad)">${pg.claims.map(esc).join(', ')}</span>`]);
  } else if (pg && pg.js_empty) rows.push(['Страница', 'без скриптов пустая, разобрать не вышло']);
  const how = s.how ? `<p class="desc" style="margin:8px 0 0">${esc(s.how)}</p>` : '';
  return `<div class="box"><div class="rrow"><span><b>Что заявляет проект</b></span></div>
    ${rows.map(([a, b]) => `<div class="crow2"><span>${a}</span><b class="sm">${b}</b></div>`).join('')}${how}
    <div class="hint">Это сведения из описания проекта и найденных источников, а не подтверждённые условия выплат.</div></div>`;
}
function extHtml(p) {
  const x = p.ext; if (!x) return '';
  const w = x.web, t = x.tg, parts = [];
  const V = { positive: ['good', 'в основном положительно'], mixed: ['mid', 'мнения разные'], negative: ['bad', 'пишут о проблемах'], no_data: ['', 'независимых данных не нашли'] };
  if (w) {
    const [cls, lbl] = V[w.verdict];
    parts.push(`<div class="extv ${cls}">${lbl}</div>${w.summary ? `<p class="desc" style="margin:6px 0 0">${esc(w.summary)}</p>` : ''}`);
    if (w.sources && w.sources.length) parts.push(`<div class="srcs">${w.sources.map(r => `<button data-act="link" data-url="${esc(r.url)}">${r.tone ? `<b style="opacity:.8">[${TONE[r.tone][1]}]</b> ` : ''}${esc(r.title)} ${ic('out', 12)}</button>`).join('')}</div>`);
  }
  if (t) {
    const age = t.age_days == null ? '' : t.age_days >= 365 ? `, канал ${Math.floor(t.age_days / 365)} г.` : `, канал ${t.age_days} дн.`;
    parts.push(`<div class="crow2"><span>Telegram-канал @${esc(t.username)}</span><b class="sm">${(t.subs || 0).toLocaleString('ru-RU')} подп.${age}</b></div>
      <div class="crow2"><span>Постов за 30 дней</span><b class="sm">${t.posts_30d}</b></div>`);
  }
  const d = x.ts ? Math.max(0, Math.floor((Date.now() / 1000 - x.ts) / 86400)) : null;
  return `<div class="box"><div class="rrow"><span><b>Что пишут в сети</b></span></div>${parts.join('')}
    <div class="hint">Найдено автоматически${d != null ? `, обновлено ${d ? d + ' дн. назад' : 'сегодня'}` : ''}. Может быть неточно, проверь источники. Эти данные входят в индекс доверия.</div></div>`;
}
function earnHtml(p) {
  const e = p.earn || { n: 0 };
  const head = e.median != null
    ? `<div class="earn"><b>≈ ${usd(e.median)} $</b><span>в день, обычно от ${usd(e.low)} до ${usd(e.high)} $</span></div>
       <div class="hint" style="margin-top:2px">По ${e.n} отчётам людей${e.with_proof ? `, из них с подтверждённым пруфом: ${e.with_proof}` : ''}.</div>`
    : `<div class="hint" style="margin-top:0">Отчётов пока ${e.n}. Нужно минимум 3, чтобы показать средний заработок.</div>`;
  return `<div class="box"><div class="rrow"><span><b>Сколько реально получают</b></span>
    <button class="btn sm" data-act="earnsheet">${e.mine ? 'Изменить мой' : 'Мой результат'}</button></div>${head}</div>`;
}
function earnSheet() {
  const m = (S.project.earn || {}).mine || {};
  showSheet(`<h3>Мой результат</h3><p class="muted">Сколько ты реально получил от проекта. Один отчёт на проект, его можно изменить. Чем честнее цифры, тем полезнее для всех (+5 XP).</p>
    <label class="f"><span>Сколько получил, в долларах (примерно)</span><input id="e_amount" type="number" inputmode="decimal" min="0" value="${m.amount || ''}" placeholder="Например, 7.5"></label>
    <label class="f"><span>За сколько дней</span><input id="e_days" type="number" inputmode="numeric" min="1" max="365" value="${m.days || ''}" placeholder="Например, 10"></label>
    <button class="btn main block" data-act="sendearn">Отправить</button>`);
}
function proofsHtml(p) {
  const th = S.proofs.map(r=>`<div class="reviewshot"><button class="pthumb" data-act="zoom" data-id="${r.id}"><img loading="lazy" src="/api/proofs/${r.id}/img" alt="Скриншот"></button><small>${r.kind==='experience'?'Опыт':'Выплата'}</small>${r.note?`<small>${esc(r.note)}</small>`:''}</div>`).join('');
  return `<div class="box"><div class="rrow"><b>${ic('camera',18)} Скриншоты участников</b><button class="btn sm" data-act="proofsheet">${ic('plus',14)} Добавить</button></div>
    ${th?`<div class="pthumbs">${th}</div>`:'<p class="muted">Пока нет опубликованных скриншотов.</p>'}
    <div class="hint">Можно прислать выплату, интерфейс или проблему. Фото появится после модерации. Только подтверждение выплаты учитывается как пруф.</div></div>`;
}
function ownerHtml(p) {
  if (p.is_owner || (S.me && S.me.is_admin)) return `<button class="btn main block" data-act="cabinet" style="margin-bottom:6px">Кабинет ${p.is_owner ? 'владельца' : '(админ)'}</button>`;
  if (!p.has_owner) return `<button class="ownlink" data-act="claimsheet">Это ваш проект? Подтвердить владение</button>`;
  return '';
}
function commentHtml(c, isReply) {
  const n = nameOf(c);
  return `<div class="cm ${isReply ? 'reply' : ''}"><div class="av" style="--c:${color(n)}">${esc(n.charAt(0).toUpperCase())}</div>
    <div class="cb"><div class="ch"><b>${esc(n)}</b>${c.is_team ? '<i class="adm team">команда</i>' : ''}${c.is_admin_author ? '<i class="adm">админ</i>' : ''}${c.pro ? '<i class="adm pro">PRO</i>' : ''}<em class="lv">${esc(c.title)}</em><span>${ago(c.created_at)}</span></div>
      <div class="ct">${esc(c.text)}</div>
      <div class="ca"><button class="${c.liked ? 'on' : ''}" data-act="like" data-id="${c.id}">${ic('heart', 14)} ${c.likes || ''}</button>
        <button data-act="reply" data-id="${c.id}">Ответить</button>
        ${c.can_delete ? `<button data-act="delcm" data-id="${c.id}">Удалить</button>` : ''}</div>
      ${isReply ? '' : (S.comments.filter(r => r.parent_id === c.id).map(r => commentHtml(r, true)).join(''))}
    </div></div>`;
}
function paintComments() {
  const el = $('#cm'); if (!el) return;
  if(['author','community'].includes(S.project?.category)){el.innerHTML='';$('#composer').hidden=true;return;}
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

async function openProject(id, reviews=false) {
  S.scroll = window.scrollY;
  S.pid = id; S.replyTo = null; S.comments = null; S.proofs = [];
  S.project = (S.items || []).concat(S.fav || [], S.authorProjects || [], S.communityChats || []).find(p => p.id === id) || null;
  render();
  window.scrollTo(0, 0);
  try {
    const [p, c, pr] = await Promise.all([api('/projects/' + id), api(`/projects/${id}/comments`), api(`/projects/${id}/proofs`)]);
    if (S.pid !== id) return;
    S.project = p; S.comments = c.items; S.proofs = pr.items; S.watch[id] = p.live_watching; syncItem(p);
    api(`/projects/${id}/hit`, { method: 'POST', body: { kind: 'view' } }).catch(() => {});
    paintProject(); paintComments();
    if (reviews && S.pid===id) $('#cm')?.scrollIntoView({block:'start',behavior:'auto'});
  } catch (e) { toast(e.message); closeProject(); }
}
function closeProject() {
  S.pid = null; S.project = null; S.comments = null; S.replyTo = null;
  render();
  window.scrollTo(0, S.scroll || 0);
  if (S.tab === 'live') loadTab('live').then(() => { if (S.tab === 'live' && S.pid == null) render(); }).catch(e => toast(e.message));
}

/* ───────── шторка «Добавить проект» ───────── */
function showSheet(inner) {
  const sh = $('#sheet'); sh.hidden = false;
  sh.innerHTML = `<div class="sheet-bg" data-act="closesheet"></div><div class="sheet-box">${inner}</div>`;
  if (tg) tg.BackButton.show();
}
function editorFactsHtml(p) {
  const m=p?.editor_facts||{};
  const input=(key,label,limit,placeholder='')=>`<label class="f"><span>${label}</span><input id="fact_${key}" maxlength="${limit}" placeholder="${esc(placeholder)}" value="${esc(m[key]||'')}"></label>`;
  const area=(key,label,limit,placeholder='')=>`<label class="f"><span>${label}</span><textarea id="fact_${key}" maxlength="${limit}" placeholder="${esc(placeholder)}">${esc(m[key]||'')}</textarea></label>`;
  const options=[['','Из данных проекта'],['none','Без вложений'],['small','Вложения возможны'],['required','Нужны вложения'],['unknown','Неизвестно']];
  return `<section id="editor-facts"><h3 class="ctitle">Условия проекта</h3>
    <p class="hint">Можно редактировать каждый пункт. Пустое поле оставляет данные из источников. Голоса и скрины участников не изменяются.</p>
    ${area('payouts','Выплаты: твои сведения',500,'Например, когда и сколько выводила')}
    ${input('min_out','Минимальный вывод',120,p?.min_out||'Например, 5 USDT')}
    <label class="f"><span>Вложения</span><select id="fact_invest">${options.map(([k,v])=>`<option value="${k}"${(m.invest||'')===k?' selected':''}>${v}</option>`).join('')}</select></label>
    ${input('history','История проекта',160,p?.known_since?'Упоминался с '+p.known_since:'Например, работает с мая 2025')}
    ${input('pay_speed','Скорость вывода',120,p?.pay_speed||'Например, до суток')}
    ${input('countries','Страны',200,GEO[p?.geo]||'Например, Украина, Польша')}
    ${area('how','Что надо делать',1500,p?.site?.how||p?.short_desc||'Опиши шаги')}
    ${area('checked','Что проверено тобой',1500,p?.checked||'Например, регистрация и вывод')}
    </section>`;
}
function openSheet(p=null) {
  const admin=Boolean(S.me?.is_admin), editing=Boolean(p?.id && admin);
  const cats=S.cats.slice();
  if(admin)cats.push({key:'author',name:'Вне каталога (скрыто)'},{key:'community',name:'Полезные чаты'});
  showSheet(`<h3>${editing?'Редактировать проект':'Добавить проект'}</h3>
    <label class="f"><span>Название</span><input id="f_name" maxlength="40" placeholder="Например, Rollercoin" value="${esc(p?.name||'')}"></label>
    <label class="f"><span>Категория</span><select id="f_cat">${cats.map(c=>`<option value="${esc(c.key)}"${p?.category===c.key?' selected':''}>${esc(c.name)}</option>`).join('')}</select></label>
    <label class="f"><span>Ссылка на проект</span><input id="f_url" inputmode="url" placeholder="https://…" value="${esc(p?.url||'')}"></label>
    <label class="f"><span>Telegram (необязательно)</span><input id="f_tg" placeholder="@username или t.me/…" value="${esc(p?.tg_url||'')}"></label>
    <label class="f"><span>Коротко, в чём суть</span><input id="f_short" maxlength="120" value="${esc(p?.short_desc||'')}"></label>
    <label class="f"><span>Подробнее</span><textarea id="f_desc" maxlength="1500">${esc(p?.description||'')}</textarea></label>
    ${admin?editorFactsHtml(p):''}
    <button class="btn main block" data-act="submit" data-id="${editing?Number(p.id):''}">${editing?'Сохранить':'Добавить в каталог'}</button>
    ${editing?adminCardActions(p):''}`);
  if(admin) {
    const sync=()=>{const facts=$('#editor-facts');if(facts)facts.hidden=['banks','crypto_cards','author','community'].includes($('#f_cat').value);};
    $('#f_cat').addEventListener('change',sync);sync();
  }
}
function adminCardActions(p){
  const id=Number(p.id);
  if(!S.me?.is_admin||!id)return '';
  const archived=p.status==='archived'||(S.archived||[]).some(x=>Number(x.id)===id);
  return `<div class="admin-project-actions">
    <button class="btn block" data-act="${archived?'adminrestore':'adminhide'}" data-id="${id}">${archived?'Восстановить в каталоге':'Скрыть из каталога'}</button>
    <button class="btn block danger-action" data-act="admindelete" data-id="${id}">Удалить проект</button>
  </div>`;
}
function guardAdmin(){if(!S.me?.is_admin)throw new Error('Только для админа');}
function adminFind(id){return [...(S.items||[]),...S.authorProjects,...S.communityChats,...(S.archived||[]),...(S.project?[S.project]:[])].find(p=>Number(p.id)===Number(id));}
function adminMenu(id){
  guardAdmin();
  const p=adminFind(id);if(!p)throw new Error('Проект не найден');
  showSheet(`<h3>${esc(p.name)}</h3><button class="btn block" data-act="adminedit" data-id="${id}">Обновить информацию</button>
    ${adminCardActions(p)}
    <button class="btn block" data-act="closesheet">Отмена</button>`);
}
async function adminArchive(){
  guardAdmin(); S.archived=(await api('/admin/projects/archived')).items;
  showSheet(`<h3>Скрытые проекты</h3><p class="muted">Ты убрала эти карточки из каталога. Это не означает, что они заскамились. Отзывы и ссылки сохранены.</p>${S.archived.map(p=>`<div class="archive-card"><b>${esc(p.name)}</b><div class="two"><button class="btn" data-act="adminedit" data-id="${p.id}">Изменить</button><button class="btn main" data-act="adminrestore" data-id="${p.id}">Восстановить</button></div><button class="btn block danger-action" data-act="admindelete" data-id="${p.id}">Удалить проект</button></div>`).join('')||'<div class="empty">Скрытых проектов нет.</div>'}`);
}
async function adminState(id,action){
  guardAdmin(); await api('/admin/projects/'+id+'/status',{method:'POST',body:{action}});
  closeSheet(); if(action==='archive'&&S.pid===id)closeProject();await loadTab('catalog'); S.fav=null; render(); toast(action==='archive'?'Проект скрыт. Можно восстановить в профиле.':'Проект восстановлен');
}
function adminDeleteConfirm(id){
  guardAdmin();const p=adminFind(id);if(!p)throw new Error('Проект не найден');
  S.deleteTarget={id:Number(p.id),name:p.name};
  showSheet(`<h3>Удалить ${esc(p.name)}?</h3>
    <p>Карточка, отзывы, комментарии, голоса, скриншоты и избранное будут удалены навсегда. Восстановить через профиль нельзя.</p>
    <p class="muted">Если нужно временно убрать проект, выбирай «Скрыть», а не удаление.</p>
    <button class="btn block danger-confirm" data-act="adminconfirmdelete" data-id="${Number(p.id)}">Удалить навсегда</button>
    <button class="btn block" data-act="closesheet">Отмена</button>`);
}
async function adminDelete(el){
  guardAdmin();const target=S.deleteTarget;
  if(el.disabled||!target||target.id!==Number(el.dataset.id))return;
  el.disabled=true;
  try{
    await api('/admin/projects/'+target.id,{method:'DELETE',body:{confirm_name:target.name}});
    for(const key of ['items','featured','authorProjects','communityChats','archived','fav'])if(S[key])S[key]=S[key].filter(p=>Number(p.id)!==target.id);
    if(S.profile?.my_projects)S.profile.my_projects=S.profile.my_projects.filter(p=>Number(p.id)!==target.id);
    S.deleteTarget=null; if(S.pid===target.id)closeProject();closeSheet();
    if(!catalogKinds().some(([key])=>key===S.catalogKind))S.catalogKind='projects';
    render();toast('Проект удалён навсегда');
    try{await loadTab('catalog');if(S.tab==='profile')await loadTab('profile');render();}catch(e){console.warn('catalogue refresh failed after deletion');}
  }finally{el.disabled=false;}
}
function adminUsersHtml(data,query){
  const off=Number(data.offset)||0, count=Number(data.matched)||0, total=Number(data.total)||0;
  return `<h3>Пользователи</h3><p class="muted">Всего: ${total}${query?' · Найдено: '+count:''}</p>
    <div class="admin-user-search"><input id="admin-user-q" type="search" placeholder="Ник, имя или ID" value="${esc(query)}" maxlength="100"><button class="btn" data-act="adminusersearch">Найти</button></div>
    <div class="admin-user-list">${data.items.map(u=>`<article class="admin-user-row"><span class="admin-user-avatar">${esc((u.first_name||u.username||'?').charAt(0).toUpperCase())}</span><div><b>${esc(u.first_name||'Без имени')}</b><small>${u.username?'@'+esc(u.username):'Без username'} · ID ${Number(u.id)}</small></div><time>${new Date(Number(u.created_at)*1000).toLocaleDateString('ru-RU',{day:'2-digit',month:'2-digit',year:'numeric'})}</time></article>`).join('')||'<p class="empty">Пользователи не найдены.</p>'}</div>
    <div class="admin-user-pages">${off>0?`<button class="btn" data-act="adminuserpage" data-offset="${Math.max(0,off-50)}">← Назад</button>`:''}
    <span class="muted">${count?off+1:0}–${Math.min(off+data.items.length,count)} из ${count}</span>
    ${data.has_more?`<button class="btn" data-act="adminuserpage" data-offset="${off+data.items.length}">Далее →</button>`:''}</div>`;
}
async function adminUsers(query='',offset=0){
  guardAdmin();const r=await api('/admin/users?'+new URLSearchParams({q:query,offset,limit:50}));S.adminUserQuery=query;showSheet(adminUsersHtml(r,query));
}
function closeSheet() { S.deleteTarget=null; const sh = $('#sheet'); sh.hidden = true; sh.innerHTML = ''; syncBack(); }
async function submitProject(el) {
  const v = id => $(id).value.trim();
  const body = { name: v('#f_name'), category: $('#f_cat').value, url: v('#f_url'), tg_url: v('#f_tg'), short_desc: v('#f_short'), description: v('#f_desc') };
  if (body.name.length < 2 || !body.url || body.short_desc.length < 5) return toast('Заполни название, ссылку и описание');
  const id=Number(el?.dataset.id||0);
  if(S.me?.is_admin && $('#editor-facts') && !$('#editor-facts').hidden) {
    body.editor_facts=Object.fromEntries(['payouts','min_out','invest','history','pay_speed','countries','how','checked'].map(key=>[key,v('#fact_'+key)]));
  }
  if(id){guardAdmin();await api('/admin/projects/'+id,{method:'PATCH',body});closeSheet();await loadTab('catalog');S.fav=null;if(S.pid===id){S.project=await api('/projects/'+id);syncItem(S.project);}render();toast('Изменения сохранены');return;}
  const r = await api('/projects', { method: 'POST', body });
  closeSheet();
  toast(r.status === 'approved' ? 'Проект добавлен' : 'Отправлено на модерацию');
  if (r.status === 'approved') { await loadTab('catalog'); render(); }
}

/* ───────── пруфы, владелец, кабинет, оплата ───────── */
function fileToDataUrl(file, max = 1000) {
  return new Promise((res, rej) => {
    const img = new Image(), url = URL.createObjectURL(file);
    img.onload = () => {
      const k = Math.min(1, max / Math.max(img.width, img.height)), c = document.createElement('canvas');
      c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
      c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
      URL.revokeObjectURL(url); res(c.toDataURL('image/jpeg', 0.82));
    };
    img.onerror = () => rej(new Error('Не удалось открыть картинку'));
    img.src = url;
  });
}
function proofSheet() {
  S.proofImg = null;
  showSheet(`<h3>Добавить скриншот</h3><p class="muted">Закрой личные данные, номера карт и кошельков, коды и пароли. Скрин проверит модератор.</p>
    <label class="f"><span>Что на фото?</span><select id="f_kind"><option value="payout">Подтверждение выплаты</option><option value="experience">Мой опыт / ошибка / интерфейс</option></select></label>
    <label class="filebox" id="fb">${ic('camera', 28)}<span>Выбрать скриншот</span><input id="f_file" type="file" accept="image/*" hidden></label>
    <label class="f"><span>Комментарий (необязательно)</span><input id="f_note" maxlength="200" placeholder="Например, вывод 5$ за 2 дня"></label>
    <button class="btn main block" data-act="sendproof">Отправить на проверку</button>`);
}
function claimSheet() {
  showSheet(`<h3>Владение проектом</h3><p class="muted">Напиши, как тебя найти: свой аккаунт в Telegram-канале проекта, почту на сайте или другое подтверждение. Админ проверит заявку.</p>
    <label class="f"><span>Подтверждение</span><textarea id="f_claim" maxlength="300"></textarea></label>
    <button class="btn main block" data-act="sendclaim">Отправить заявку</button>`);
}
async function cabinetSheet() {
  const c = await api(`/projects/${S.pid}/cabinet`), pr = c.prices;
  const mx = Math.max(1, ...c.series.map(d => d.views));
  const bars = c.series.map(d => `<div class="bcol"><i style="height:${Math.max(4, d.views / mx * 100)}%"></i><small>${d.day.slice(8)}</small></div>`).join('');
  const featured = c.featured_until > Date.now() / 1000;
  const verify = c.verified ? `<div class="okline">${ic('shield', 18)} Значок «Проверено» выдан</div>`
    : c.verify_requested ? '<div class="muted">Заявка на значок на проверке</div>'
    : `<button class="btn block" data-act="buy" data-kind="verify">${ic('shield', 18)} Значок «Проверено» · ${money(pr.verify)}</button>`;
  showSheet(`<h3>Кабинет</h3><div class="muted" style="margin:-8px 0 12px">${esc(c.project.name)}</div>
    <div class="kgrid"><div><b>${c.views}</b><small>${ic('eye', 12)} просмотров</small></div><div><b>${c.clicks}</b><small>${ic('out', 12)} переходов</small></div>
      <div><b>${c.project.favs}</b><small>${ic('star', 12)} в избранном</small></div><div><b>${c.project.up}</b><small>${ic('up', 12)} голосов</small></div></div>
    <div class="bars">${bars}</div><div class="muted" style="font-size:12px;margin-bottom:14px">Просмотры за 7 дней (уникальные люди)</div>
    <div class="rrow"><span>${ic('bolt', 18)} Рекомендуем в каталоге</span></div>
    <div class="muted" style="margin:6px 0 10px">${featured ? 'Работает до ' + dateStr(c.featured_until) + '. Покупка продлит срок.' : 'Твой проект появится в блоке над каталогом с пометкой «Реклама».'}</div>
    <div class="two"><button class="btn" data-act="buy" data-kind="feature7">7 дней · ${money(pr.feature7)}</button>
      <button class="btn" data-act="buy" data-kind="feature30">30 дней · ${money(pr.feature30)}</button></div>
    <div style="margin-top:12px">${verify}</div>`);
}
async function buy(kind, pid) {
  const r = await api('/pay', { method: 'POST', body: { kind, project_id: pid || null } });
  const done = async st => {
    if (st === 'paid') {
      toast('Оплачено, применяю…'); closeSheet();
      setTimeout(async () => {
        try {
          S.profile = await api('/profile');
          if (S.pid) { S.project = await api('/projects/' + S.pid); syncItem(S.project); paintProject(); }
          else render();
        } catch (e) {}
      }, 1800);
    } else if (st === 'failed') toast('Оплата не прошла');
  };
  if (tg && tg.openInvoice) tg.openInvoice(r.link, done); else openLink(r.link);
}
// Keep Telegram source URLs and quoted posts in the backend, not in the code list.
function promoServiceLabel(service, fallback='') {
  const plain=String(service||fallback||'').trim().replace(/^https?:\/\//i,'').replace(/^(?:t\.me|telegram\.me)\//i,'').replace(/^@/,'').split(/[?#]/)[0];
  return plain || 'Проект не определён';
}
function visiblePromoRows(rows, days=7, now=Date.now()/1000) {
  const seen=new Set();
  return [...(rows||[])].filter(p=>p.code && Number(p.last_ts)>=now-days*86400 && Number(p.last_ts)<=now+300)
    .sort((a,b)=>Number(b.last_ts)-Number(a.last_ts))
    .filter(p=>{
      const key=String(p.code)+'|'+promoServiceLabel(p.service).toLowerCase();
      if(seen.has(key))return false;
      seen.add(key);return true;
    });
}
function promoCard(p, fallback) {
  return `<article class="promo-code-card">
    <div class="promo-code-meta"><span>${esc(promoServiceLabel(p.service,fallback))}</span><small>${p.kind==='cipher'?'Шифр · ':''}${esc(ago(p.last_ts))}</small></div>
    <div class="promo-code-row"><code>${esc(p.code)}</code><button class="btn main" data-act="copycode" data-code="${esc(p.code)}" aria-label="Скопировать промокод">${ic('copy',16)} Копировать</button></div>
  </article>`;
}
function promosBlock() {
  const latestPromos=visiblePromoRows(S.promoList,7);
  const promoRows=S.promoSearch?visiblePromoRows(S.promoSearch.promos,14):latestPromos;
  const promos=promoRows.map(p=>promoCard(p,S.promoSearch?.query)).join('');
  return `<section class="card2" id="promos"><div class="c2h"><b>Промокоды</b><span>${promoRows.length}</span></div>
    <p class="muted" style="margin:0 0 10px">${S.promoSearch?'Результаты поиска за 14 дней.':'Последние 7 дней · новые сверху.'} Активация кодов не проверена.</p>
    <label class="f"><span>Найти код для приложения</span><input id="promo_query" maxlength="80" placeholder="Название или @бот" value="${esc(S.promoQuery)}" autocomplete="off"></label>
    <button class="btn main block" data-act="promosearch">Искать по названию</button>
    <button class="btn block" style="margin-top:6px" data-act="radarpromos">Все свежие промокоды</button>
    ${S.promoSearch ? `<div class="hint" style="margin:8px 0">Найдено кодов: ${promoRows.length}</div>` : ''}
    ${S.promoList!==null||S.promoSearch ? (promos || '<div class="muted" style="margin-top:10px">' + (S.promoSearch ? 'Свежих кодов для этого запроса не найдено. Попробуй @бот или точное название.' : 'За последние 7 дней кодов нет. Можно обновить список или поискать по названию.') + '</div>') : '<div class="muted">Загрузка…</div>'}</section>`;
}
function profileView() {
  const P = S.profile;
  if (!P) return '<div class="title">Профиль</div><div class="empty">Загрузка…</div>';
  const link = S.me_bot ? `https://t.me/${S.me_bot}?start=r_${S.me.id}` : '';
  const name = nameOf(S.me);
  return `<div class="title">Профиль</div>
  <section class="me">
    <div class="av big" style="--c:${color(name)}">${esc(name.charAt(0).toUpperCase())}</div>
    <div class="mi"><b>${esc(name)}</b>${P.pro ? '<i class="adm pro">PRO</i>' : ''}</div>
  </section>

  <div class="pstats"><div><b>${P.votes}</b><small>голосов</small></div><div><b>${P.verdicts}</b><small>отзывов</small></div>
    <div><b>${P.comments}</b><small>комментов</small></div><div><b>${P.proofs}</b><small>пруфов</small></div></div>
  ${P.pro?`<p class="muted">PRO активен до ${dateStr(P.pro_until)}. Все оплаченные возможности сохранены.</p>`:''}
  ${link ? `<section class="card2"><div class="c2h">${ic('users', 20)}<b>Пригласи друзей</b><span>${P.refs} приглашено</span></div>
    <p class="muted" style="margin:0 0 10px">Поделись каталогом с друзьями.</p>
    <div class="reflink">${esc(link)}</div>
    <div class="two"><button class="btn main" data-act="share">${ic('send', 16)} Поделиться</button><button class="btn" data-act="copy">${ic('copy', 16)} Копировать</button></div></section>` : ''}

  ${S.me?.is_admin?'<div class="admin-profile-tools"><button class="btn block" data-act="adminmanagement">Управление каталогом</button><button class="btn block" data-act="adminusers">Пользователи</button></div>':''}
  <button class="btn block" data-act="welcome" style="margin:10px 0">О Radarapps · заставка</button>
  ${promosBlock()}
  ${P.my_projects.filter(p=>!['author','community'].includes(p.category)).length?`<h3 class="ctitle" style="margin-top:20px">Мои предложения</h3>${P.my_projects.filter(p=>!['author','community'].includes(p.category)).map(card).join('')}`:''}`;

}

/* ───────── роутинг и рендер ───────── */
function syncBack() { if (tg) { (S.pid != null || !$('#sheet').hidden || (S.tab === 'catalog' && S.section && !S.quiz) || S.tab === 'live') ? tg.BackButton.show() : tg.BackButton.hide(); } }
function render() {
  const inProject = S.pid != null;
  if (S.quiz && !inProject) { $('#tabs').hidden = true; $('#composer').hidden = true; $('#view').innerHTML = quizView(); return; }
  $('#tabs').hidden = inProject;
  $('#composer').hidden = !inProject;
  const view = $('#view');
  if (inProject) {
    view.innerHTML = projectShell(); paintProject(); paintComments(); paintComposer();
  } else {
    const tabs = TABS.filter(([k]) => k !== 'deals' || S.dealsEnabled);
    $('#tabs').style.gridTemplateColumns = `repeat(${tabs.length},1fr)`;
    $('#tabs').innerHTML = tabs.map(([k, n]) => `<button class="${(S.tab === k || (S.tab === 'live' && k === 'catalog')) ? 'on' : ''}" data-act="tab" data-key="${k}">
      ${ic(k === 'check' ? 'shield' : 't_' + k, 24)}${n}</button>`).join('');
    const home = S.tab === 'catalog' && !S.section;
    view.innerHTML = { catalog: catalogView, deals: dealsView, feed: feedView, fav: favView, rating: ratingView, profile: profileView, live: liveView }[S.tab]();
    if (!home) S.homeShown = false;
    else if (S.items && !S.homeShown) setTimeout(() => { S.homeShown = true; }, 700);
  }
  syncBack();
}
async function loadTab(tab) {
  if (tab === 'catalog') {
    S.catalogError=null;
    try {catalogData(await api('/projects'));}
    catch(e){S.catalogError=e.message||'Ошибка загрузки';throw e;}
  }
  if (tab === 'live') S.live = await api('/live-radar');
  if (tab === 'deals') S.deals[S.dealSection] = (await api('/deals?section=' + S.dealSection)).items;
  if (tab === 'fav') S.fav = (await api('/favorites')).items;
  if (tab === 'feed') S.feed = (await api('/feed')).items;
  if (tab === 'rating') S.board = await api('/leaderboard');
  if (tab === 'profile') {
    S.profile = await api('/profile');
    const tasks=[api('/promos').then(r=>{S.promoList=r.promos;}).catch(e=>{S.promoList=[];toast(e.message);})];
    await Promise.all(tasks);
  }
}

/* ───────── действия ───────── */
const actions = {
  async tab(el) {
    if (el.dataset.key === 'check') { checkSheet(''); return; }
    if (el.dataset.key === 'catalog') S.section = null;
    S.tab = el.dataset.key; hap(); render(); window.scrollTo(0, 0);
    await loadTab(S.tab); if (S.pid == null) render();
  },
  async reloadcatalog() {
    S.catalogError=null;render();
    try {await loadTab('catalog');} finally {if(S.tab==='catalog'&&S.pid==null)render();}
  },
  async tilefav(el) {
    const id=+el.dataset.id, p=(S.items||[]).find(x=>x.id===id);
    if(!p || el.disabled) return;
    el.disabled=true;
    try { const updated=await api(`/projects/${id}/favorite`,{method:'POST',body:{on:!p.my_fav}}); syncItem(updated); S.fav=null; hap();
      const saved=Boolean(updated.my_fav); el.classList.toggle('on',saved);el.setAttribute('aria-pressed',String(saved));el.setAttribute('aria-label',saved?'Убрать из избранного':'В избранное');el.innerHTML=ic(saved?'star':'staro',20);
      toast(saved?'Добавлено в избранное':'Убрано из избранного');
    } finally {el.disabled=false;}
  },
  tilecheck(el) {const p=(S.items||[]).find(x=>x.id===+el.dataset.id);if(p) checkSheet(p.url);},
  tilereviews(el) {return openProject(+el.dataset.id,true);},
  welcome() {S.tab='catalog';S.section=null;S.catalogKind='projects';S.q='';S.cat='all';S.flt={};S.sort='new';render();window.scrollTo(0,0); startEntry(true);},
  homecheck() { checkSheet(($('#home_check') || {}).value || ''); },
  signalsheet: () => signalSheet(),
  livefilter(el) { S.liveFilter = el.dataset.key; render(); },
  async watchlive(el) {
    const id = +el.dataset.id; const p = S.live.items.find(x => x.id === id);
    const r = await api(`/projects/${id}/live-watch`, {method:'POST',body:{on:!p.watching}});
    p.watching = r.watching; S.watch[id] = r.watching; render();
  },
  async watchproject() {
    const id = S.pid; const r = await api(`/projects/${id}/live-watch`, {method:'POST',body:{on:!S.watch[id]}});
    S.watch[id]=r.watching; if (S.live) { const p = S.live.items.find(x=>x.id===id); if(p) p.watching=r.watching; } paintProject(); toast(r.watching?'Следишь за сигналами':'Подписка снята');
  },
  async sendsignal() {
    const note = $('#live_note').value.trim();
    if(note.length<10) return toast('Опиши событие подробнее');
    await api(`/projects/${S.pid}/signals`,{method:'POST',body:{kind:$('#live_kind').value,note}});
    closeSheet(); toast('Отправлено на модерацию');
  },
  async reviewsignal(el) {
    await api(`/signals/${el.dataset.id}/${el.dataset.kind}`,{method:'POST'});
    S.live=await api('/live-radar'); render(); toast('Сигнал обработан');
  },
  sharesignal(el) {
    const p = S.live.items.find(x=>x.id===+el.dataset.id);
    if(!S.me_bot) return toast('Ссылка будет доступна в Telegram');
    const url = `https://t.me/${S.me_bot}?start=p_${p.id}`;
    const text = `📡 Радар: ${p.name} · ${p.label}${liveDateSuffix(p)}. Это не гарантия безопасности.`;
    openLink(`https://t.me/share/url?url=${encodeURIComponent(url)}&text=${encodeURIComponent(text)}`);
  },
  open: (el) => { closeSheet(); return openProject(+el.dataset.id); },
  async dealsec(el) { S.dealSection = el.dataset.key; hap(); render(); await loadTab('deals'); if (S.tab === 'deals' && S.pid == null) render(); },
  async dealrefresh(el) {
    const sec = S.dealSection; el.disabled = true; el.textContent = 'Ищу, это пара минут…';
    try {
      const r = await api('/deals/refresh?section=' + sec, { method: 'POST' });
      S.deals[sec] = r.items;
      toast(r.running ? 'Ещё ищу, загляни через пару минут' : r.added ? `Добавлено новых: ${r.added}` : 'Нового пока нет');
    } finally { if (S.tab === 'deals' && S.pid == null) render(); }
  },
  async copycode(el) {
    const code=el.dataset.code;
    try { await navigator.clipboard.writeText(code); toast('Код скопирован'); return; } catch (_) {}
    const field=document.createElement('textarea'); field.value=code; field.setAttribute('readonly',''); field.style.position='fixed';field.style.opacity='0';document.body.appendChild(field);
    try {field.select();field.setSelectionRange(0,code.length);if(document.execCommand('copy')){toast('Код скопирован');return;}} catch (_) {}
    finally {field.remove();}
    toast('Выдели код и скопируй вручную');
  },
  back: () => closeProject(),
  section(el) { S.section = el.dataset.key; S.catalogKind='projects'; S.cat = 'all'; S.q = ''; S.flt = {}; hap(); render(); window.scrollTo(0, 0); },
  home() { S.section = null; S.catalogKind='projects'; S.q = ''; S.cat = 'all'; S.flt = {}; hap(); render(); window.scrollTo(0, 0); },
  sos: () => { hap(); sosSheet(); },
  flt(el) { if(el.dataset.key!=='none')return; S.flt.none=!S.flt.none;hap();render(); },
  async seg(el) { S.boardTab = el.dataset.key; render(); },
  addproject: () => {guardAdmin();openSheet();},
  catalogkind(el) {const kind=el.dataset.key;if(!catalogKinds().some(([key])=>key===kind)||S.catalogKind===kind)return;S.catalogKind=kind;S.cat='all';S.q='';S.flt={};S.section=null;hap();render();window.scrollTo(0,0);},
  suggestproject: () => suggestSheet(),
  sendsuggestion: el => sendSuggestion(el),
  adminmanagement: () => adminManagement(),
  chatjump: () => $('#community-chats')?.scrollIntoView({block:'start',behavior:'auto'}),
  addchat: () => {guardAdmin();openSheet({category:'community'});},
  shot(el) {
    const sh = (S.project && S.project.shots) || [];
    const box = document.createElement('div'); box.className = 'lightbox';
    box.innerHTML = `<div class="lbrow">${sh.map(id => `<img src="/api/shots/${id}/img" alt="">`).join('')}</div><button class="lbx" aria-label="Закрыть">×</button>`;
    box.addEventListener('click', ev => { if (ev.target.tagName !== 'IMG') box.remove(); });
    document.body.appendChild(box);
    const row = box.firstChild; row.scrollLeft = (+el.dataset.i) * row.clientWidth;
  },
  async openpromos() {await actions.tab({dataset:{key:'profile'}});$('#promos')?.scrollIntoView({block:'start',behavior:'auto'});},
  async promosearch(el) {
    const q = ($('#promo_query') || {}).value?.trim() || '';
    if (q.length < 3) return toast('Введи название или @бот');
    S.promoQuery = q;
    el.disabled = true; el.textContent = 'Ищу коды…';
    try { S.promoSearch=S.me?.is_admin?await api('/radar/promos/search',{method:'POST',body:{query:q}}):await api('/promos?q='+encodeURIComponent(q)); }
    catch(e) { S.promoSearch = null; toast(e.message); }
    render();
  },
  async radarpromos(el) {
    S.promoSearch = null; S.promoQuery = '';
    el.disabled = true; el.textContent = 'Ищу коды…';
    try {
      if(S.me?.is_admin)await api('/radar/promos/refresh',{method:'POST'});
      const r=await api('/promos');S.promoList=r.promos;
      toast(r.promos.length ? `Найдено кодов: ${r.promos.length}` : 'Свежих кодов пока нет');
    } catch (e) { toast(e.message); }
    render();
  },
  async qa(el) {
    hap(); S.quiz.a[el.dataset.k] = el.dataset.v;
    if (S.quiz.step < QUIZ.length - 1) { S.quiz.step++; render(); window.scrollTo(0, 0); return; }
    const r = await api('/quiz', { method: 'POST', body: S.quiz.a });
    S.match = r.items; S.matchOn = true; S.quiz = null; S.tab = 'catalog'; render(); window.scrollTo(0, 0);
    if (!r.items.length) toast('Под такие ответы пока ничего нет, загляни в каталог');
  },
  qback() { S.quiz.step = Math.max(0, S.quiz.step - 1); render(); },
  async qskip() { await api('/quiz', { method: 'POST', body: { skip: true } }).catch(() => {}); S.quiz = null; render(); },
  qagain() { S.quiz = { step: 0, a: {} }; render(); window.scrollTo(0, 0); },
  closesheet: () => closeSheet(),
  submit: el => submitProject(el),
  adminmenu: el => adminMenu(Number(el.dataset.id)),
  async adminedit(el){guardAdmin();const p=await api('/projects/'+Number(el.dataset.id));openSheet(p);},
  adminarchive: () => adminArchive(),
  adminhide(el){guardAdmin();const id=Number(el.dataset.id),p=adminFind(id);if(!p)return;showSheet(`<h3>Скрыть ${esc(p.name)}?</h3><p>Отзывы и данные сохранятся. Ты сможешь восстановить проект в профиле.</p><button class="btn main block" data-act="adminconfirmhide" data-id="${id}">Скрыть проект</button><button class="btn block" data-act="closesheet">Отмена</button>`);},
  adminconfirmhide: el => adminState(Number(el.dataset.id),'archive'),
  adminrestore: el => adminState(Number(el.dataset.id),'restore'),
  admindelete: el => adminDeleteConfirm(Number(el.dataset.id)),
  adminconfirmdelete: el => adminDelete(el),
  adminusers: () => adminUsers(),
  adminusersearch: () => adminUsers($('#admin-user-q')?.value.trim()||''),
  adminuserpage: el => adminUsers(S.adminUserQuery||'',Number(el.dataset.offset)),
  link(el) {
    if (el.dataset.hit && S.pid) { // сначала короткое напоминание о безопасности, потом переход
      return showSheet(`<h3>Перед переходом</h3><ul class="tips">${safetyTips(S.project).map(t => `<li>${esc(t)}</li>`).join('')}</ul>
        <button class="btn main block" data-act="gogo" data-url="${esc(el.dataset.url)}">Перейти ${ic('out', 14)}</button>
        <button class="btn block" data-act="closesheet">Отмена</button>`);
    }
    openLink(el.dataset.url);
  },
  gogo(el) {
    api(`/projects/${S.pid}/hit`, { method: 'POST', body: { kind: 'click' } }).catch(() => {});
    closeSheet(); openLink(el.dataset.url);
  },
  proofsheet: () => proofSheet(),
  calc: () => calcSheet(),
  scan: () => runScan(),
  checksheet: () => checkSheet(),
  runcheck: () => runCheck(),
  earnsheet: () => earnSheet(),
  sendearn: async () => {
    const amount = parseFloat($('#e_amount').value), days = parseInt($('#e_days').value, 10);
    if (!(amount > 0) || !(days >= 1)) throw new Error('Заполни сумму и количество дней');
    const p = await api(`/projects/${S.pid}/earning`, { method: 'POST', body: { amount, days } });
    S.project = p; syncItem(p); closeSheet(); paintProject(); toast('Спасибо! Отчёт сохранён');
  },
  claimsheet: () => claimSheet(),
  cabinet: () => cabinetSheet(),
  buy: (el) => buy(el.dataset.kind, S.pid),
  zoom(el) { showSheet(`<img class="zoomimg" src="/api/proofs/${el.dataset.id}/img" alt="пруф">`); },
  async sendproof() {
    if (!S.proofImg) return toast('Выбери скриншот');
    await api(`/projects/${S.pid}/proofs`, { method: 'POST', body: { image: S.proofImg, note: $('#f_note').value.trim(), kind: $('#f_kind').value } });
    closeSheet(); toast('Отправлено на проверку');
  },
  async sendclaim() {
    await api(`/projects/${S.pid}/claim`, { method: 'POST', body: { note: $('#f_claim').value.trim() } });
    closeSheet(); toast('Заявка отправлена');
  },
  share() {
    const link = `https://t.me/${S.me_bot}?start=r_${S.me.id}`;
    openLink(`https://t.me/share/url?url=${encodeURIComponent(link)}&text=${encodeURIComponent('Проверь проект до того, как вложить деньги: голоса, отзывы, пруфы выплат')}`);
  },
  async copy() {
    const link = `https://t.me/${S.me_bot}?start=r_${S.me.id}`;
    try { await navigator.clipboard.writeText(link); toast('Ссылка скопирована'); } catch (e) { toast(link); }
  },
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

document.addEventListener('load', ev => {
  if(ev.target.matches?.('.project-art-img')) ev.target.classList.add('loaded');
}, true);
document.addEventListener('click', async ev => {
  const el = ev.target.closest('[data-act]');
  if (!el || !actions[el.dataset.act]) return;
  try { await actions[el.dataset.act](el); } catch (e) { toast(e.message); }
});
document.addEventListener('change', async ev => {
  if(ev.target.id==='catalog-category'){
    const v=ev.target.value;
    if(CATALOG_GROUPS.some(([key])=>key===v)){S.cat=v;hap();render();}
    return;
  }
  if(ev.target.id==='catalog-sort'){
    const v=ev.target.value;
    if(SORTS.some(([k])=>k===v)){S.sort=v;hap();render();}
    return;
  }
  if (ev.target.id !== 'f_file' || !ev.target.files[0]) return;
  try {
    S.proofImg = await fileToDataUrl(ev.target.files[0]);
    $('#fb').innerHTML = `<img src="${S.proofImg}" alt="">`;
  } catch (e) { toast(e.message); }
});
document.addEventListener('input', ev => {
  if (ev.target.id && ev.target.id.startsWith('c_')) calcPaint();
  if (ev.target.id === 'q') { S.q = ev.target.value; const l = $('#list'); if (l) l.innerHTML = listHtml(); const f = $('#feat'); if (f) f.innerHTML = featHtml(); const c=$('#community-chats');if(c)c.innerHTML=communityHtml(); }
});
document.addEventListener('keydown', ev => {
  if(ev.key==='Enter'&&ev.target.id==='admin-user-q'){ev.preventDefault();actions.adminusersearch().catch(e=>toast(e.message));}
  if (ev.key === 'Enter' && ev.target.id === 'home_check') { ev.preventDefault(); actions.homecheck(); }
  if (ev.key === 'Enter' && ev.target.id === 'ci') { ev.preventDefault(); actions.send().catch(e => toast(e.message)); }
});
if (tg) tg.BackButton.onClick(() => { if (!$('#sheet').hidden) closeSheet(); else if (S.pid != null) closeProject(); else if (S.tab === 'live') actions.tab({dataset:{key:'catalog'}}); else if (S.section) actions.home(); });

/* ───────── интерактивное знакомство с сообществом ───────── */
function startEntry(force=false) {
  const scene = $('#entry-scene');
  if (!scene || !scene.hidden) return;
  const ref=(tg && tg.initDataUnsafe && tg.initDataUnsafe.start_param)||'';
  if(!force && (params.get('p') || /^p_\d+$/.test(ref))) return;
  const key='radar-welcome-v3-'+((tg && tg.initDataUnsafe && tg.initDataUnsafe.user && tg.initDataUnsafe.user.id)||'local');
  try { if(!force && window.localStorage.getItem(key)) return; } catch (_) {}
  scene.classList.remove('entry-leaving');scene.classList.remove('entry-to-radar');scene.hidden=false;
  document.body.classList.add('entry-open');
  ['#view','#tabs','#composer'].forEach(sel=>{const e=$(sel);if(e)e.inert=true;});
  let leaving=false;
  const start=$('#entry-start');
  const onEscape=e=>{if(e.key==='Escape') leave();};
  function leave() {
    if(leaving)return;leaving=true;start.disabled=true;
    try {window.localStorage.setItem(key,'1');} catch (_) {}
    document.removeEventListener('keydown',onEscape); start.removeEventListener('click',leave);
    const reduced=window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const finish=(reveal=!reduced)=>{
      scene.hidden=true; start.disabled=false; S.revealMosaic=reveal;
      document.body.classList.remove('entry-open');document.body.classList.remove('entry-transition');
      ['#view','#tabs','#composer'].forEach(sel=>{const e=$(sel);if(e)e.inert=false;});
      if(S.me && S.tab==='catalog' && S.pid==null) render();
    };
    if(reduced){finish(false);return;}
    scene.classList.add('entry-to-radar');
    setTimeout(()=>finish(true),320);
  }
  start.disabled=false; start.addEventListener('click',leave);
  document.addEventListener('keydown',onEscape);
}

/* ───────── старт ───────── */
(async function boot() {
  startEntry();
  try {
    const me = await api('/me');
    S.me = me.user; S.supportReady = me.support_ready === true; S.cats = me.categories; S.me_bot = me.bot; SIMPLE = me.simple !== false; S.dealsEnabled = me.deals_enabled === true;
    // First launch opens the catalogue immediately. Personalisation is optional.
  } catch (e) {
    $('#tabs').hidden = true;
    $('#view').innerHTML = `<div class="empty" style="padding-top:30vh">${esc(e.message)}</div>`;
    return;
  }
  render();
  try { await loadTab('catalog'); } catch (e) { toast(e.message); }
  if (S.pid == null && !S.quiz) render();
  const sp0 = (tg && tg.initDataUnsafe && tg.initDataUnsafe.start_param) || params.get('ref') || '';
  if (/^r_\d+$/.test(sp0)) api('/ref', { method: 'POST', body: { code: sp0 } }).catch(() => {});
  const sp = (tg && tg.initDataUnsafe && tg.initDataUnsafe.start_param) || '';
  const deep = params.get('p') || (/^p_\d+$/.test(sp) ? sp.slice(2) : '');
  if (/^\d+$/.test(deep)) openProject(+deep);
})();
