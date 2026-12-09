import { readFileSync, mkdirSync, writeFileSync, renameSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { join } from "node:path";

// Transitional adapter: extract published quote values and dated chart points,
// never infer prices from SVG pixel coordinates or from AI analysis.
function parseMarketQuotes(html,date){
 const codes=["WTI","Brent","US10Y","DXY","Gold","USD/JPY","USD/TWD","USD/KRW"];
 const numeric=s=>/^[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?$/.test(s)?Number(s.replace(/,/g,"")):null;
 const decode=s=>String(s||"").replace(/&lt;/g,"<").replace(/&gt;/g,">").replace(/&quot;/g,'"').replace(/&#39;/g,"'").replace(/&amp;/g,"&").trim();
 const dateOK=s=>/^\d{4}-\d{2}-\d{2}$/.test(s);
 const result={schema_version:1,date,source_snapshot:"history/"+date+".html",status:"unavailable",assets:[]};
 if(!dateOK(date)||html.match(/主要資料日\s*[：:]\s*(\d{4}-\d{2}-\d{2})/)?.[1]!==date)return {...result,error:"Snapshot report date missing or inconsistent"};
 const start=html.indexOf('<div class="section-title">📊 走勢圖</div>');
 if(start<0)return {...result,error:"Market chart section not found"};
 const next=html.indexOf('<div class="section">',start+1);
 const section=html.slice(start,next<0?undefined:next);
 const seen=new Set();
 for(const match of section.matchAll(/<div class="asset-card">\s*<div class="asset-name">([^<]*)<\/div>((?:(?!<div class="asset-card)[\s\S])*?)<div class="asset-meta">([^<]*)<\/div>/g)){
  const name=decode(match[1]),body=match[2],info=decode(match[3]);
  const code=name.match(/（([^）]+)）$/)?.[1];
  if(!codes.includes(code)||seen.has(code))continue;
  const valueText=decode(body.match(/class="asset-value">([^<]*)/)?.[1]);
  const unit=decode(body.match(/class="asset-unit">([^<]*)/)?.[1]);
  const value=numeric(valueText);
  const quoteDate=info.match(/資料日\s*[：:]\s*(\d{4}-\d{2}-\d{2})/)?.[1];
  if(value===null||!Number.isFinite(value)||!quoteDate||quoteDate>date)continue;
  const delta=body.match(/class="asset-change\s+([^"]*)">([^<]*)/);
  const changeText=decode(delta?.[2]),change=numeric(changeText);
  const changeOK=change!==null&&Number.isFinite(change)&&((change>0&&delta?.[1]==="up")||(change<0&&delta?.[1]==="down")||(change===0&&delta?.[1]==="flat"));
  const series=[];
  let badSeries=false;
  for(const p of body.matchAll(/data-tip="([^"]*)"/g)){
   const raw=decode(p[1]);
   const hit=raw.match(/^(\d{4}-\d{2}-\d{2})<br\s*\/?>\s*([^：:]+)[：:]\s*([+-]?[\d,.]+)(?:\s+(.*))?$/i);
   if(!hit||hit[2].trim()!==code||!dateOK(hit[1])||hit[1]>quoteDate||numeric(hit[3])===null||(hit[4]||"").trim()!==unit||(series.length&&hit[1]<=series.at(-1).date)){badSeries=true;break}
   series.push({date:hit[1],value:numeric(hit[3]),value_text:hit[3]});
  }
  if(badSeries||!series.length||series.at(-1).date!==quoteDate||series.at(-1).value!==value)series.length=0;
  let changePct=null;
  const prev=series.at(-2);
  if(code!=="US10Y"&&changeOK&&prev&&prev.value>0){
   const decimals=s=>(s.split(".")[1]||"").length;
   const tolerance=0.5*(10**-decimals(valueText)+10**-decimals(prev.value_text)+10**-decimals(changeText))+1e-9;
   if(Math.abs(value-prev.value-change)<=tolerance)changePct=100*(value-prev.value)/prev.value;
  }
  result.assets.push({code,name,value,value_text:valueText,unit,change:changeOK?change:null,change_text:changeOK?changeText:null,change_pct:changePct,quote_date:quoteDate,source:info.split("｜").slice(1).join("｜"),series});
  seen.add(code);
 }
 result.status=result.assets.length===codes.length?"complete":result.assets.length?"partial":"unavailable";
 if(!result.assets.length)result.error="No recognized valid quotes";
 return result;
}

const root=fileURLToPath(new URL("../",import.meta.url));
const meta=JSON.parse(readFileSync(join(root,"data/latest_meta.json"),"utf8"));
const dates=[...new Set([meta.date,...(Array.isArray(meta.history_dates)?meta.history_dates:[])])].filter(x=>/^\d{4}-\d{2}-\d{2}$/.test(x));
const output=join(root,"data/market_quotes");
mkdirSync(output,{recursive:true});
for(const date of dates){
 let report;
 try{report=parseMarketQuotes(readFileSync(join(root,"history",date+".html"),"utf8"),date)}
 catch(e){report={schema_version:1,date,source_snapshot:"history/"+date+".html",status:"unavailable",assets:[],error:String(e)}}
 const path=join(output,date+".json");
 writeFileSync(path+".tmp",JSON.stringify(report,null,2)+"\n","utf8");
 renameSync(path+".tmp",path);
 console.log("[market quotes] "+date+" "+report.status+" "+report.assets.length+" assets");
}
