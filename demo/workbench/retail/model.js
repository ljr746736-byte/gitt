'use strict';
const Retail = (() => {
  const money = n => '¥' + (n/100).toLocaleString('zh-CN',{maximumFractionDigits:2});
  const day = (d=new Date()) => [d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-');
  const normalize = s => String(s??'').normalize('NFKC').trim().toLowerCase().replace(/\s+/g,'');
  const unit = (price,p) => price - Math.round(price*p.fee/10000) - p.cost - p.extra;
  const floor = p => Math.ceil((p.cost+p.extra+p.min)*10000/(10000-p.fee));
  const pack = (p, rows, demoDay) => rows.map(([source,price,opts={}],i)=>({
    id:p.id+'-q'+i,source,price:price*100,shipping:0,url:'',day:demoDay,brand:p.brand,style:p.style,spec:p.spec,
    condition:'普通售价',checked:true,sim:p.sim,...opts
  }));
  function examples(){
    const date='2026-12-04', models=[
      ['tee','重磅圆领 T 恤','短袖上装','南湾','NW-T24','藏蓝 / M / 240g',28,2,10,69,75,39,'藏蓝 / M / 180g'],
      ['shirt','牛津纺衬衫','长袖衬衫','海序','HX-08','浅蓝 / M / 纯棉牛津纺',42,3,15,89,99,59,'浅蓝 / M / 涤棉混纺'],
      ['jacket','轻量飞行夹克','外套','岸线','AX-J11','橄榄绿 / L / 有衬',78,4,22,139,149,89,'橄榄绿 / L / 无衬']
    ];
    return models.map(([id,name,category,brand,style,spec,c,e,m,low,high,similar,other])=>{
      const p={id,name,category,brand,style,spec,cost:c*100,extra:e*100,min:m*100,fee:0,sim:true,photo:id,sampleDate:date};
      p.quotes=pack(p,[['街区样本 A',low],['线上样本 B',high],['直播间样本',similar,{spec:other,style:style+'S'}],
        ['会员活动样本',low-20,{condition:'限新会员领券'}],['旧价签样本',low-10,{day:'2026-10-01'}]],date);
      return p;
    });
  }
  function inspect(p,today){
    const asOf=p.sim?p.sampleDate:today;
    const seen=new Set();
    const quotes=[...p.quotes].sort((a,b)=>b.day.localeCompare(a.day)).map(q=>{
      const key=[q.source,q.brand,q.style,q.spec,q.condition,q.url].map(normalize).join('|');
      const duplicate=seen.has(key);seen.add(key);
      const age=(Date.parse(asOf+'T00:00:00Z')-Date.parse(q.day+'T00:00:00Z'))/86400000;
      let label='同款可比',reason='品牌、款号和规格一致，运费已计入。';
      if(q.sim!==p.sim){label='数据隔离';reason='演练与门店数据分别计算。';}
      else if(duplicate){label='重复报价';reason='同来源、同规格和条件仅保留最近一次。';}
      else if(!Number.isFinite(age)||age<0||age>30){label='日期不符';reason='仅采用观察日之前 30 天内的报价（含当日）。';}
      else if(!q.checked || !q.brand || !q.style || !q.spec || !p.brand || !p.style || !p.spec){label='待核验';reason='品牌、款号、规格或人工核对信息不足。';}
      else if(['brand','style','spec'].some(k=>normalize(q[k])!==normalize(p[k]))){label='相似款';reason=['brand','style','spec'].filter(k=>normalize(q[k])!==normalize(p[k])).map(k=>({brand:'品牌',style:'款号',spec:'规格'})[k]+'不同（'+q[k]+'）').join('、');}
      else if(q.condition!=='普通售价'){label='有条件';reason=q.condition+'，未计入普通顾客价格。';}
      else if(!Number.isInteger(q.shipping)||q.shipping<0){label='运费待核';reason='缺少运费，无法比较到手价。';}
      return {...q,label,reason,total:q.shipping===null?null:q.price+q.shipping,ok:label==='同款可比'};
    });
    const valid=quotes.filter(q=>q.ok).map(q=>q.total).sort((a,b)=>a-b);
    const min=floor(p);
    return {quotes,valid,min,rec:valid.find(v=>v>=min)??null};
  }
  function signal(entries){
    if(!entries.length)return '确认后记录访客、成交、优惠和供货情况，再判断是否值得调价。';
    const last=entries[entries.length-1];
    if(last.stock==='缺货')return '先补货再观察。缺货期间顾客无法购买，这一时段不参与价格对照。';
    if(last.promo)return '这一时段有促销。请在相近客流、相同促销条件下再做一次对照。';
    if(last.visits===null)return '补记访客数，才能比较同样客流下各售价留下的贡献。';
    const groups=new Map();
    for(const e of entries){
      if(e.stock!=='全程有货'||e.promo||!e.matched||!(e.visits>0)||e.basis!==last.basis)continue;
      const g=groups.get(e.price)??{visits:0,margin:0,days:new Set()};
      g.visits+=e.visits;g.margin+=e.margin;g.days.add(e.date);groups.set(e.price,g);
    }
    const eligible=[...groups].filter(([,g])=>g.visits>=100 && g.days.size>=2)
      .map(([price,g])=>({price,per100:Math.round(g.margin*100/g.visits)})).sort((a,b)=>b.per100-a.per100);
    if(eligible.length>=2){
      const [a,b]=eligible;
      return a.per100===b.per100?'两档每百访客贡献持平，可维持当前试价再观察。':
        money(a.price)+' 档每百访客留下 '+money(a.per100)+'，'+money(b.price)+' 档为 '+money(b.per100)+'。可复试领先价；观察差异不足以证明因果。';
    }
    if(last.visits<100 && last.sold===0)return '先维持售价。零成交同时伴随有限客流，先检查陈列和曝光。';
    if(last.sold===0)return '安排同款、相近时段的两档小范围对照，保持供货和促销条件一致。';
    return '继续记录。每档至少两天、累计 100 位可比访客后，可比较每百访客贡献；这是本次演示采用的观察门槛。';
  }
  return {money,day,unit,floor,examples,inspect,signal};
})();
if(typeof module!=='undefined')module.exports=Retail;
