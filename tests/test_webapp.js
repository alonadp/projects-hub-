// Run node tests/test_webapp.js from the repo root.
// Smoke test of actual template functions with deterministic data; not a browser screenshot.
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const source = fs.readFileSync('webapp/app.js','utf8').split('(async function boot()')[0];
const ctx = vm.createContext({window:{},document:{querySelector:()=>null,addEventListener:()=>{}},location:{search:'?dev=1'},URLSearchParams,URL,console,setTimeout,clearTimeout});
vm.runInContext(source, ctx);
vm.runInContext(`
S.me={id:1,is_admin:true};S.cats=[{key:'tasks',name:'Задания',emoji:'✅'}];
S.items=[{id:1,name:'Демо',short_desc:'<>',category:'tasks',up:1,down:0,paid:0,unpaid:0,scam:0,proofs:0,comments:0,favs:0,trust:50,level:'mid',created_at:1}];
S.live={ts:1700000000,items:[{id:1,name:'Демо',state:'alert',label:'Новые жалобы',signal_ts:1699999990,proof_ts:0,complaints:1,watching:false,signals:[{label:'Проблема',note:'<script>alert(1)</script>',ts:1699999990}]}],pending:[]};
`,ctx);
const loading=vm.runInContext('const savedCatalog=S.items; S.items=null; listHtml()',ctx);
assert(loading.includes('catalog-skeleton'));assert.equal((loading.match(/class="mosaic-card skeleton-card"/g)||[]).length,6);
assert(!loading.includes('rabbit-'));assert(!loading.includes('data-act="open"'));assert(loading.includes('aria-busy="true"'));
const retry=vm.runInContext('S.catalogError="Недоступно"; listHtml()',ctx);
assert(retry.includes('data-act="reloadcatalog"'));assert(!retry.includes('rabbit-'));
vm.runInContext('S.items=savedCatalog; S.catalogError=null',ctx);
const wholeApp=fs.readFileSync('webapp/app.js','utf8');
assert(!wholeApp.includes("await api('/match')"));
console.log('Loading uses the actual catalogue grid, no rabbit flash or redundant startup wait.');
const home=vm.runInContext('homeView()',ctx);
assert(home.includes('ЖИВОЙ РАДАР'));assert(home.includes('Демо'));assert(home.includes('Радар проектов'));assert(home.includes('id="q"'));assert(home.includes('Выплаты не подтверждены'));assert(!home.includes('Мин. вывод: не указан'));assert(home.includes('Без вложений'));
const live=vm.runInContext('liveView()',ctx);
assert(live.includes('signalpoint alert'));assert(live.includes('Отчёт')===false);assert(live.includes('Новые жалобы'));assert(live.includes('&lt;script&gt;'));assert(!live.includes('<script>alert(1)</script>'));
console.log('Home and live radar templates render, and escape untrusted notes.');
// API timestamps are already tied to the selected signal; the map, card and
// share text must consume that timestamp, not the latest separate proof.
vm.runInContext(`
const liveNow=Math.floor(Date.now()/1000), oldSignal=liveNow-12*86400;
S.me_bot='example_bot';
let lastShare='';
window.open=url=>{lastShare=url};
const datedSignal={id:1,name:'Демо',state:'alert',label:'Принят сигнал о проблеме с выводом',signal_ts:oldSignal,proof_ts:liveNow,complaints:0,watching:false,signals:[]};
S.live={ts:liveNow,items:[datedSignal],pending:[]};
`,ctx);
const signalCard=vm.runInContext('liveView()',ctx);
assert(signalCard.includes('left:74.80%;top:50.00%'));
assert(signalCard.includes('сигнал получен 12 дн назад'));
assert(signalCard.includes('Последний принятый скрин получен: '+vm.runInContext('dateStr(liveNow)',ctx)));
vm.runInContext('actions.sharesignal({dataset:{id:"1"}})',ctx);
const oldShare=new URL(vm.runInContext('lastShare',ctx));
assert.equal(oldShare.searchParams.get('url'),'https://t.me/example_bot?start=p_1');
assert(oldShare.searchParams.get('text').includes('сигнал получен '+vm.runInContext('dateStr(oldSignal)',ctx)));
assert(!oldShare.searchParams.get('text').includes(vm.runInContext('dateStr(liveNow)',ctx)));
vm.runInContext(`S.live.items=[{...datedSignal,state:'alert',label:'Есть сильные сигналы риска',signal_ts:0}]`,ctx);
const aggregateCard=vm.runInContext('liveView()',ctx);
assert(aggregateCard.includes('left:94.00%;top:50.00%'));
assert(!aggregateCard.includes('сигнал получен'));
vm.runInContext('actions.sharesignal({dataset:{id:"1"}})',ctx);
assert.equal(new URL(vm.runInContext('lastShare',ctx)).searchParams.get('text'),
  '📡 Радар: Демо · Есть сильные сигналы риска. Это не гарантия безопасности.');
