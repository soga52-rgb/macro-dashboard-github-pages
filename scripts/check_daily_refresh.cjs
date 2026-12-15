// Run before Python setup. Fail open if a report is missing or incomplete.
const fs=require("node:fs"),path=require("node:path");
const {scheduledReportReady}=require("../v2/freshness.js");
const root=path.resolve(__dirname,"..");
const read=p=>JSON.parse(fs.readFileSync(path.join(root,p),"utf8"));
function mediaExists(p,date,ext){
 if(typeof p!=="string"||!new RegExp("^assets/v2_ai/"+date+"-[a-zA-Z0-9-]+\\."+ext+"$").test(p))return false;
 try{const s=fs.statSync(path.join(root,p));return s.isFile()&&s.size>0}catch{return false}
}
let skip=false;
try{
 const m=read("data/v24b/latest_meta.json");
 if(m.version!=="2.4b"||!/^\d{4}-\d{2}-\d{2}$/.test(m.date)||!m.independent_dates?.includes(m.date))throw Error("Invalid independent report date");
 const bundle=read("data/v24b/"+m.date+".json");
 skip=bundle.date===m.date&&Array.isArray(bundle.quotes?.assets)&&bundle.quotes.assets.every(a=>a.quote_date===m.date)&&scheduledReportReady(m,bundle.payload,bundle.quotes,bundle.ai,new Date(),mediaExists);
}catch{console.log("[refresh] No complete current report found")}
console.log(skip?"[refresh] Complete current report exists; skip scheduled duplicate":"[refresh] Refresh required");
fs.appendFileSync(process.env.GITHUB_OUTPUT,"skip="+skip+"\n");
