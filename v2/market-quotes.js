// Display precision only; keep source values and chart calculations untouched.
function quoteDigits(code){
 return ["US10Y","DXY","USD/TWD","USD/JPY"].includes(code)?3:2;
}
function quoteFormat(value,code,signed=false){
 if(!Number.isFinite(value))return "—";
 const digits=quoteDigits(code);
 const magnitude=Math.abs(value).toFixed(digits);
 const sign=Number(magnitude)===0?"":value<0?"-":signed?"+":"";
 return sign+Number(magnitude).toLocaleString("en-US",{minimumFractionDigits:digits,maximumFractionDigits:digits});
}

function renderSpark(asset){
 const s=Array.isArray(asset.series)?asset.series:[];
 if(s.length<2||s.some(p=>!Number.isFinite(p.value)))return '<p class="chart-unavailable">走勢資料未提供</p>';
 const lo=Math.min(...s.map(p=>p.value)),hi=Math.max(...s.map(p=>p.value));
 const coords=s.map((p,i)=>({x:10+220*i/(s.length-1),y:hi===lo?34:10+48*(hi-p.value)/(hi-lo)}));
 const label=p=>p.date+" ｜ "+quoteFormat(p.value,asset.code)+(asset.unit?" "+asset.unit:"");
 const points=coords.map(p=>p.x.toFixed(2)+","+p.y.toFixed(2)).join(" ");
 const dots=coords.map((p,i)=>'<g class="quote-point'+(i===coords.length-1?' selected':'')+'" tabindex="0" role="button" aria-label="'+esc(label(s[i]))+'" data-label="'+esc(label(s[i]))+'"><circle class="quote-hit" cx="'+p.x+'" cy="'+p.y+'" r="10"/><circle class="quote-dot" cx="'+p.x+'" cy="'+p.y+'" r="2.8"/></g>').join("");
 return '<div class="quote-chart"><svg viewBox="0 0 240 68" aria-label="'+esc(asset.name)+' 近 '+s.length+' 筆行情"><polyline points="'+points+'" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" vector-effect="non-scaling-stroke"/>'+dots+'</svg><p class="quote-point-readout" aria-live="polite">'+esc(label(s.at(-1)))+'</p></div>';
}

function renderMarketQuotes(report,summary,date){
 const expected=[["US10Y","美國10年期公債殖利率"],["DXY","美元指數"],["WTI","西德州原油"],["Brent","布蘭特原油"],["Gold","黃金"],["USD/TWD","美元／台幣"],["USD/JPY","美元／日圓"],["USD/KRW","美元／韓元"]];
 const raw=report?.date===date&&report.schema_version===1&&Array.isArray(report.assets)?report.assets:[];
 if(!raw.length){
  const cards=summary.map(x=>'<div class="metric"><span>'+esc(x.name)+'</span><strong>'+esc(x.value)+'</strong><span class="trend neutral">'+esc(x.direction)+'</span><p class="muted">每日摘要，非原始報價</p></div>').join("");
  return '<div class="cards market-cards">'+(cards||'<p class="muted">目前沒有可用行情。</p>')+'</div><p class="quote-note">原始行情資料未提供，暫顯示同日摘要；不產生走勢線。</p>';
 }
 const cards=expected.map(([code,name])=>{
  const a=raw.find(x=>x.code===code&&x.quote_date<=date&&Number.isFinite(x.value));
  if(!a)return '<div class="metric quote-missing" data-asset="'+code+'"><span>'+name+'</span><strong>—</strong><p class="muted">本期原始行情未提供</p></div>';
  const cls=!Number.isFinite(a.change)?"neutral":a.change>0?"up":a.change<0?"down":"neutral";
  const pct=Number.isFinite(a.change_pct)?"（"+quoteFormat(a.change_pct,"pct",true)+"%）":"";
  const delta=!Number.isFinite(a.change)?"漲跌未提供":esc(quoteFormat(a.change,code,true))+(code==="US10Y"?" 個百分點":pct);
  return '<div class="metric quote-card" data-asset="'+code+'"><span>'+name+'</span><div class="quote-value"><strong>'+esc(quoteFormat(a.value,code))+(a.unit==="%"?"%":"")+'</strong>'+(a.unit&&a.unit!=="%"?'<small>'+esc(a.unit)+'</small>':'')+'</div><span class="trend '+cls+'">'+delta+'</span><div class="'+cls+'">'+renderSpark(a)+'</div><small class="quote-source">資料日 '+esc(a.quote_date)+(a.quote_date!==date?"（非本期日期）":"")+'<br>'+esc(a.source)+'</small></div>';
 }).join("");
 return '<div class="cards market-cards">'+cards+'</div><p class="quote-note">原始行情 '+expected.filter(([code])=>raw.some(a=>a.code===code&&a.quote_date<=date&&Number.isFinite(a.value))).length+' / 8 項。走勢為來源最近可用交易資料點；滑鼠移至或點按資料點可查詢日期及價格。括號漲跌幅依相鄰有效報價計算，美債殖利率以百分點表示。缺項不以前期報價補值。</p>';
}

function bindMarketCharts(host){
 for(const chart of host.querySelectorAll(".quote-chart")){
  const points=chart.querySelectorAll(".quote-point"),readout=chart.querySelector(".quote-point-readout");
  for(const point of points){
   const select=()=>{for(const p of points)p.classList.remove("selected");point.classList.add("selected");readout.textContent=point.dataset.label};
   point.addEventListener("pointerenter",select);point.addEventListener("focus",select);point.addEventListener("click",select);
   point.addEventListener("keydown",e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();select()}});
  }
 }
}
