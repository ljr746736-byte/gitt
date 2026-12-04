'use strict';
const assert=require('node:assert/strict');
const {test}=require('node:test');
const R=require('./model.js');
const base=()=>R.examples()[0];
const inspect=p=>R.inspect(p,'2026-12-04');
test('三件演练商品各有两条可比报价，样例日期固定',()=>{
  assert.deepEqual(R.examples().map(p=>R.inspect(p,'2027-01-11').rec),[6900,8900,13900]);
  assert.deepEqual(inspect(base()).valid,[6900,7500]);
});
test('相似款、缺款号、条件价、过期、重复、运费未知、模拟隔离',()=>{
  const p=base(),q=p.quotes[0];
  const bad=[
    [{spec:'不同克重'},'相似款'],[{style:''},'待核验'],[{condition:'仅会员可用'},'有条件'],
    [{day:'2026-07-01'},'日期不符'],[{day:'2026-12-05'},'日期不符'],[{shipping:null},'运费待核'],[{sim:false},'数据隔离']
  ];
  for(const [fields,label] of bad){const r=inspect({...p,quotes:[{...q,...fields}]});assert.equal(r.rec,null);assert.equal(r.quotes[0].label,label);}
  const r=inspect({...p,quotes:[q,{...q,day:'2026-12-03',price:3900}]});
  assert.deepEqual(r.valid,[6900]);assert.equal(r.quotes[1].label,'重复报价');
});
test('成本、最低贡献、费率和运费影响结果',()=>{
  const p=base();assert.equal(R.floor(p),4000);assert.equal(R.unit(6900,p),3900);
  assert.equal(Math.ceil(5*R.unit(6900,p)/R.unit(5900,p)),7);
  assert.deepEqual(inspect({...p,quotes:[{...p.quotes[0],shipping:600}]}).valid,[7500]);
  assert.equal(inspect({...p,min:4000}).rec,7500);
  assert.equal(inspect({...p,min:5500}).rec,null);
  assert.equal(R.floor({...p,fee:500}),4211);
  assert.equal(R.unit(6900,{...p,fee:500}),3555);
});
test('真实商品不混用演练报价；没有报价不自动推荐',()=>{
  assert.equal(inspect({...base(),sim:false}).rec,null);
  assert.equal(inspect({...base(),quotes:[]}).rec,null);
});
test('缺货与客流不足优先；可比后才对照',()=>{
  const s={date:'2026-12-01',stock:'全程有货',visits:50,margin:3900,sold:1,matched:true,basis:'a',price:6900};
  assert.match(R.signal([{...s,stock:'缺货'}]),/先补货/);
  assert.match(R.signal([{...s,sold:0}]),/客流/);
  const a=[s,{...s,date:'2026-12-02'}, {...s,price:5900,margin:5800},{...s,price:5900,margin:5800,date:'2026-12-02'}];
  assert.match(R.signal(a),/¥59 档每百访客留下 ¥116/);
  assert.doesNotMatch(R.signal(a.map((r,i)=>({...r,matched:i<2}))),/¥116/);
});
test('队友 CSV 导入能改变首试价；重复或缺少核验时不混入',()=>{
  const C=require('./csv.js'),fs=require('node:fs'),file=require('node:path').join(__dirname,'example-quotes.csv');
  const csv=fs.readFileSync(file,'utf8'),p=base(),batch=C.importFor(p,csv);
  assert.equal(batch.added.length,1);p.quotes.push(...batch.added);assert.equal(inspect(p).rec,6500);
  assert.equal(C.importFor(p,csv).added.length,0);assert.equal(C.importFor({...p,sim:false},csv).added.length,0);
  const noStyle=C.importFor(base(),csv.replace(',NW-T24,true,',',,true,'));
  assert.equal(inspect({...p,quotes:noStyle.added}).rec,null);
  assert.deepEqual(C.rows('a,b\n"x,y","a""b"'),[['a','b'],['x,y','a"b']]);
});
