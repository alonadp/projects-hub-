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
const home=vm.runInContext('homeView()',ctx);
assert(home.includes('ЖИВОЙ РАДАР'));assert(home.includes('Демо'));assert(home.includes('Проекты для заработка'));assert(home.includes('id="q"'));assert(home.includes('Выплаты не подтверждены'));assert(home.includes('Мин. вывод'));assert(home.includes('Без вложений'));
const live=vm.runInContext('liveView()',ctx);
assert(live.includes('signalpoint alert'));assert(live.includes('Отчёт')===false);assert(live.includes('Новые жалобы'));assert(live.includes('&lt;script&gt;'));assert(!live.includes('<script>alert(1)</script>'));
console.log('Home and live radar templates render, and escape untrusted notes.');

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
vm.runInContext(`S.radar={channels:31,items:[{id:2,name:'Проект',short_desc:'Текст',url:'https://t.me/example_bot',chans:2}],promos:[{code:'CAT2026',service:'t.me/example_bot',context:'<img onerror="evil">',last_ts:1700000000,chans:2,source:'https://t.me/demo_channel/7'}]}; S.radarTab='promos'`,ctx);
const promo=vm.runInContext('radarBlock()', ctx);
assert(promo.includes('Искать по названию'));assert(promo.includes('Все свежие промокоды'));assert(promo.includes('CAT2026'));
assert(promo.includes('https://t.me/demo_channel/7'));assert(promo.includes('Код · не проверен'));
assert(!promo.includes('Одобрить'));assert(promo.includes('&lt;img onerror='));
const projects=vm.runInContext("S.radarTab='projects'; radarBlock()",ctx);
assert(projects.includes('Одобрить'));assert(!projects.includes('CAT2026'));
console.log('Radar shows projects and promo codes in separate tabs with source and copy action.');

vm.runInContext(`S.radarTab='promos'; S.promoQuery='PONSCAT'; S.promoSearch={query:'PONSCAT',checked:2,promos:[{code:'CATNICE',context:'PONSCAT',last_ts:1700000000,chans:1,source:'https://t.me/demo_channel/9'}]}`,ctx);
const search=vm.runInContext('radarBlock()',ctx);
assert(search.includes('CATNICE'));assert(!search.includes('CAT2026'));assert(search.includes('value="PONSCAT"'));
assert(vm.runInContext("TABS.filter(([k])=>k!=='deals'||S.dealsEnabled).length",ctx)===4);

const quick=vm.runInContext(`quickResultHtml({key:'t.me/demo_bot',status:'warning',warnings:['<script>x</script>'],facts:['Данные'],sources:[]},'t.me/demo_bot')`,ctx);
assert(quick.includes('Есть тревожные признаки'));assert(quick.includes('cat-alert'));assert(quick.includes('radar-cat.png'));assert(!quick.includes('<script>'));assert(quick.includes('не гарантия безопасности'));
assert(vm.runInContext('radarCat("scan")',ctx).includes('cat-sweep'));
console.log('Catalog first, four tabs, quick results and mascot states render.');