vm.runInContext(`S.live.items=[{...datedSignal,state:'proof',label:'Свежий пруф выплаты принят',signal_ts:liveNow}]`,ctx);
const proofCard=vm.runInContext('liveView()',ctx);
assert(proofCard.includes('left:62.00%;top:50.00%'));
assert(proofCard.includes('скрин получен только что'));
vm.runInContext('actions.sharesignal({dataset:{id:"1"}})',ctx);
assert(new URL(vm.runInContext('lastShare',ctx)).searchParams.get('text')
  .includes('скрин получен '+vm.runInContext('dateStr(liveNow)',ctx)));
console.log('Live radar ageing, received proof date and shared signal use a consistent timestamp.');


const terms = vm.runInContext(`scanResultHtml({
 risk:{level:'unknown',score:0,reasons:[]}, status_text:'Пока невозможно сделать вывод',
 site:{needs_investment:false},
 terms:{investment:'mixed',investment_label:'Бесплатный старт заявлен; упоминается депозит',
 deposit_evidence:'<b>Депозит 10 USDT</b>',
 high_return:{percent:0.5,hours:6,daily_percent:2,evidence:'<script>0,5% за цикл</script>'}}
},{cached:false})`,ctx);
assert(terms.includes('Бесплатный старт заявлен; упоминается депозит'));
assert(terms.includes('2% в сутки'));
assert(terms.includes('не доказательство скама'));
assert(terms.includes('&lt;script&gt;'));
assert(!terms.includes('<script>'));
assert(!terms.includes('не нужно'));
console.log('Conditional deposits and high-return warnings render without overstating evidence.');
vm.runInContext(`const promoNow=Math.floor(Date.now()/1000);
S.radar={channels:31,items:[{id:2,name:'Проект',short_desc:'Текст',url:'https://t.me/example_bot',chans:2}],promos:[
{code:'CAT2026',service:'t.me/example_bot',context:'<img onerror="evil">',last_ts:promoNow-300,chans:2,source:'https://t.me/demo_channel/7'},
{code:'LATEST',service:'t.me/other_bot',last_ts:promoNow-60,context:'Чужой рекламный текст',source:'https://t.me/foreign_channel/9'},
{code:'LATEST',service:'t.me/other_bot',last_ts:promoNow-120},
{code:'STALE',service:'t.me/old_bot',last_ts:promoNow-8*86400}
]}; S.promoList=S.radar.promos`,ctx);
const promo=vm.runInContext('promosBlock()', ctx);
assert(promo.includes('Искать по названию'));assert(promo.includes('Все свежие промокоды'));assert(promo.includes('CAT2026'));
assert(promo.includes('Активация кодов не проверена'));assert(promo.includes('Копировать'));
assert(promo.indexOf('LATEST')<promo.indexOf('CAT2026'));assert.equal((promo.match(/<code>LATEST<\/code>/g)||[]).length,1);
for(const noise of ['https://t.me/','demo_channel','foreign_channel','Чужой рекламный текст','onerror','каналов','STALE','Одобрить','t.me/example_bot']) assert(!promo.includes(noise), noise);
assert(!source.includes('function radarBlock('));
assert(!source.includes("api('/radar/run'"));
assert(home.includes('Предложить проект'));
vm.runInContext('S.me.is_admin=false',ctx);
assert(vm.runInContext('promosBlock()',ctx).includes('CAT2026'));
assert(vm.runInContext('homeView()',ctx).includes('data-act="openpromos"'));
assert(!vm.runInContext('homeView()',ctx).includes('data-act="addproject"'));
vm.runInContext('S.me.is_admin=true',ctx);
console.log('Recent promo codes are sorted, deduplicated, copyable and never display source posts or channels.');

