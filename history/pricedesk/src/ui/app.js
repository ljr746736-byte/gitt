"use strict";
const el = id => document.getElementById(id);
const demo = {name:"海南骑楼冰箱贴",goal:"profit",buy:"9",pack:"1",ship:"2",fee:"0",a:"19",b:"29",comps:"25，28，32",baseQty:"5",v0:"100",n0:"10",v1:"8",n1:"0",comparable:true};
const fields = Object.keys(demo);
let review = false, configured = false, active = 0, serial = 0, current = null;
let provider="local", chosenModel="qwen3.5:4b";
function notice(){return provider==="local" ? "本机 Ollama · "+chosenModel+"。点击后由这台电脑生成解读。" : "OpenAI · "+chosenModel+"。点击后将本次商品名称、测算结果及销售汇总发送给 OpenAI。";}
function read() { return Object.fromEntries(fields.map(k=>[k,k==="comparable"?el(k).checked:el(k).value])); }
function fill(data) { for (const k of fields) { if(k==="comparable") el(k).checked=data[k]===true; else el(k).value=data[k]??demo[k]; } }
function status(msg){el("saveStatus").textContent=msg;}
function row(label, values) {
  const tr=document.createElement("tr");
  for (const v of [label,...values]){const td=document.createElement("td");td.textContent=v;tr.append(td);}
  el("metrics").append(tr);
}
function render(){
  active=0; el("answer").textContent=notice();el("explain").disabled=false;
  el("initial").setAttribute("aria-pressed",String(!review));el("review").setAttribute("aria-pressed",String(review));
  el("reviewInputs").hidden=!review;el("kicker").textContent=review?"调价建议":"首发试价建议";
  try{current=Pricing.compare(read(),review);}
  catch(e){current=null;el("decision").textContent="请补全数据";el("reason").textContent=e.message;el("follow").hidden=true;el("numbers").hidden=true;el("explain").disabled=true;return;}
  const r=current;el("follow").hidden=false;el("numbers").hidden=false;
  el("decision").textContent=r.title;el("reason").textContent=r.reason;el("follow").textContent=r.next;
  el("headA").textContent="A · "+Pricing.yuan(r.prices[0])+" 元";el("headB").textContent="B · "+Pricing.yuan(r.prices[1])+" 元";
  el("metrics").replaceChildren();row("单件贡献",r.amounts.map(c=>Pricing.yuan(c)+" 元"));
  if(r.rows.length){row("访客 / 成交",r.rows.map(x=>x.visits+" / "+x.units));row("成交率",r.rows.map(x=>x.conversion===null?"—":(x.conversion*100).toFixed(1)+"%"));row("每百位访客贡献",r.rows.map(x=>x.per100===null?"—":Pricing.yuan(x.per100)+" 元"));}
  el("equivalent").textContent=r.needed===null?"存在单件贡献为零或负数的方案，无法进行正收益等额比较。":
    "按 "+Pricing.yuan(r.prices[1])+" 元卖 "+r.baseQty+" 件，贡献 "+Pricing.yuan(r.amounts[1]*r.baseQty)+" 元。按 "+Pricing.yuan(r.prices[0])+" 元卖，至少要 "+r.needed+" 件才能达到。";
}
for(const k of fields)el(k).addEventListener("input",()=>{status("有未保存的修改");render();});
for(const [id,flag] of [["initial",false],["review",true]])el(id).onclick=()=>{review=flag;render();};
el("save").onclick=async()=>{try{if(!current)throw Error("请先修正输入，再保存。");await saveProduct(JSON.stringify({data:read(),review}));el("source").textContent="当前商品已保存到这台电脑。";status("已保存");}catch(e){status(String(e.message??e));}};
function updateProvider(){
  const local=el("provider").value==="local";el("keyLabel").hidden=local;
  el("model").value=el("provider").value===provider?chosenModel:local?"qwen3.5:4b":"gpt-4.1-mini";
  el("keyStatus").textContent=local?"使用已经下载到本机的模型。请先打开 Ollama。":"如已配置密钥可留空，也可使用环境变量 OPENAI_API_KEY。";
}
el("provider").onchange=updateProvider;
function openSettings(){el("key").value="";el("provider").value=provider;updateProvider();el("config").showModal();}
el("settings").onclick=openSettings;el("cancel").onclick=()=>el("config").close();
el("config").addEventListener("close",()=>{el("key").value="";});
el("apply").onclick=async()=>{try{const s=await configureAI(el("provider").value,el("key").value.trim(),el("model").value.trim());configured=s.configured;provider=s.provider;chosenModel=s.model;el("config").close();render();}catch(e){el("keyStatus").textContent=String(e.message??e);}};
window.receiveAdvice=(id,ok,result)=>{if(id!==active)return;active=0;el("explain").disabled=false;el("answer").textContent=(ok?"":"本次解读未完成。")+result;};
el("explain").onclick=async()=>{
  if(!current)return;if(!configured){openSettings();return;}
  const id=++serial;active=id;el("explain").disabled=true;el("answer").textContent="正在根据本次数字生成解读…";
  const r=current;const summary={商品:r.product,模式:r.mode,目标:r.goal,候选售价_元:r.prices.map(c=>c/100),单件贡献_元:r.amounts.map(c=>c/100),可比商品标价中位数_元:r.median===null?null:r.median/100,竞品样本数:r.compCount,本地建议:r.title,依据:r.reason,验证方法:r.next,等额比较:el("equivalent").textContent};
  if(review){summary.观察条件可比=r.comparable;summary.销售记录=r.rows.map((x,i)=>({售价_元:r.prices[i]/100,访客:x.visits,成交件数:x.units,每百位访客贡献_元:x.per100===null?null:Number((x.per100/100).toFixed(2))}));}
  try{await startAdvice(id,JSON.stringify(summary));}catch(e){window.receiveAdvice(id,false,String(e.message??e));}
};
for(const event of ["drop","dragover"])window.addEventListener(event,e=>e.preventDefault());
(async()=>{
  fill(demo);render();
  try{const s=await loadWorkspace();configured=s.configured;provider=s.provider;chosenModel=s.model;render();
    if(s.product){const saved=JSON.parse(s.product);fill({...demo,...saved.data});review=!!saved.review;render();el("source").textContent="已载入上次保存在本机的商品。";}
  }catch(e){status("载入失败："+String(e.message??e));}
})();
