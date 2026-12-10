function taipeiClock(now){
 const parts=Object.fromEntries(new Intl.DateTimeFormat("en-GB",{timeZone:"Asia/Taipei",year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hourCycle:"h23"}).formatToParts(now).map(p=>[p.type,p.value]));
 return {date:parts.year+"-"+parts.month+"-"+parts.day,time:parts.hour+":"+parts.minute};
}

function expectedMarketDate(now){
 const t=taipeiClock(now);
 const d=new Date(t.date+"T00:00:00Z");
 d.setUTCDate(d.getUTCDate()-(t.time<"08:43"?2:1));
 while(d.getUTCDay()===0||d.getUTCDay()===6)d.setUTCDate(d.getUTCDate()-1);
 return d.toISOString().slice(0,10);
}

function freshness(meta,now){
 const expected=expectedMarketDate(now);
 const last=typeof meta?.generated_at==="string"&&/^\d{4}-\d{2}-\d{2}T/.test(meta.generated_at)?new Date(meta.generated_at):null;
 const clock=last&&Number.isFinite(last.getTime())?taipeiClock(last):null;
 const stale=typeof meta?.date!=="string"||meta.date<expected;
 return {expected,stale,updated:clock?clock.date+" "+clock.time:"未提供",updatedToday:clock?.date===taipeiClock(now).date};
}

function scheduledReportReady(meta,payload,report,ai,now,mediaExists){
 const f=freshness(meta,now);
 if(f.stale||!f.updatedToday||!meta?.date||meta.date>taipeiClock(now).date)return false;
 const date=meta.date;
 if(payload?.daily_summary?.date!==date||report?.date!==date||ai?.date!==date||ai.preview_version!=="2.3"||!payload.generated_at||ai.source_generated_at!==payload.generated_at)return false;
 const assets=report.assets;
 if(report.status!=="complete"||!Array.isArray(assets)||assets.length!==8||new Set(assets.map(a=>a.code)).size!==8||!["US10Y","DXY","Gold","WTI","Brent","USD/JPY","USD/TWD","USD/KRW"].every(code=>assets.some(a=>a.code===code&&Number.isFinite(a.value)&&/^\d{4}-\d{2}-\d{2}$/.test(a.quote_date)&&a.quote_date<=date)))return false;
 if(JSON.stringify(ai.source_quotes)!==JSON.stringify(assets.map(a=>[a.code,a.quote_date,a.value,a.change??null])))return false;
 if(!ai.logic?.pricing_assessment?.one_sentence_takeaway||!Array.isArray(ai.podcast?.segments)||ai.podcast.segments.length<3||ai.models?.pricing!=="gemini-4-carbon"||ai.models?.presenter!=="gemini-4-hydrogen"||ai.models?.image!=="gemini-nano-banana-3")return false;
 return ai.image?.status==="ok"&&ai.audio?.status==="ok"&&ai.audio.audio_exists===true&&Number(ai.audio.duration_seconds)>0&&mediaExists(ai.image.path,date,"png")&&mediaExists(ai.audio.audio_file,date,"mp3");
}

if(typeof module !== 'undefined' && module.exports)module.exports={taipeiClock,expectedMarketDate,freshness,scheduledReportReady};
