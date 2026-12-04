"use strict";
const Pricing = (() => {
  function value(raw, label, max, integer = false) {
    const s = String(raw ?? "").trim();
    if (!(integer ? /^\d+$/ : /^\d+(\.\d{1,2})?$/).test(s) || Number(s) > max)
      throw Error("请检查" + label + (integer ? "，应为非负整数。" : "，应为非负数，最多两位小数。"));
    return Number(s);
  }
  function cents(raw, label) { return Math.round(value(raw, label, 1000000) * 100); }
  function yuan(c) { return (c / 100).toLocaleString("zh-CN", { maximumFractionDigits: 2 }); }
  function compare(d, review) {
    if (!String(d.name ?? "").trim()) throw Error("请填写商品名称。");
    const prices = [cents(d.a,"候选价 A"), cents(d.b,"候选价 B")];
    if (prices[0] <= 0 || prices[1] <= prices[0]) throw Error("候选价 A 应大于零，候选价 B 应高于 A。");
    const cost = cents(d.buy,"进货成本") + cents(d.pack,"包装成本") + cents(d.ship,"商家承担的运费");
    const rate = Math.round(value(d.fee,"平台费率",100) * 100);
    const amounts = prices.map(p => p - cost - Math.round(p * rate / 10000));
    const comp = String(d.comps ?? "").trim().split(/[,，、;；\s]+/).filter(Boolean).map(s=>cents(s,"可比商品价格")).sort((a,b)=>a-b);
    if (comp.length > 30 || comp.some(p=>p<=0)) throw Error("请填写最多 30 个大于零的可比商品价格。");
    const mid = Math.floor(comp.length / 2);
    const median = comp.length ? (comp[mid] + comp[Math.floor((comp.length - 1) / 2)]) / 2 : null;
    const goal = d.goal === "volume" ? "销量优先" : "商品贡献优先";
    const viable = [0,1].filter(i=>amounts[i] > 0);
    let pick = null, title = "", reason = "", next = "", rows = [];
    if (!viable.length) {
      title = "先调整成本或候选价";
      reason = "两个价格扣除逐件成本和平台费后，每件贡献都小于或等于零。";
      next = "重新核对成本，或提高候选价后再试卖。";
    } else if (!review) {
      if (viable.length === 1) pick = viable[0];
      else if (goal === "销量优先") pick = 0;
      else if (median !== null) pick = Math.abs(prices[0]-median) < Math.abs(prices[1]-median) ? 0 : 1;
      else pick = 1;
      title = "先试卖 " + yuan(prices[pick]) + " 元";
      reason = viable.length === 1 ? "只有这个候选价能留下正的单件贡献。" :
        goal === "销量优先" ? "你希望先争取销量。较低候选价仍有正贡献，可以先测试顾客反应。" :
        median === null ? "缺少竞品参照，先从单件贡献较高的一档试卖，记录顾客的实际反应。" :
        "可比商品的标价中位数为 " + yuan(median) + " 元。先测试靠近中位数、有正贡献的候选价，距离相同则先试单件贡献较高的一档。";
      next = "记录同一渠道、相似时段的访客与成交件数，再进入销售复盘。";
    } else {
      rows = prices.map((p,i) => {
        const v = value(d["v"+i],"访客数",1000000,true);
        const n = value(d["n"+i],"成交件数",1000000,true);
        if (n > v) throw Error("当前按每位访客最多购买一件计算，成交件数应小于或等于访客数。");
        return {visits:v, units:n, conversion:v?n/v:null, per100:v?amounts[i]*n*100/v:null};
      });
      if (rows.some(r=>r.visits<100) || !d.comparable || rows.some(r=>r.units<5)) {
        title = "暂缓调价";
        reason = !d.comparable ? "两段销售记录的渠道、时段或促销条件尚未确认可比。" :
          "样本量较少。当前演示规则要求每档至少有 100 位访客、5 件成交，再比较表现。";
        next = "保持观察条件一致，补充两档记录。这里的样本门槛是演示规则，并不代表统计显著。";
      } else {
        const measure = goal === "销量优先" ? "conversion" : "per100";
        const delta = rows[1][measure] - rows[0][measure];
        const tie = Math.abs(delta) < (measure === "per100" ? 0.5 : 0.000001);
        if (viable.length === 1) pick = viable[0];
        else if (!tie) pick = delta > 0 ? 1 : 0;
        title = pick === null ? "保留当前价格" : "下一轮试卖 " + yuan(prices[pick]) + " 元";
        reason = viable.length === 1 ? "只有该档单件贡献为正。" : pick === null ? "两档在所选目标下的观察结果持平。" :
          "在这两段记录中，这一档的" + (measure === "per100" ? "每百位访客贡献" : "成交率") + "较高。";
        next = "用相似客流再验证一轮，检查差异能否重复。";
      }
    }
    const baseQty = value(d.baseQty,"高价方案的比较件数",1000000,true);
    if (baseQty < 1) throw Error("高价方案的比较件数至少为 1。");
    const needed = amounts[0]>0 && amounts[1]>0 ? Math.ceil(amounts[1]*baseQty/amounts[0]) : null;
    return {product:String(d.name).trim(),goal,prices,amounts,cost,feePercent:rate/100,median,compCount:comp.length,baseQty,needed,
      mode:review?"销售复盘":"新品定价",rows,title,reason,next,comparable:Boolean(d.comparable)};
  }
  return {compare,yuan};
})();
if (typeof module !== "undefined") module.exports = Pricing;