vm.runInContext(`S.promoQuery='PONSCAT'; S.promoSearch={query:'PONSCAT',checked:2,promos:[{code:'CATNICE',context:'PONSCAT',last_ts:promoNow-10*86400,chans:1,source:'https://t.me/demo_channel/9'}]}`,ctx);
const search=vm.runInContext('promosBlock()',ctx);
assert(search.includes('CATNICE'));assert(!search.includes('CAT2026'));assert(search.includes('value="PONSCAT"'));
assert(search.includes('Результаты поиска за 14 дней'));assert(!search.includes('demo_channel'));assert(!search.includes('проверено совпавших постов'));
assert(vm.runInContext("TABS.filter(([k])=>k!=='deals'||S.dealsEnabled).length",ctx)===4);

assert(!source.includes('/check/quick'));
assert(!source.includes('Быстрая проверка'));
assert(source.includes("await api('/check',{method:'POST',body:{url}})"));
assert(home.includes('<div class="cat-orbit"></div><div class="cat-sweep"></div>'));
for (const state of ['idle','scan','done','unknown','risk','loading','empty']) {
  const mascot=vm.runInContext('radarRabbit('+JSON.stringify(state)+')',ctx);
  assert(mascot.includes('cat-orbit'));assert(mascot.includes('cat-sweep'));
  assert(mascot.includes('rabbit-'+state+'.webp'));
}
const style=fs.readFileSync('webapp/style.css','utf8');
for (const name of ['idle','scan','done','unknown','risk','loading','empty','welcome','blink'])
  assert(style.includes('img[src="/rabbit-'+name+'.webp"]{--rabbit-matte:url("data:image/svg+xml,'));
