function esc(x){return String(x??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));}

function arr(x){return Array.isArray(x)?x:[]}

function direction(x){return ({up:"上行",down:"下行",mixed:"分歧",unclear:"待確認"})[x]||"待確認"}

function trend(x){return /上行|上漲|走強|偏強|升值/.test(x)?"up":/下行|下跌|走弱|偏弱|貶值|承壓/.test(x)?"down":"neutral"}

function metrics(d){return String(d.market_snapshot||"").split(/\r?\n/).map(x=>x.split("｜")).filter(a=>a.length>=3&&a[0]&&a[1]).map(a=>({name:a[0].trim(),value:a[1].trim(),direction:a[2].trim(),note:a.slice(3).join("｜").trim()}))}

function safeLink(x){try{const u=new URL(x);return ["https:","http:"].includes(u.protocol)?u.href:""}catch{return ""}}

function dateOK(x){return /^\d{4}-\d{2}-\d{2}$/.test(String(x))}

function sameDate(x,d){return x&&x.date===d?x:null}

function shortHeading(x,fallback,max=25){const s=String(x||"").trim();return s&&Array.from(s).length<=max?s:fallback}

function listHTML(a){return arr(a).length?'<ul class="list">'+arr(a).map(x=>'<li>'+esc(x)+'</li>').join("")+'</ul>':'<p class="muted">資料尚未提供</p>'}

function nodeIcon(k){const p={inflation:'<path d="M20 3C20 3 8 17 8 24a12 12 0 0 0 24 0C32 17 20 3 20 3Z"/><path d="M15 26c0 4 3 6 6 6"/>',rate:'<path d="M5 33V8m0 25h30M10 27l8-10 8 4 9-13m-9 0h9v9"/>',dollar:'<circle cx="20" cy="20" r="15"/><path d="M20 10v20m6-16h-8a4 4 0 0 0 0 8h4a4 4 0 0 1 0 8h-8" transform="translate(0 -2)"/>'};return '<svg class="sketch-icon" viewBox="0 0 40 40" aria-hidden="true">'+p[k]+'</svg>'}

function render(d,logic,podcast,audio,date){
 const m=metrics(d),l=logic||{},assessment=l.pricing_assessment||{},inf=l.inflation_expectation?.summary||{},rate=l.rate_pricing||{},dollar=l.dollar_pricing||{},gold=l.gold_pricing||{},fx=l.asia_fx_pricing||{},contr=l.market_contradiction||{};
 const us=m.find(x=>x.name==="US10Y"),dx=m.find(x=>x.name==="DXY"),oil=m.find(x=>x.name==="WTI");
 const labels={US10Y:"美國10年期公債殖利率",DXY:"美元指數",WTI:"WTI 原油"};
 const card=m.map(x=>'<div class="metric"><span>'+esc(labels[x.name]||x.name)+'</span><strong>'+esc(x.value)+'</strong><span class="trend '+trend(x.direction)+'">'+esc(x.direction)+'</span></div>').join("");
 const nodes=[["inflation","通膨預期",direction(inf.overall_direction)],["rate","利率定價",us?us.value+" · "+us.direction:direction(rate.direction)],["dollar","美元指數",dx?dx.value+" · "+dx.direction:direction(dollar.direction)]];
 const diagram=nodes.map((n,i)=>(i?'<div class="sketch-arrow" aria-hidden="true">⇢</div>':'')+'<div class="sketch-node">'+nodeIcon(n[0])+'<b>'+esc(n[1])+'</b><strong>'+esc(n[2])+'</strong></div>').join("");
 const chips=[];if(oil)chips.push("WTI "+oil.value+" "+oil.direction);if(gold.direction&&gold.direction!=="unclear")chips.push("黃金 "+direction(gold.direction));for(const [k,v] of Object.entries({twd:"台幣",jpy:"日圓",krw:"韓圜"})){const f=fx[k];if(f?.reaction&&f.consistent_with_dollar_pressure!=="unclear"&&Array.from(f.reaction).length<=10)chips.push(v+" "+f.reaction)}
 const validAudio=audio?.date===date&&audio.audio_exists===true&&Number(audio.duration_seconds)>0&&audio.audio_file==="assets/audio/daily_ai_presenter_"+date+".mp3";
 const transcript=arr(podcast?.segments).map(x=>x.narration||x.text||"").filter(Boolean).join("\n\n")||podcast?.full_script||"";
 let links=[];try{links=arr(JSON.parse(d.news_narrative?.news_links_json||"[]"))}catch{}
 const news=links.slice(0,10).map(n=>{const href=safeLink(n.url);return '<article><small>'+esc(n.source||"新聞來源")+'</small><div>'+(href?'<a href="'+esc(href)+'" target="_blank" rel="noopener noreferrer">'+esc(n.title)+'</a>':esc(n.title))+'</div></article>'}).join("");
 const items=[["通膨預期",inf.judgment],["利率定價",rate.judgment],["美元定價",dollar.judgment],["黃金定價",gold.judgment],...Object.entries({twd:"台幣",jpy:"日圓",krw:"韓圜"}).map(([k,n])=>[n,fx[k]?.judgment])].filter(x=>x[1]);
 return '<section class="panel"><div class="eyebrow">01 · MARKET SNAPSHOT</div><h2>市場核心訊號</h2><div class="cards">'+(card||'<p>目前未提供結構化報價。</p>')+'</div><p class="muted" style="margin-top:12px;font-size:14px">V2 預覽目前取自每日摘要；完整個別報價及歷史走勢待資料介面補齊。</p></section>'+
 '<section class="panel"><div class="audio-row"><div><div class="eyebrow">02 · AI PRESENTER</div><h2 style="margin-bottom:0">🎙 AI 市場導讀</h2></div>'+(validAudio?'<audio controls preload="metadata" src="../'+esc(audio.audio_file)+'"></audio><span class="muted" id="audio-warning" hidden>語音暫時無法播放，請閱讀文稿。</span>':'<span class="muted">語音暫時無法提供</span>')+'</div>'+(transcript?'<details><summary>閱讀市場導讀文稿</summary><p>'+esc(transcript)+'</p></details>':'<p class="muted">導讀文稿尚未提供。</p>')+'</section>'+
 '<section class="panel"><div class="eyebrow">03 · VISUAL MARKET NOTE</div><h2>今日市場傳導圖解</h2><div class="sketch"><div class="sketch-title">'+esc(shortHeading(d.headline,"今日市場主線"))+'</div><div class="sketch-sub">手繪知識圖解 · NotebookLM 風格預覽</div><div class="sketch-flow">'+diagram+'</div><div class="sketch-caption">虛線箭頭為基準傳導，非必然因果</div><div class="sketch-checks">'+chips.map(x=>'<span class="sketch-chip">'+esc(x)+'</span>').join("")+'</div>'+(contr.most_non_obvious_link?'<div class="sketch-watch">⚑ 有傳導斷點，詳見下方市場矛盾</div>':'')+'</div><p class="muted" style="margin-top:10px;font-size:14px">此為程式化風格預覽，尚未呼叫圖片生成模型。</p></section>'+
 '<section class="panel"><div class="eyebrow">04 · MACRO PRICING LOGIC</div><h2>今日市場定價邏輯</h2><p class="quote">'+esc(assessment.one_sentence_takeaway||d.executive_summary||"資料尚未提供")+'</p><div class="analysis-grid">'+items.map(x=>'<div class="analysis-item"><h3>'+esc(x[0])+'</h3><p>'+esc(x[1])+'</p></div>').join("")+'</div></section>'+
 '<section class="panel"><div class="eyebrow">05 · MARKET WATCH</div><h2>市場矛盾與後續觀察</h2><h3>'+esc(assessment.market_question||"市場矛盾")+'</h3><p class="quote">'+esc(contr.possible_explanation||d.divergence||"資料尚未提供")+'</p>'+listHTML(d.watchpoints)+'</section>'+
 '<section class="panel"><div class="eyebrow">06 · NEWS EVIDENCE</div><h2>宏觀證據與新聞</h2>'+listHTML(d.news_evidence)+'<div class="news">'+news+'</div></section>';
}

