"""V2.4b: read GAS JSON only; publish a separate dated V2 report bundle."""
import copy
import json
import math
import os
import re
import sys
from datetime import date as Date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
from urllib.request import Request, urlopen
import build_v2_ai_preview as ai

ROOT = ai.ROOT
DEST = ROOT / "data/v24b"
ASSETS = {
    "US10Y": ("US10Y","美國10年期公債殖利率","%","^TNX"),
    "DXY": ("DXY","美元指數","","DX-Y.NYB"),
    "Gold": ("Gold","黃金","USD/oz","GC=F"),
    "WTI": ("WTI","西德州原油","USD/bbl","CL=F"),
    "Brent": ("Brent","布蘭特原油","USD/bbl","BZ=F"),
    "USDJPY": ("USD/JPY","美元／日圓","JPY","JPY=X"),
    "USDTWD": ("USD/TWD","美元／台幣","TWD","USDTWD=X"),
    "USDKRW": ("USD/KRW","美元／韓元","KRW","KRW=X"),
}

def iso_day(s):
    if not isinstance(s,str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",s):
        raise ValueError("Invalid date")
    return Date.fromisoformat(s)

def fetch_source(base, mode, **params):
    parts = urlsplit(base)
    if parts.scheme != "https" or parts.hostname != "script.google.com":
        raise RuntimeError("Expected deployed GAS /exec URL")
    if not parts.path.endswith("/exec"):
        raise RuntimeError("Expected deployed GAS /exec URL")
    query = dict(parse_qsl(parts.query,keep_blank_values=True))
    for k in ("start","end","start_date","end_date","assets","date"):
        query.pop(k,None)
    query.update(mode=mode,**params)
    url = urlunsplit((parts.scheme,parts.netloc,parts.path,urlencode(query),""))
    try:
        with urlopen(Request(url,headers={"User-Agent":"macro-dashboard-v24b"}),timeout=120) as resp:
            data = json.load(resp)
    except Exception as e:
        # Avoid leaking the deployment URL in logs.
        raise RuntimeError(mode+" request failed: "+type(e).__name__) from None
    if not isinstance(data,dict):
        raise RuntimeError(mode+" did not return an object")
    return data

def value_ok(v):
    return isinstance(v,(float,int)) and not isinstance(v,bool) and math.isfinite(v)

def display(v):
    return f"{v:,.6f}".rstrip("0").rstrip(".")

def convert_series(raw, day):
    iso_day(day)
    meta = raw.get("meta",{})
    if meta.get("mode") != "market_history_series" or meta.get("data_status") != "complete":
        raise RuntimeError("Unexpected GAS history interface or empty series")
    rows = raw.get("series")
    if not isinstance(rows,list):
        raise RuntimeError("Missing series")
    by_key = {}
    for row in rows:
        key = row.get("asset_key")
        if key not in ASSETS:
            continue
        if key in by_key:
            raise RuntimeError("Duplicate asset: "+key)
        by_key[key] = row
    if set(by_key) != set(ASSETS):
        raise RuntimeError("Expected eight source assets")
    assets = []
    for key,(code,name,unit,symbol) in ASSETS.items():
        row = by_key[key]
        if row.get("unit") != unit:
            raise RuntimeError("Unexpected unit: "+key)
        points = {}
        for p in row.get("points",[]):
            dt,v = p.get("date"),p.get("value")
            iso_day(dt)
            if not value_ok(v):
                raise RuntimeError("Invalid quote: "+key)
            if dt in points:
                raise RuntimeError("Duplicate quote date: "+key)
            points[dt] = v
        # An updated core asset beyond the summary date means the two GAS
        # endpoints disagree. Never publish mixed market days.
        if key in ("US10Y","DXY","Gold","WTI","Brent") and any(dt>day for dt in points):
            raise RuntimeError("GAS summary older than core quotes: "+key)
        dates = sorted(dt for dt in points if dt<=day)[-10:]
        if not dates:
            raise RuntimeError("No eligible quote: "+key)
        # The user corrected the recent FX dates. For older points,
        # preserve the source date and flag the known audit limitation.
        end = dates[-1]
        if end != day:
            raise RuntimeError("Quote date does not match current summary: "+key+" "+end)
        v = points[end]
        prev = points[dates[-2]] if len(dates)>1 else None
        change = round(v-prev,10) if prev is not None else None
        pct = 100*change/prev if key!="US10Y" and change is not None and prev>0 else None
        assets.append({"code":code,"name":name,"unit":unit,"value":v,"value_text":display(v),
            "quote_date":end,"change":change,
            "change_text":("+" if change>0 else "")+display(change) if change is not None else None,
            "change_pct":pct,"source":"Yahoo:"+symbol+" · GAS JSON",
            "series":[{"date":dt,"value":points[dt],"value_text":display(points[dt])} for dt in dates]})
    return {"schema_version":1,"date":day,"status":"complete",
        "source":"Google Sheets Market_Source_Test / market_history_series",
        "source_generated_at":meta.get("generated_at"),"assets":assets,
        "historical_note":"依目前 Google Sheets 資料庫序列；早期亞幣日期尚未全面複核，非舊報告當時的快照。"}

def prepare_payload(source, report):
    payload = copy.deepcopy(source)
    d = payload.get("daily_summary")
    if payload.get("data_status") != "complete" or not isinstance(d,dict) or d.get("date") != report["date"] or not payload.get("generated_at"):
        raise RuntimeError("GAS daily source is incomplete or date mismatch")
    lines = []
    for a in report["assets"]:
        change = a["change"]
        direction = "待確認" if change is None else "上行" if change>0 else "下行" if change<0 else "持平"
        lines.append("｜".join((a["code"],a["value_text"]+a["unit"],direction,"報價日 "+a["quote_date"])))
    d["market_snapshot"] = "\n".join(lines)
    # The original summary may contain the old FX lag judgment.
    # Keep news and watchpoints as evidence, rather than feeding those
    # pre-correction interpretations back as verified facts.
    for key in ("headline","executive_summary","macro_chain","divergence"):
        d[key] = ""
    d["market_signals"] = []
    d["raw_daily_summary_package"] = ""
    return payload

def main():
    if ai.PREVIEW_VERSION != "2.3":
        raise RuntimeError("Expected V2.3 model and visual configuration")
    url = os.environ.get("TODAY_DAILY_SOURCE_URL","").strip()
    source = fetch_source(url,"today_daily_source")
    day = source.get("daily_summary",{}).get("date")
    dt = iso_day(day)
    today = datetime.now(ai.legacy.TW_TZ).date()
    legacy_meta = ai.read("data/latest_meta.json")
    if dt>today or day<legacy_meta["date"]:
        raise RuntimeError("GAS report date invalid or older than existing report")
    # First independent verification should not publish the previous day's
    # stale report again. A weekday rule is a conservative check; holidays
    # can be handled explicitly later.
    expected = today-timedelta(days=1)
    while expected.weekday()>=5:
        expected -= timedelta(days=1)
    if dt<expected:
        raise RuntimeError("GAS summary not refreshed: "+day+"; expected at least "+expected.isoformat())
    raw = fetch_source(url,"market_history_series",start=(dt-timedelta(days=45)).isoformat())
    report = convert_series(raw,day)
    payload = prepare_payload(source,report)
    ai.validate_inputs(payload,report,day)
    print("[PASS] Direct GAS JSON: "+day+"; eight matching quote dates",flush=True)
    file = DEST/(day+".json")
    previous = None
    if file.is_file():
        old = ai.read(file.relative_to(ROOT)).get("ai")
        if ai.candidate_matches(old,payload,report,day):
            previous = old
    generated = ai.generate_report(payload,report,day,previous=previous,independent=True)
    if not ai.candidate_matches(generated,payload,report,day):
        raise RuntimeError("Independent manifest failed source validation")
    bundle = {"date":day,"payload":payload,"quotes":report,"ai":generated}
    dates = [day]
    meta_file = DEST/"latest_meta.json"
    if meta_file.is_file():
        old_meta = ai.read(meta_file.relative_to(ROOT))
        if day<old_meta["date"]:
            raise RuntimeError("Refusing to roll back independent latest date")
        dates.extend(old_meta.get("independent_dates",[]))
    dates = sorted(set(dates),reverse=True)[:7]
    old_dates = legacy_meta.get("history_dates",[])
    ai.legacy.write_json(file,bundle)
    ai.legacy.write_json(meta_file,{"date":day,
        "generated_at":datetime.now(ai.legacy.TW_TZ).isoformat(),
        "independent_dates":dates,"history_dates":sorted(set(dates+old_dates),reverse=True)[:7],
        "source":"GAS structured JSON","version":"2.4b"})
    print("[PASS] V2.4b bundle ready; legacy files unchanged",flush=True)

def self_test():
    day="2026-12-09"
    raw={"meta":{"mode":"market_history_series","data_status":"complete"},"series":[
        {"asset_key":key,"unit":info[2],"points":[{"date":"2026-12-08","value":100},{"date":day,"value":101}]}
        for key,info in ASSETS.items()]}
    report=convert_series(raw,day)
    assert len(report["assets"])==8
    assert all(a["quote_date"]==day and a["change"]==1 for a in report["assets"])
    assert report["assets"][0]["change_pct"] is None
    assert report["assets"][1]["change_pct"]==1
    source={"generated_at":"now","data_status":"complete","daily_summary":{"date":day,"headline":"old","market_snapshot":"old"}}
    payload=prepare_payload(source,report)
    assert "USD/TWD" in payload["daily_summary"]["market_snapshot"]
    assert payload["daily_summary"]["headline"]=="" and source["daily_summary"]["headline"]=="old"
    def rejects(bad):
        try:
            convert_series(bad,day)
        except (RuntimeError,ValueError):
            return
        raise AssertionError("Invalid source accepted")
    bad=copy.deepcopy(raw); bad["series"].pop(); rejects(bad)
    bad=copy.deepcopy(raw); bad["series"][-1]["points"].pop(); rejects(bad)
    bad=copy.deepcopy(raw); bad["series"][0]["points"].append({"date":"2026-12-10","value":102}); rejects(bad)
    bad=copy.deepcopy(raw); bad["series"][0]["points"][1]["value"]=float("nan"); rejects(bad)
    bad=copy.deepcopy(raw); bad["series"][0]["points"].append({"date":day,"value":102}); rejects(bad)
    bad=copy.deepcopy(raw); bad["series"][0]["unit"]="USD"; rejects(bad)
    print("[PASS] Eight assets, exact dates, prior quote changes, stale/mixed/missing/duplicate/invalid data rejection")

if __name__=="__main__":
    if "--self-test" in sys.argv:
        self_test()
    else:
        main()
