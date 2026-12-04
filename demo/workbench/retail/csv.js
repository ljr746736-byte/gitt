'use strict';
const QuoteCSV=(()=>{
  // Quoted commas, doubled quotes and multiline fields are accepted.
  function rows(text){
    const result=[];let row=[],field='',quoted=false;
    text=text.replace(/^\uFEFF/,'').replace(/\r\n?/g,'\n');
    for(let i=0;i<text.length;i++){
      const c=text[i];
      if(c==='"'){if(quoted&&text[i+1]==='"'){field+='"';i++;}else quoted=!quoted;}
      else if(!quoted&&(c===','||c==='\n')){row.push(field.trim());field='';if(c==='\n'){if(row.some(Boolean))result.push(row);row=[];}}
      else field+=c;
    }
    if(quoted)throw Error('报价 CSV 有未闭合的引号。');
    row.push(field.trim());if(row.some(Boolean))result.push(row);return result;
  }
  const fmt=s=>String(s??'').normalize('NFKC').trim().toLowerCase();
  function amount(value){
    return /^\d+(?:\.\d{1,2})?$/.test(value)&&Number(value)<=100000?Math.round(Number(value)*100):null;
  }
  function importFor(p,text){
    const [header,...data]=rows(text);
    for(const h of ['source_name','product_name','listed_price','currency','collected_at','is_simulated']){
      if(!header?.includes(h))throw Error('缺少队友报价格式的列 '+h+'。');
    }
    const added=[],existing=new Set(p.quotes.map(q=>q.importKey).filter(Boolean));
    let skipped=0;
    for(const cells of data){
      const r=Object.fromEntries(header.map((k,i)=>[k,cells[i]??'']));
      const flag=fmt(r.is_simulated),sim=flag==='true'||flag==='1';
      const date=r.collected_at.slice(0,10),parsed=new Date(date+'T00:00:00Z');
      const price=amount(r.listed_price),shipment=amount(r.shipping_fee??'');
      if(!['true','false','1','0'].includes(flag)||p.sim!==sim||fmt(r.product_name)!==fmt(p.name)||
        r.currency!=='CNY'||!(price>0)||!r.source_name||!Number.isFinite(+parsed)||parsed.toISOString().slice(0,10)!==date||
        (r.shipping_fee && shipment===null)){skipped++;continue;}
      const importKey=JSON.stringify([r.source_name,r.raw_record_id||r.source_url||'',date,r.brand,r.style_code,r.specification,price,shipment,r.condition||'普通售价']);
      if(existing.has(importKey)){skipped++;continue;}existing.add(importKey);
      // C's listing price and promo price are distinct fields. Carry only its ordinary listed price.
      added.push({id:importKey,importKey,source:r.source_name,day:date,brand:r.brand||'',style:r.style_code||'',spec:r.specification||'',
        url:/^https?:\/\//i.test(r.source_url)?r.source_url:'',price,shipping:shipment,checked:['true','1'].includes(fmt(r.verified)),
        condition:r.condition||'普通售价',sim});
    }
    return {added,skipped};
  }
  return {rows,importFor};
})();
if(typeof module!=='undefined')module.exports=QuoteCSV;
