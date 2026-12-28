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
assert(home.includes('ЖИВОЙ РАДАР'));assert(home.includes('Демо'));assert(home.includes('Проекты для заработка'));assert(home.includes('id="q"'));assert(home.includes('Выплаты не подтверждены'));assert(!home.includes('Мин. вывод: не указан'));assert(home.includes('Без вложений'));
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
assert(quick.includes('Есть тревожные признаки'));assert(quick.includes('cat-alert'));assert(quick.includes('scout-cat.webp'));assert(!quick.includes('<script>'));assert(quick.includes('не гарантия безопасности'));
assert(vm.runInContext('radarCat("scan")',ctx).includes('cat-sweep'));
console.log('Catalog first, four tabs, quick results and mascot states render.');

assert(home.includes('mosaic-grid'));assert(home.includes('data-act="tilecheck"'));assert(home.includes('data-act="tilereviews"'));assert(home.includes('data-act="tilefav"'));assert(!home.includes('<>'));
const entry=fs.readFileSync('webapp/index.html','utf8');
assert(entry.includes('Не копайся'));assert(entry.includes('Отзывы и обсуждения'));assert(entry.includes('Начать'));assert(entry.includes('scout-cat.webp'));
console.log('Mosaic cards provide check, discussions and favorites; intro has community copy and start CTA.');

// The onboarding must never block the catalog after an explicit start or a deep link.
function entryHarness({saved=false,reduced=false,query='',force=false}={}) {
  const timers=[],events={},storage=new Map(saved?[['radar-welcome-v2-local','1']]:[]);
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
welcome.events.start();assert.equal(welcome.storage.get('radar-welcome-v2-local'),'1');assert.equal(welcome.timers[0].ms,900);welcome.timers[0].fn();
assert(welcome.scene.hidden);assert.equal(welcome.view.inert,false);
assert(entryHarness({saved:true}).scene.hidden);assert(entryHarness({query:'?p=123'}).scene.hidden);assert(!entryHarness({saved:true,force:true}).scene.hidden);
let noMotion=entryHarness({reduced:true});assert(!noMotion.scene.hidden);noMotion.events.start();assert(noMotion.scene.hidden);
console.log('Welcome: explicit Start, persistence, deep link bypass, replay and reduced motion work.');

const compact=vm.runInContext('catalogFilters(false)',ctx);
assert(compact.includes('Все категории'));assert(compact.includes('Без вложений'));assert(compact.includes('Новые'));
for(const removed of ['Есть пруфы','Есть отзывы о выплатах','Быстрый вывод','Доступно в Украине','По доверию']) assert(!compact.includes(removed));
assert(entry.includes('scout-blink.webp'));assert(fs.existsSync('webapp/scout-blink.webp'));
console.log('Compact filters and real blink asset present.');

const coords={};let attached=false;
const flightNode={style:{setProperty(k,v){coords[k]=v;}},setAttribute(){},appendChild(){},className:''};
const sourceImage={complete:true,naturalWidth:760,naturalHeight:950,getBoundingClientRect:()=>({left:20,top:260,width:350,height:400}),cloneNode:()=>({})};
const targetImage={getBoundingClientRect:()=>({left:270,top:18,width:94,height:118})};
const flightCtx=vm.createContext({window:{innerWidth:390,innerHeight:750},document:{body:{appendChild(el){attached=el===flightNode;}},createElement:()=>flightNode,querySelector:()=>null,addEventListener(){}},location:{search:''},URLSearchParams,URL,console,setTimeout,clearTimeout,sourceImage,targetImage});
vm.runInContext(source,flightCtx);
assert(vm.runInContext('entryFlight({querySelector:()=>sourceImage},targetImage)',flightCtx));
assert(attached);assert.equal(flightNode.style.width,'320px');
assert(Math.abs(parseFloat(coords['--flight-ts'])-94/320)<.001);
assert.equal(coords['--flight-cs'],'0.475');
console.log('Scout transition uses actual image geometry, center and header coordinates.');

const deck=vm.runInContext('radarDeckHtml(S.items)',ctx);
assert(deck.includes('radar-flying-card'));assert(deck.includes('data-project="1"'));assert(deck.includes('Демо'));assert(entry.includes('id="radar-scene"'));assert(entry.includes('Радар проектов'));
console.log('Distinct radar stage renders actual projects, no invented names.');