assert(style.includes('-webkit-mask-image:var(--rabbit-matte)'));
assert(!/img\[src=\"\/rabbit-[a-z]+\.webp\"\]\{clip-path:polygon/.test(style));
console.log('Single full risk check and opaque front-layer mascot in every state.');

assert(home.includes('mosaic-grid'));assert(home.includes('Подробнее о'));assert(home.includes('data-act="tilereviews"'));assert(home.includes('data-act="tilefav"'));assert(!home.includes('<>'));
const entry=fs.readFileSync('webapp/index.html','utf8');
assert(entry.includes('Не копайся'));assert(entry.includes('Отзывы и обсуждения'));assert(entry.includes('Начать'));assert(entry.includes('rabbit-welcome.webp'));
assert(!entry.includes('entry-blink') && !style.includes('@keyframes rabbit-listen'));
assert(entry.includes('class="entry-cat entry-body" src="/rabbit-welcome.webp"'));
assert(entry.includes('class="entry-cat entry-ears" src="/rabbit-welcome.webp"'));
assert(style.includes('.entry-body{-webkit-clip-path:inset(17% 0 0 0)'));
assert(style.includes('clip-path:inset(0 0 82.8% 0);transform-origin:50% 17%'));
assert(style.includes('.entry-ears{display:none;animation:none!important}'));
console.log('Onboarding uses complementary clipped regions, not overlapping full poses.');
console.log('Mosaic cards provide check, discussions and favorites; intro has community copy and start CTA.');

// The onboarding must never block the catalog after an explicit start or a deep link.
function entryHarness({saved=false,reduced=false,query='',force=false}={}) {
  const timers=[],events={},storage=new Map(saved?[['radar-welcome-v3-local','1']]:[]);
  const classList={add(){},remove(){}};
  const scene={hidden:true,style:{setProperty(){}},classList,querySelector:()=>null};
  const start={disabled:false,addEventListener(k,f){events.start=f;},removeEventListener(){}};
  const view={inert:false}, tabs={inert:false}, composer={inert:false};
  const els={'#entry-scene':scene,'#entry-start':start,'#view':view,'#tabs':tabs,'#composer':composer};
  const cx=vm.createContext({window:{localStorage:{getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v)},matchMedia:()=>({matches:reduced})},
    document:{body:{classList},querySelector:s=>els[s]||null,addEventListener(){},removeEventListener(){}},location:{search:query},
    URLSearchParams,URL,console,setTimeout:(fn,ms)=>{timers.push({fn,ms});return timers.length;},clearTimeout(){}});
  vm.runInContext(source+'\nstartEntry('+force+')',cx);return {scene,view,tabs,composer,start,timers,events,storage};
}
let welcome=entryHarness();assert.equal(welcome.scene.hidden,false);assert.equal(welcome.view.inert,true);assert.equal(welcome.timers.length,0);
welcome.events.start();assert.equal(welcome.storage.get('radar-welcome-v3-local'),'1');assert.equal(welcome.timers[0].ms,320);welcome.timers[0].fn();
assert(welcome.scene.hidden);assert.equal(welcome.view.inert,false);
assert(entryHarness({saved:true}).scene.hidden);assert(entryHarness({query:'?p=123'}).scene.hidden);assert(!entryHarness({saved:true,force:true}).scene.hidden);
let noMotion=entryHarness({reduced:true});assert(!noMotion.scene.hidden);noMotion.events.start();assert(noMotion.scene.hidden);
console.log('Welcome: explicit Start, persistence, deep link bypass, replay and reduced motion work.');

const compact=vm.runInContext('catalogFilters(false)',ctx);
assert(compact.includes('Все категории'));assert(compact.includes('Без вложений'));assert(compact.includes('Новые'));
for(const removed of ['Есть пруфы','Есть отзывы о выплатах','Быстрый вывод','Доступно в Украине','По доверию']) assert(!compact.includes(removed));
assert(!entry.includes('rabbit-blink.webp'));
console.log('Compact filters and single-pose ear animation present.');


const gallery=vm.runInContext('listHtml()',ctx);
assert(gallery.includes('data-act="open" data-id="1"'));
assert(gallery.includes('/api/projects/1/art'));
assert(gallery.includes('project-art-img'));
assert(gallery.includes('🎯'));
assert(!entry.includes('id="radar-scene"'));
vm.runInContext("S.items.push({id:2,name:'Second',category:'games',created_at:2}); S.items.push({id:3,name:'Third',category:'banks',created_at:3})",ctx);
const more=vm.runInContext('listHtml()',ctx);
for(const id of [1,2]) {
  assert(more.includes('data-act="open" data-id="'+id+'"'));
  assert(more.includes('/api/projects/'+id+'/art'));
}
assert(!more.includes('🏦'));assert(vm.runInContext('catalogTabs()',ctx).includes('Банки'));
vm.runInContext("S.catalogKind='banks'",ctx);assert(vm.runInContext('listHtml()',ctx).includes('🏦'));
vm.runInContext("S.catalogKind='projects'",ctx);
assert(more.includes('🕹️'));
console.log('All actual projects form the actionable gallery; public artwork and category fallback render.');
vm.runInContext(`S.authorProjects=[{id:99,name:'Не гадай',category:'author',short_desc:'Бот с предсказаниями',url:'https://t.me/negadaibot'}];S.me.is_admin=true`,ctx);
const adminHome=vm.runInContext('homeView()',ctx);
assert(adminHome.includes('adminmenu'));assert(!adminHome.includes('Добавить проект'));assert(!adminHome.includes('Архив'));
assert(!adminHome.includes('Мои проекты'));assert(!adminHome.includes('От автора Radarapps'));assert(!adminHome.includes('Не гадай'));
assert(!vm.runInContext('listHtml()',ctx).includes('Не гадай'));
assert(adminHome.includes('data-act="suggestproject"'));assert(adminHome.includes('class="btn catalog-propose block"'));assert(adminHome.includes('data-key="crypto_cards"'));assert(adminHome.indexOf('catalog-propose')<adminHome.indexOf('id="q"'));
assert(vm.runInContext('CATALOG_GROUPS.length',ctx)===6);
vm.runInContext("S.items.push({id:4,name:'Card',category:'crypto_cards',created_at:4},{id:5,name:'Traffic',category:'traffic',created_at:5},{id:6,name:'Mining',category:'mining',created_at:6});S.catalogKind='crypto_cards'",ctx);
assert.deepEqual(Array.from(vm.runInContext('filtered().map(p=>p.id)',ctx)),[4]);
assert(!vm.runInContext('catalogFilters(false)',ctx).includes('Без вложений'));assert(!vm.runInContext('listHtml()',ctx).includes('Выплаты не подтверждены'));
vm.runInContext("S.catalogKind='projects';S.cat='passive'",ctx);
assert.deepEqual(Array.from(vm.runInContext('filtered().map(p=>p.id)',ctx)),[6,5]);
vm.runInContext("S.cat='all';S.profile={votes:0,verdicts:0,comments:0,proofs:0,my_projects:[]}",ctx);
assert(vm.runInContext('profileView()',ctx).includes('adminmanagement'));assert(vm.runInContext('profileView()',ctx).includes('adminusers'));
const projectActions=vm.runInContext('adminCardActions(S.items[0])',ctx);assert(projectActions.includes('adminhide'));assert(projectActions.includes('admindelete'));
const users=vm.runInContext("adminUsersHtml({total:51,matched:51,items:[{id:20,first_name:'<script>',username:'demo',created_at:1000}],offset:0,has_more:true},'')",ctx);
assert(users.includes('Всего: 51'));assert(users.includes('@demo'));assert(users.includes('&lt;script&gt;'));assert(!users.includes('<script>'));assert(users.includes('Далее'));

const sos=vm.runInContext('sosHtml()',ctx);
assert(sos.includes('TXID'));assert(sos.includes('своей страны'));assert(sos.includes('гарантированный возврат'));assert(!sos.includes('gov.ua'));assert.equal((sos.match(/<li>/g)||[]).length,6);

vm.runInContext('S.me.is_admin=false',ctx);
const publicHome=vm.runInContext('homeView()',ctx);
assert(!publicHome.includes('adminmenu'));assert(!publicHome.includes('adminarchive'));assert(!publicHome.includes('Не гадай'));assert(publicHome.includes('Предложить проект'));assert(!vm.runInContext('profileView()',ctx).includes('adminmanagement'));assert(!vm.runInContext('profileView()',ctx).includes('adminusers'));assert.equal(vm.runInContext('adminCardActions(S.items[0])',ctx),'');
for (const state of ['scan','done','unknown','risk','loading','empty','idle']) {
  assert(fs.existsSync('webapp/rabbit-'+state+'.webp'));assert(vm.runInContext('radarRabbit("'+state+'")',ctx).includes('/rabbit-'+state+'.webp'));
}
assert(new Set(['scan','done','unknown','risk','loading','empty'].map(s=>fs.readFileSync('webapp/rabbit-'+s+'.webp').toString('base64'))).size===6);
console.log('Author area is separated and admin controls are hidden for regular users; distinct mascot images exist.');
vm.runInContext(`S.communityChats=[{id:101,name:'Игровой чат',category:'community',short_desc:'Обсуждение игр',url:'https://t.me/example_chat'}];S.me.is_admin=true`,ctx);
const withChats=vm.runInContext('homeView()',ctx);
assert(withChats.includes('Полезные чаты'));assert(withChats.includes('Игровой чат'));assert(withChats.includes('Вступить'));assert(withChats.includes('data-act="addchat"'));assert(!withChats.includes('Подобрать по интересам'));
assert(!vm.runInContext('listHtml()',ctx).includes('Игровой чат'));
vm.runInContext('S.me.is_admin=false',ctx);assert(!vm.runInContext('homeView()',ctx).includes('data-act="addchat"'));
console.log('Public chat section is separate, admin adds chats, earnings list stays focused.');

// Steel-blue brand accent throughout shared controls and radar layers.
assert(style.includes('--accent:#87B5D6'));
assert(style.includes('--accent-rgb:135,181,214'));
assert(!/#c6f500|#a9d300|#c[89]f26b|184,255,60/i.test(style));
assert(entry.includes('style.css?v=52'));assert(entry.includes('app.js?v=58'));
assert(style.includes('--bad:#ff6b5e'));
assert(style.includes('.cat-radar:not(.rabbit-risk) img{filter:hue-rotate(128deg) saturate(.58)}'));
console.log('Steel-blue brand palette, refreshed CSS cache and independent risk colors.');

// One editable field per condition; author notes do not pretend to be community payout proof.
const facts=vm.runInContext(`editorFactsHtml({editor_facts:{how:'<script>',min_out:'5 USDT',invest:'none'}})`,ctx);
for(const key of ['payouts','min_out','invest','history','pay_speed','countries','how','checked'])assert(facts.includes('id="fact_'+key+'"'));
assert(facts.includes('&lt;script&gt;'));assert(!facts.includes('<script>'));assert(facts.includes('value="5 USDT"'));
const passport=vm.runInContext(`passportHtml({paid:0,proofs:0,unpaid:0,scam:0,min_out:'5 USDT',invest:'none',editor_facts:{payouts:'Вывела 10 USDT',history:'С мая',how:'Выполнить задания',countries:'Украина и Польша',invest:'none'},checked:'Вывод проверен'})`,ctx);
for(const label of ['Выплаты не подтверждены','Вывела 10 USDT','5 USDT','С мая','Выполнить задания','Украина и Польша','Вывод проверен','по данным автора'])assert(passport.includes(label),label);
assert(vm.runInContext(`investmentLabel({editor_facts:{invest:'none'},terms:{investment:'deposit'}})`,ctx).includes('источники указывают на вложения'));
console.log('Manual fields are escaped and remain distinct from proof and risk signals.');