async function getJSON(path){const r=await fetch(path,{cache:"no-store"});if(!r.ok)throw Error("HTTP "+r.status+" "+path);return r.json()}

async function start(){
 const status=document.getElementById("status"),select=document.getElementById("dates"),host=document.getElementById("dashboard"),dateLabel=document.getElementById("date-label");
 let seq=0;
 async function show(date){
  if(!dateOK(date))return;const token=++seq;status.textContent="讀取 "+date+" 市場資料…";status.classList.remove("error");host.replaceChildren();
  const paths=["../data/history/"+date+".json","../data/macro_pricing_logic/"+date+".json","../data/presenter_guides/"+date+".json","../data/presenter_guides/"+date+"_audio.json"];
  const results=await Promise.allSettled(paths.map(getJSON));if(token!==seq)return;
  const vals=results.map(x=>x.status==="fulfilled"?x.value:null);const d=vals[0]?.daily_summary;
  if(!d||d.date!==date){status.textContent="無法讀取該日市場資料。請選擇其他日期。";status.classList.add("error");return}
  const l=sameDate(vals[1],date),p=sameDate(vals[2],date),a=sameDate(vals[3],date);
  host.innerHTML=render(d,l?.logic,p?.podcast,a,date);dateLabel.textContent=date+" · 市場資料日";
  const player=host.querySelector("audio");if(player)player.addEventListener("error",()=>{player.hidden=true;document.getElementById("audio-warning").hidden=false});
  status.textContent=(!l||!p||!a)?"部分資料未提供；已顯示可取得的同日資料。":"";
 }
 try{const meta=await getJSON("../data/latest_meta.json");if(!dateOK(meta.date))throw Error("Invalid date");
  const dates=[...new Set([meta.date,...arr(meta.history_dates)])].filter(dateOK).sort().reverse();
  select.replaceChildren(...dates.map(date=>{const o=document.createElement("option");o.value=date;o.textContent=date+(date===meta.date?"（最新）":"");return o}));select.value=meta.date;select.disabled=false;select.addEventListener("change",()=>show(select.value));await show(meta.date);
 }catch(e){status.textContent="讀取資料失敗，請重新整理或返回現行版。";status.classList.add("error");}
}

start();
