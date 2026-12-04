(() => {
  'use strict';
  const {money,day,unit,floor,examples,inspect,signal}=Retail;
  const $=id=>document.getElementById(id);
  const safe=s=>String(s??'').replace(/[&<>"']/g,k=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[k]));
  const uid=()=>globalThis.crypto?.randomUUID?.()||Date.now().toString(36)+Math.random().toString(36).slice(2);
  const key='pricepilot.garment.v2';
  const fresh=()=>({items:examples(),trials:[],sales:[]});
  let mem=false,db=fresh(),active='tee',view='desk',editMode='',activeTrial='',generation=0;
  function read(){
    if(mem)return;
    try{const raw=localStorage.getItem(key);if(raw){const saved=JSON.parse(raw);if(!saved.items?.length||!Array.isArray(saved.sales)||!Array.isArray(saved.trials))throw Error();db=saved;}}
    catch{mem=true;warn('当前浏览器无法读取本机记录。本次可继续演示，请在关闭前导出。');}
  }
  function warn(t){$('warning').hidden=false;$('warning').textContent=t;}
  async function commit(fn){
    const apply=()=>{read();const result=fn();if(!mem)try{localStorage.setItem(key,JSON.stringify(db));}catch{mem=true;warn('本机保存失败，当前记录可在关闭前导出。');}return result;};
    return navigator.locks&&!mem?navigator.locks.request(key,apply):apply();
  }
  const item=()=>db.items.find(x=>x.id===active)||db.items[0];
  const fmtDay=()=>day();
  const info=()=>inspect(item(),fmtDay());
  function go(v){view=v;for(const t of ['desk','ledger'])$(t).hidden=v!==t;
    document.querySelectorAll('[data-view]').forEach(b=>{if(b.dataset.view===v)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current');});
    if(v==='ledger')renderLedger();else renderDesk(false);window.scrollTo(0,0);}
  function quoteLine(q){
    const link=/^https?:\/\//i.test(q.url)?' · <a href="'+safe(q.url)+'" target="_blank" rel="noopener noreferrer">原始出处</a>':'';
    const price=q.total===null?q.price:q.total;
    return '<div class="eRow"><div><b>'+safe(q.source)+'</b><span class="pill '+(q.ok?'pass':'skip')+'">'+safe(q.label)+'</span></div><strong>'+money(price)+'</strong><small>'+safe(q.reason)+' · '+safe(q.day)+link+'</small></div>';
  }
  function renderDesk(reset){
    generation++;const p=item(),a=info();$('importStatus').textContent='';
    $('items').innerHTML=db.items.map(x=>'<button type="button" data-item="'+safe(x.id)+'" aria-pressed="'+(x.id===p.id)+'">'+(x.photo?'<img alt="" src="'+PHOTOS[x.photo]+'">':'<i></i>')+safe(x.name)+'</button>').join('');
    $('productPhoto').innerHTML=p.photo?'<img src="'+PHOTOS[p.photo]+'" alt="'+safe(p.name)+'，商品示意摄影">':'<div class="initial">'+safe(p.name.slice(0,2))+'</div>';
    $('category').textContent=p.category+' · '+(p.brand||'品牌待填');$('productName').textContent=p.name;
    $('productSpecs').textContent=[p.style,p.spec].filter(Boolean).join(' · ')||'规格待补';
    $('sampleBadge').textContent=p.sim?'模拟门店 · 商品示意图':'本店手工录入';
    $('costValue').textContent=money(p.cost);$('extraValue').textContent=money(p.extra);
    $('status').textContent=a.rec?'待店主确认':'待补依据';
    $('price').textContent=a.rec?money(a.rec):'暂缓推荐';
    $('marginValue').textContent=a.rec?money(unit(a.rec,p)):'—';
    const band=a.valid.length?money(a.valid[0])+(a.valid.at(-1)===a.valid[0]?'':'–'+money(a.valid.at(-1))):'暂无';
    $('rationale').textContent=a.rec?'可比挂牌 '+band+'。先试满足本店底线的最低同款报价，成交意愿留待试卖验证。':a.valid.length?'同款挂牌均低于本店设定的底价。请复核成本，或由店主自定试卖价。':'缺少可用同款报价。录入一条已核对的报价，或由店主自定试卖价。';
    $('demoQuote').hidden=p.id!=='tee'||!p.sim||!QuoteCSV.importFor(p,SAMPLE_CSV).added.length;
    $('pick').textContent=a.rec?'确认试卖价':'手动设定试卖价';
    $('quoteCount').textContent=a.quotes.length+' 条报价中，'+a.valid.length+' 条可直接比较 · 本店底价 '+money(a.min);
    $('quoteList').innerHTML=a.quotes.length?a.quotes.map(quoteLine).join(''):'<p class="pending">先录入一条能核对品牌、款号及规格的报价。</p>';
    $('asOf').textContent=(p.sim?'按样例观察日 '+p.sampleDate:'按今天 '+fmtDay())+' 核对报价。挂牌价只表示卖家的要价。';
    if(reset||!$('compare').value){$('compare').value=a.rec?(Math.max(1,a.rec-1000)/100).toFixed(2):'';$('anchorQty').value=5;}
    $('counter').textContent=counterText();
    $('aiReply').textContent='';$('aiMode').textContent='离线可用。启动包内的本机 AI 服务后，可用 Ollama 理解提问。';
  }
  function counterText(){
    const p=item(),a=info(),alt=Math.round($('compare').valueAsNumber*100),qty=$('anchorQty').valueAsNumber;
    if(!a.rec)return '有参考试卖价后，可换算另一售价需要卖出多少件。';
    if(!Number.isSafeInteger(alt)||alt<=0||alt>10000000||!Number.isInteger(qty)||qty<1||qty>100000)return '请填写有效售价和正整数销量。';
    if(alt<a.min||unit(alt,p)<=0)return '备选价低于本店底线或没有正的单件贡献。先调整成本或试价。';
    const goal=unit(a.rec,p)*qty, required=Math.ceil(goal/unit(alt,p));
    return '假设 '+money(a.rec)+' 卖 '+qty+' 件留下 '+money(goal)+'，换成 '+money(alt)+' 至少要卖 '+required+' 件才能追平。';
  }
  function facts(){
    const a=info(),p=item(),q=[...a.quotes].sort((l,r)=>(l.total??l.price)-(r.total??r.price))[0];
    return {quote:!q?'还没有报价。请填写来源、日期和款号。':'最低一条是 '+q.source+' 的 '+money(q.total??q.price)+'。'+q.reason+(q.ok?' 已列入同款参考。':' 已排除。'),
      price:$('rationale').textContent,cost:'每件进货 '+money(p.cost)+'，另付 '+money(p.extra)+'，费率 '+p.fee/100+'%，目标每件至少留下 '+money(p.min)+'，所以本店底价为 '+money(a.min)+'。',
      gap:counterText(),next:signal(db.sales.filter(e=>e.product===p.id))};
  }
  function localIntent(q){if(/低价|最低|同款|挂牌|报价|跟价|便宜/.test(q))return 'quote';if(/降|多卖|追平|换价/.test(q))return 'gap';if(/成本|毛利|底价|进货/.test(q))return 'cost';if(/销量|访客|下一步|成交|缺货|没卖/.test(q))return 'next';return 'price';}
  async function answer(q){
    const ticket=++generation;const data=facts();let intent=localIntent(q),mode='本机规则答复';
    $('aiReply').textContent=data[intent];$('aiMode').textContent=mode;
    if(location.protocol==='http:' && location.hostname==='127.0.0.1' && location.port==='8767'){
      $('aiMode').textContent='正在询问本机模型…';
      try{const resp=await fetch('/api/intent',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question:q}),signal:AbortSignal.timeout(25000)});
        const ans=await resp.json();if(!resp.ok||!Object.hasOwn(data,ans.intent))throw Error();
        intent=ans.intent;mode='本机 Ollama 理解提问 · 金额来自已核对的计算';}
      catch{mode='本机模型未响应，已使用离线规则答复。';}
      if(ticket===generation){$('aiReply').textContent=data[intent];$('aiMode').textContent=mode;}
    }
  }
  function input(id,label,v='',type='text',opts='required maxlength="100"'){
    return '<label>'+label+'<input id="d_'+id+'" type="'+type+'" value="'+safe(v)+'" '+opts+'></label>';
  }
  const currency=(id,label,v)=>input(id,label,v,'number','required min="0" max="100000" step=".01"');
  const val=id=>$('d_'+id).value.trim(),cents=id=>Math.round(Number(val(id))*100);
  function open(mode){
    const p=item(),a=info();editMode=mode;$('dialogMsg').textContent='';let body,title;
    if(mode==='new'||mode==='edit'){
      const x=mode==='new'?{}:p;title=mode==='new'?'录入自己的商品':'编辑商品与成本';
      body=input('name','商品名称',x.name)+input('category','品类',x.category)+
        '<div class="fieldrow">'+input('brand','品牌（未知可留空）',x.brand,'text','maxlength="80"')+input('style','款号（未知可留空）',x.style,'text','maxlength="80"')+'</div>'+
        input('spec','关键规格 · 颜色 / 尺码 / 材质或克重',x.spec)+
        '<div class="fieldrow">'+currency('cost','每件进货成本（元）',x.cost==null?'':x.cost/100)+currency('extra','包装及运费 / 件（元）',(x.extra||0)/100)+'</div><div class="fieldrow">'+
        input('fee','渠道费率（%）',(x.fee||0)/100,'number','required min="0" max="99.99" step=".01"')+currency('min','每件最低贡献（元）',(x.min||0)/100)+'</div>';
    }else if(mode==='quote'){
      title='录入一条报价';body=input('source','报价出处（平台、店名或价签）')+input('url','原始网页地址（线下价签可留空）','','url','maxlength="500"')+
        '<div class="fieldrow">'+input('brand','报价上的品牌','','text','maxlength="80"')+input('style','报价上的款号','','text','maxlength="80"')+'</div>'+
        input('spec','报价上的颜色 / 尺码 / 材质','','text','maxlength="100"')+'<div class="fieldrow">'+currency('price','标价（元）','')+
        input('shipping','运费（元，未知留空）','','number','min="0" max="100000" step=".01"')+'</div>'+input('date','观察日期',p.sim?p.sampleDate:fmtDay(),'date','required max="'+(p.sim?p.sampleDate:fmtDay())+'"')+
        '<label>适用条件<select id="d_condition"><option>普通售价</option><option>仅会员可用</option><option>限时优惠</option><option>满额减免</option><option>条件未核实</option></select></label><label class="check"><input type="checkbox" id="d_checked">我已对照原始商品或价签核对这些字段</label>';
    }else{
      title='确认本次试卖价';body='<p>'+safe(p.name)+' · 本店底价 '+money(a.min)+'</p>'+currency('price','店主决定试卖的售价（元）',a.rec?a.rec/100:'')+
        '<p class="footnote">确认后在本机登记一份试卖方案，收摊后可回填经营结果。</p>';
    }
    $('dialogTitle').textContent=title;$('dialogFields').innerHTML=body;$('save').textContent=mode==='trial'?'确认并登记':'保存';$('dialog').showModal();
  }
  $('dialogForm').onsubmit=async e=>{
    e.preventDefault();const p=item(),pid=p.id,mode=editMode;
    try{
      if(mode==='new'||mode==='edit'){
        const ext={name:val('name'),category:val('category'),brand:val('brand'),style:val('style'),spec:val('spec'),cost:cents('cost'),extra:cents('extra'),min:cents('min'),fee:cents('fee')};
        if(!ext.name||!ext.category||!ext.spec)throw Error('请填写商品名称、品类和关键规格。');
        const id=mode==='new'?uid():pid;
        await commit(()=>{if(mode==='new')db.items.push({...ext,id,photo:null,sim:false,quotes:[]});else Object.assign(db.items.find(x=>x.id===id),ext);});active=id;
      }else if(mode==='quote'){
        const url=val('url');if(url&&!/^https?:\/\//i.test(url))throw Error('网页地址须使用 http 或 https。');
        if(!val('source')||cents('price')<=0)throw Error('请填写出处及大于零的标价。');
        const q={id:uid(),brand:val('brand'),style:val('style'),spec:val('spec'),url,day:val('date'),source:val('source'),condition:val('condition'),price:cents('price'),shipping:val('shipping')===''?null:cents('shipping'),checked:$('d_checked').checked,sim:p.sim};
        await commit(()=>db.items.find(x=>x.id===pid).quotes.unshift(q));
      }else{
        const amount=cents('price');if(amount<floor(p)||amount<=0)throw Error('售价必须大于零并覆盖本店底价 '+money(floor(p))+'。');
        const trial={id:uid(),product:pid,name:p.name,sim:p.sim,date:fmtDay(),price:amount,unitCost:p.cost+p.extra,fee:p.fee,min:p.min,spec:p.spec,brand:p.brand,style:p.style,quoteSnapshot:info().quotes};
        activeTrial=await commit(()=>{const old=db.trials.find(t=>t.product===pid&&t.price===amount&&t.date===trial.date&&t.unitCost===trial.unitCost&&t.fee===trial.fee&&t.spec===trial.spec&&t.brand===trial.brand&&t.style===trial.style&&t.min===trial.min&&JSON.stringify(t.quoteSnapshot)===JSON.stringify(trial.quoteSnapshot));if(old)return old.id;db.trials.push(trial);return trial.id;});
      }
      $('dialog').close();if(mode==='trial'){go('ledger');$('saleMsg').textContent='试卖方案已登记。';}else renderDesk(true);
    }catch(err){$('dialogMsg').textContent=err.message;}
  };
  function renderLedger(){
    const p=item(),trials=db.trials.filter(t=>t.product===p.id).slice().reverse(),entries=db.sales.filter(s=>s.product===p.id).sort((a,b)=>a.date.localeCompare(b.date)||a.time-b.time);
    $('ledgerProduct').textContent=p.name+' · '+(p.sim?'模拟门店':'本店记录');$('saleForm').hidden=!trials.length;
    $('emptyPlan').textContent=trials.length?'':'先回定价台选好试卖价，确认后即可登记。';
    $('trial').replaceChildren(...trials.map(t=>new Option(money(t.price)+' · '+t.date+' · '+t.id.slice(-4),t.id)));
    if(trials.some(t=>t.id===activeTrial))$('trial').value=activeTrial;
    $('saleDay').max=fmtDay();$('saleDay').value||=fmtDay();$('saleMsg').textContent='';
    $('signal').textContent=signal(entries);$('export').disabled=!trials.length;
    $('history').innerHTML=entries.slice().reverse().map(s=>'<div class="history"><div class="barrow"><b>'+safe(s.date)+'</b><span>'+money(s.price)+' × '+s.sold+' 件</span></div><p>净实收 '+money(s.net)+' · 扣变动成本与渠道费后 <b>'+money(s.margin)+'</b></p><small>访客 '+(s.visits??'未记')+' · '+s.stock+(s.promo?' · 有促销':'')+'</small></div>').join('');
  }
  $('saleForm').onsubmit=async e=>{
    e.preventDefault();const t=db.trials.find(t=>t.id===$('trial').value);if(!t)return;
    const sold=$('sold').valueAsNumber,visits=$('visits').value===''?null:$('visits').valueAsNumber,deduct=Math.round($('deduct').valueAsNumber*100),date=$('saleDay').value;
    const net=t.price*sold-deduct;if(date<t.date||date>fmtDay()||net<0||(visits===0&&sold>0)){ $('saleMsg').textContent='请核对营业日期、访客数和扣款，营业日期应在确认试卖之后或当天。';return;}
    const s={trialId:t.id,product:t.product,price:t.price,sim:t.sim,time:Date.now(),date,sold,visits,deduct,net,margin:net-Math.round(net*t.fee/10000)-sold*t.unitCost,stock:$('stock').value,promo:$('promo').checked,matched:$('matched').checked,basis:JSON.stringify([t.brand,t.style,t.spec,t.unitCost,t.fee])};
    const ok=await commit(()=>{if(db.sales.some(x=>x.product===s.product&&x.date===date&&x.price===s.price))return false;db.sales.push(s);return true;});
    renderLedger();$('saleMsg').textContent=ok?'当天结果已保存。':'同商品、同售价的当天结果已经登记。';
  };
  $('export').onclick=()=>{
    const p=item();const data={format:'pricepilot-garment-trial/1',currency:'CNY',amount_unit:'分',observation_day:fmtDay(),is_simulated:p.sim,product:p,quotes:info().quotes,trials:db.trials.filter(t=>t.product===p.id),sales:db.sales.filter(s=>s.product===p.id)};
    const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='PricePilot-'+p.id+'-'+fmtDay()+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),5000);
  };
  async function addCsv(pid,csv){
    const outcome=await commit(()=>{
      const p=db.items.find(x=>x.id===pid),batch=QuoteCSV.importFor(p,csv);
      p.quotes.unshift(...batch.added);return batch;
    });
    renderDesk(true);$('importStatus').textContent='已导入 '+outcome.added.length+' 条，跳过 '+outcome.skipped+' 条（重复、商品或数据类别不符、币种或格式不符）。仍须通过同款核对才能参与建议。';
  }
  $('demoQuote').onclick=()=>addCsv(item().id,SAMPLE_CSV);
  $('importCsv').onclick=()=>$('quoteFile').click();
  $('quoteFile').onchange=async e=>{
    const file=e.target.files[0];e.target.value='';if(!file)return;const pid=item().id;
    try{
      if(file.size>1500000)throw Error('请选择小于 1.5 MB 的 CSV。');
      const csv=await file.text();
      await addCsv(pid,csv);
    }catch(err){$('importStatus').textContent=err.message;}
  };
  $('items').onclick=e=>{const b=e.target.closest('[data-item]');if(!b)return;active=b.dataset.item;activeTrial='';renderDesk(true);};
  $('trial').onchange=()=>{activeTrial=$('trial').value;};
  document.querySelectorAll('[data-view]').forEach(b=>b.onclick=()=>go(b.dataset.view));$('back').onclick=()=>go('desk');
  $('newItem').onclick=()=>open('new');$('editItem').onclick=()=>open('edit');$('addQuote').onclick=()=>open('quote');$('pick').onclick=()=>open('trial');$('close').onclick=()=>$('dialog').close();
  [$('compare'),$('anchorQty')].forEach(x=>x.oninput=()=>{generation++;$('counter').textContent=counterText();$('aiReply').textContent='';});
  document.querySelectorAll('[data-q]').forEach(b=>b.onclick=()=>answer(b.dataset.q));$('askForm').onsubmit=e=>{e.preventDefault();answer($('query').value);};
  window.addEventListener('storage',e=>{if(e.key!==key)return;read();if(view==='desk')renderDesk(false);else renderLedger();});
  read();renderDesk(true);
})();
