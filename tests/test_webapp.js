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
assert(home.includes('ЖИВОЙ РАДАР'));assert(home.includes('Демо'));assert(home.includes('SCAM'));assert(home.includes('Без принятых пруфов'));
const live=vm.runInContext('liveView()',ctx);
assert(live.includes('signalpoint alert'));assert(live.includes('Отчёт')===false);assert(live.includes('Новые жалобы'));assert(live.includes('&lt;script&gt;'));assert(!live.includes('<script>alert(1)</script>'));
console.log('Home and live radar templates render, and escape untrusted notes.');
