"""Isolated V2 AI generator, used by manual and daily workflows. Never writes V1/V2.1 data."""
import base64
import io
import hashlib
import math
import json
import os
import re
import shutil
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from datetime import datetime
from PIL import Image
import build_daily_dashboard as legacy

ROOT = Path(__file__).resolve().parents[1]
PREVIEW_VERSION = os.getenv("V2_PREVIEW_VERSION", "2.2")
MODELS = {
    "pricing": os.getenv("GEMINI_PRICING_MODEL", "gemini-4-carbon"),
    "presenter": os.getenv("GEMINI_PRESENTER_MODEL", "gemini-4-hydrogen"),
    "image": os.getenv("GEMINI_IMAGE_MODEL", "gemini-nano-banana-3"),
}
URL = "https://generativelanguage.googleapis.com/v1beta/interactions"

def read(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))

def blocks(response, kind):
    return [c for s in response.get("steps", []) if s.get("type") == "model_output"
            for c in s.get("content", []) if c.get("type") == kind]

def interact(model, prompt, fmt):
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise RuntimeError("GEMINI_API_KEY missing")
    req = urllib.request.Request(URL, method="POST",
        headers={"Content-Type": "application/json", "x-goog-api-key": key,
                 "Api-Revision": "2026-05-20"},
        data=json.dumps({"model": model, "input": prompt,
                         "response_format": fmt}, ensure_ascii=False).encode("utf-8"))
    try:
        with urllib.request.urlopen(req, timeout=300) as res:
            data = json.load(res)
    except urllib.error.HTTPError as e:
        # Do not log request URL, key, or arbitrary response body.
        raise RuntimeError(f"{model}: HTTP {e.code}") from None
    if data.get("status") != "completed":
        raise RuntimeError(f"{model}: interaction did not complete")
    return data

def schema(example):
    if isinstance(example, dict):
        return {"type": "object", "properties": {k: schema(v) for k,v in example.items()},
                "required": list(example)}
    if isinstance(example, list):
        return {"type": "array", "items": schema(example[0]) if example else {"type": "string"}}
    if isinstance(example, bool):
        return {"type": "boolean"}
    if isinstance(example, (float, int)):
        return {"type": "number"}
    return {"type": "string"}

def conforms(value, spec):
    kind = spec["type"]
    if kind == "object":
        return isinstance(value, dict) and all(k in value and conforms(value[k], child)
                for k,child in spec["properties"].items())
    if kind == "array":
        return isinstance(value, list) and all(conforms(v,spec["items"]) for v in value)
    if kind == "number":
        return isinstance(value,(int,float)) and not isinstance(value,bool)
    if kind == "boolean":
        return isinstance(value,bool)
    return isinstance(value,str)

def parse_json_output(response, spec):
    text = "".join(c.get("text","") for c in blocks(response,"text"))
    value = json.loads(text)
    if not conforms(value,spec):
        raise RuntimeError("Model response schema mismatch")
    return value

def model_json(model, prompt, spec):
    return parse_json_output(interact(model,prompt,{"type":"text",
        "mime_type":"application/json","schema":spec}),spec)

def quote_signature(report):
    return [[a["code"],a["quote_date"],a["value"],a.get("change")] for a in report["assets"]]

def validate_inputs(payload, report, date):
    if payload["daily_summary"]["date"] != date or report["date"] != date:
        raise RuntimeError("Input date mismatch")
    expected = {"US10Y","DXY","Gold","WTI","Brent","USD/JPY","USD/TWD","USD/KRW"}
    codes = [a["code"] for a in report["assets"]]
    if set(codes) != expected or len(codes) != 8:
        raise RuntimeError("V2.2 trial requires eight valid source quotes")
    for a in report["assets"]:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}",a["quote_date"]) or a["quote_date"] > date:
            raise RuntimeError("Future or invalid source quote date")
        value = a.get("value")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise RuntimeError("Missing or invalid source quote value")

def image_bytes(response):
    images = blocks(response,"image")
    if not images:
        raise RuntimeError("No generated image")
    raw = base64.b64decode(images[0]["data"],validate=True)
    with Image.open(io.BytesIO(raw)) as im:
        im.verify()
    with Image.open(io.BytesIO(raw)) as im:
        w,h = im.size
        if max(w,h)<1800 or max(w,h)>5000 or abs(w/h-4/3)>0.04:
            raise RuntimeError("Unexpected image resolution or aspect ratio")
        out = io.BytesIO()
        im.convert("RGB").save(out,format="PNG",optimize=True)
        return out.getvalue(),w,h

def analysis_quotes(report):
    return [{k:a.get(k) for k in ("code","name","value","unit","quote_date","change","source")}
            for a in report["assets"]]

def fingerprint(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
        separators=(",",":")).encode("utf-8")).hexdigest()

def input_fingerprint(payload, report):
    # Hash actual text-model inputs, not the time at which GAS JSON was fetched.
    return fingerprint({"pricing_prompt":legacy.pricing_prompt(payload),
        "presenter_prompt":legacy.presenter_prompt({},payload),
        "quotes":analysis_quotes(report),"models":MODELS,
        "input_revision":"v2-dated-quotes-1"})

def visual_prompt_text():
    name = "visual_market_note_v23.txt" if PREVIEW_VERSION == "2.3" else "visual_market_note.txt"
    return (ROOT/"prompts"/name).read_text(encoding="utf-8")

def visual_fingerprint():
    return fingerprint({"prompt":visual_prompt_text(),"model":MODELS["image"],
        "aspect_ratio":"4:3","image_size":"2K","input_revision":"v2-dated-quotes-1"})

def candidate_matches(candidate, payload, report, date):
    if not isinstance(candidate,dict):
        return False
    if (candidate.get("date") != date or not payload.get("generated_at")
            or candidate.get("source_quotes") != quote_signature(report)
            or candidate.get("models") != MODELS):
        return False
    signature = candidate.get("input_fingerprint")
    if signature:
        if signature != input_fingerprint(payload,report):
            return False
    elif candidate.get("source_generated_at") != payload.get("generated_at"):
        return False
    return bool(candidate.get("logic",{}).get("pricing_assessment",{}).get("one_sentence_takeaway")
        and len(candidate.get("podcast",{}).get("segments",[])) >= 3)

def reusable_candidate(payload, report, date):
    if PREVIEW_VERSION != "2.3":
        return None
    for directory in ("data/v2_ai_v23","data/v2_ai"):
        try:
            candidate = read(f"{directory}/{date}.json")
        except (OSError,ValueError):
            continue
        if candidate_matches(candidate,payload,report,date):
            return candidate
    return None

def reusable_image(candidate, date):
    if not candidate or candidate.get("preview_version") != "2.3":
        return None
    # Existing verified V2.3 image is migrated only for an identical source batch.
    if candidate.get("visual_fingerprint",visual_fingerprint()) != visual_fingerprint():
        return None
    image = candidate.get("image",{})
    path = image.get("path","")
    if (image.get("status") != "ok" or not isinstance(path,str)
            or not re.fullmatch(r"assets/v2_ai/"+re.escape(date)+r"-[a-zA-Z0-9-]+\.png",path)):
        return None
    try:
        with Image.open(ROOT/path) as im:
            if im.format != "PNG" or im.size != (image.get("width"),image.get("height")):
                return None
            im.verify()
        return dict(image)
    except (OSError,ValueError):
        return None

def prime_cache():
    # One-time migration before the existing daily collector updates the timestamp.
    if PREVIEW_VERSION != "2.3":
        return
    date = read("data/latest_meta.json")["date"]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}",date):
        raise RuntimeError("Invalid date")
    payload = read(f"data/history/{date}.json")
    report = read(f"data/market_quotes/{date}.json")
    validate_inputs(payload,report,date)
    for directory in ("data/v2_ai_v23","data/v2_ai"):
        path = ROOT/directory/(date+".json")
        if not path.is_file():
            continue
        candidate = read(path.relative_to(ROOT))
        if not candidate_matches(candidate,payload,report,date):
            continue
        if not candidate.get("input_fingerprint"):
            candidate["input_fingerprint"] = input_fingerprint(payload,report)
            if directory == "data/v2_ai_v23" and reusable_image(candidate,date):
                candidate["visual_fingerprint"] = visual_fingerprint()
            legacy.write_json(path,candidate)
            print("[CACHE] Primed identical existing source batch: "+directory,flush=True)

def reusable_audio(candidate, date):
    audio = candidate.get("audio", {}) if candidate else {}
    path = audio.get("audio_file", "")
    if (audio.get("date") == date and audio.get("status") == "ok"
            and audio.get("audio_exists") is True
            and isinstance(path, str)
            and re.fullmatch(r"assets/v2_ai/" + re.escape(date) + r"-[a-zA-Z0-9-]+\.mp3", path)):
        duration = legacy.audio_duration(ROOT / path)
        if duration is not None:
            return dict(audio, duration_seconds=duration, audio_generated_this_run=False)
    return None

def main():
    date = read("data/latest_meta.json")["date"]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}",date):
        raise RuntimeError("Invalid date")
    payload = read(f"data/history/{date}.json")
    report = read(f"data/market_quotes/{date}.json")
    manifest = generate_report(payload,report,date,reusable_candidate(payload,report,date))
    output_dir = "data/v2_ai_v23" if PREVIEW_VERSION == "2.3" else "data/v2_ai"
    legacy.write_json(ROOT/output_dir/(date+".json"),manifest)

def generate_report(payload, report, date, previous=None, independent=False):
    validate_inputs(payload,report,date)
    quotes = analysis_quotes(report)
    source_note = ("\n以下是原始行情，優先於摘要中的四捨五入報價。"
        "change 為來源相鄰有效報價的差異，未必是同一交易日變動。"
        "quote_date 是來源報價日；不同日期的匯率僅作非同步驗證，"
        "不能宣稱為同日收盤反應或推斷未證實因果。不得把資料缺失解讀為持平。\n"
        + json.dumps(quotes,ensure_ascii=False))
    if independent:
        source_note += ("\n以上行情直接來自 Google Sheets 的日期校正後序列。"
            "數值為資料庫所存觀測值，不保證是最終收盤價；"
            "若舊摘要與修正後的報價日期、漲跌或方向衝突，以原始行情為準，"
            "不得沿用舊摘要的亞幣落後判斷，新聞僅作背景。")
    if previous:
        logic, podcast = previous["logic"], previous["podcast"]
        print("[PASS] Reusing analysis and presenter for identical source input",flush=True)
    else:
        schema_path = "data/macro_pricing_logic/latest.json" if independent else f"data/macro_pricing_logic/{date}.json"
        old_logic = read(schema_path)["logic"]
        logic = model_json(MODELS["pricing"],legacy.pricing_prompt(payload)+source_note,
                           schema(old_logic))
        if not logic["pricing_assessment"]["one_sentence_takeaway"].strip():
            raise RuntimeError("Empty pricing conclusion")
        print("[PASS] Carbon returned compatible JSON",flush=True)
        podcast_spec = schema({"podcast":{"title":"","summary":"","duration_target_seconds":180,
            "segments":[{"title":"","narration":"","pause_after_seconds":0.8}],
            "full_script":"","tts_notes":{"tone":"","speaking_rate":"","pause_style":"","number_reading":""}}})
        raw = model_json(MODELS["presenter"],legacy.presenter_prompt(logic,payload)+source_note,
                         podcast_spec)["podcast"]
        if len(raw["segments"])<3 or any(not s["narration"].strip() for s in raw["segments"]):
            raise RuntimeError("Presenter script incomplete")
        podcast = legacy.normalize_podcast(raw,legacy.fallback_presenter_podcast(logic,payload))
        print("[PASS] Hydrogen returned compatible podcast JSON",flush=True)
    media = ROOT / "assets/v2_ai"
    media.mkdir(parents=True,exist_ok=True)
    run_id = os.getenv("GITHUB_RUN_ID","local")
    if not re.fullmatch(r"[a-zA-Z0-9-]+",run_id):
        raise RuntimeError("Invalid run ID")
    attempt = os.getenv("GITHUB_RUN_ATTEMPT","1")
    if not attempt.isdigit():
        raise RuntimeError("Invalid run attempt")
    stem = f"{date}-{run_id}-{attempt}"
    cached_image = reusable_image(previous,date)
    image = cached_image
    if image and os.getenv("FORCE_V2_IMAGE","false").lower() != "true":
        print("[PASS] Reusing validated V2.3 image for identical input and prompt",flush=True)
    else:
        image = {"status":"failed"}
        try:
            visual = visual_prompt_text()
            visual += "\n若亞洲匯率報價日與市場資料日不同，必須標示該匯率報價日，或省略它。"
            visual += "\n市場資料日："+date+"\n"+json.dumps(logic,ensure_ascii=False)+source_note
            raw_image,w,h = image_bytes(interact(MODELS["image"],visual,
                {"type":"image","mime_type":"image/png","aspect_ratio":"4:3","image_size":"2K"}))
            path = media / (stem+".png")
            path.write_bytes(raw_image)
            image = {"status":"ok","path":str(path.relative_to(ROOT)),"width":w,"height":h}
            print(f"[PASS] Nano Banana image {w}x{h}",flush=True)
        except Exception as e:
            image["error"] = type(e).__name__ + ": " + str(e)[:160]
            if cached_image:
                image = dict(cached_image)
                print("::warning::Image regeneration failed; retained validated same-input image",flush=True)
            else:
                print("[WARN] Image trial failed; retain diagram fallback",flush=True)
    # Use the proven edge-tts implementation, isolated in a temporary root.
    # It cannot overwrite official audio or presenter records.
    reused_audio = reusable_audio(previous, date)
    if reused_audio:
        audio = reused_audio
        print("[PASS] Reusing validated audio for identical narration",flush=True)
    else:
        audio = {"date":date,"audio_exists":False,"status":"failed"}
        try:
            with tempfile.TemporaryDirectory() as folder:
                previous_root,previous_dir = legacy.ROOT,legacy.PRESENTER_DIR
                try:
                    legacy.ROOT = Path(folder)
                    legacy.PRESENTER_DIR = Path(folder)/"presenter_guides"
                    audio = legacy.maybe_generate_daily_presenter_audio(date,podcast)
                    if audio.get("audio_exists") and audio.get("status") == "ok":
                        path = media / (stem+".mp3")
                        shutil.copyfile(Path(folder)/audio["audio_file"],path)
                        audio["audio_file"] = str(path.relative_to(ROOT))
                    else:
                        audio["audio_exists"] = False
                        audio.pop("audio_file",None)
                finally:
                    legacy.ROOT,legacy.PRESENTER_DIR = previous_root,previous_dir
        except Exception:
            audio = {"date":date,"audio_exists":False,"status":"failed"}
    manifest = {"date":date,"generated_at":datetime.now(legacy.TW_TZ).isoformat(),
                "source_generated_at":payload.get("generated_at"),"source_quotes":quote_signature(report),
                "models":MODELS,"logic":logic,"podcast":podcast,"image":image,"audio":audio,
                "input_fingerprint":input_fingerprint(payload,report),
                "visual_fingerprint":visual_fingerprint()}
    manifest["preview_version"] = PREVIEW_VERSION
    print(f"[RESULT] text=ok image={image['status']} audio={audio['status']}",flush=True)
    if image["status"] != "ok" or audio["status"] != "ok":
        print("::warning::V2 AI media incomplete; same-date fallback remains available",flush=True)
    return manifest

def self_test():
    spec=schema({"x":"","rows":[{"n":1}]})
    fixture={"status":"completed","steps":[{"type":"model_output","content":[
        {"type":"text","text":'{"x":"ok","rows":[{"n":2}]}' }]}]}
    assert parse_json_output(fixture,spec)["x"]=="ok"
    assert not conforms({"x":1,"rows":[]},spec)
    assert not conforms({"x":"ok","rows":[{}]},spec)
    try:
        image_bytes({"steps":[]})
    except RuntimeError:
        pass
    else:
        raise AssertionError("missing image accepted")
    image=Image.new("RGB",(2336,1752),"white")
    stream=io.BytesIO()
    image.save(stream,format="PNG")
    data={"steps":[{"type":"model_output","content":[{"type":"image",
        "data":base64.b64encode(stream.getvalue()).decode()}]}]}
    assert image_bytes(data)[1:]==(2336,1752)
    date=read("data/latest_meta.json")["date"]
    validate_inputs(read(f"data/history/{date}.json"),read(f"data/market_quotes/{date}.json"),date)
    payload, report = read(f"data/history/{date}.json"), read(f"data/market_quotes/{date}.json")
    fixture = {"date":date,"source_generated_at":payload["generated_at"],
        "source_quotes":quote_signature(report),"models":MODELS,
        "logic":{"pricing_assessment":{"one_sentence_takeaway":"test"}},
        "podcast":{"segments":[1,2,3]},"preview_version":"2.3",
        "input_fingerprint":input_fingerprint(payload,report)}
    assert candidate_matches(fixture,payload,report,date)
    assert candidate_matches(fixture,dict(payload,generated_at="new-fetch-time"),report,date)
    changed = dict(payload,daily_summary=dict(payload["daily_summary"],headline="changed market headline"))
    assert not candidate_matches(fixture,changed,report,date)
    assert not candidate_matches(fixture,payload,report,"1900-01-01")
    modified = dict(report,assets=[dict(a) for a in report["assets"]])
    modified["assets"][0]["value"] += 1
    assert not candidate_matches(fixture,payload,modified,date)
    old = dict(fixture)
    old.pop("input_fingerprint")
    assert not candidate_matches(old,dict(payload,generated_at="wrong-batch"),report,date)
    assert reusable_audio({"audio":{"date":date,"status":"ok","audio_exists":True,
        "audio_file":"../invalid.mp3"}}, date) is None
    assert reusable_image(dict(fixture,image={"status":"ok","path":"../invalid.png"}),date) is None
    print("[PASS] Same-content cache, changed inputs, date isolation and invalid media paths")
    print("[PASS] JSON validation, image format checks, source date and eight quotes")

if __name__=="__main__":
    if "--self-test" in sys.argv:
        self_test()
    elif "--prime-cache" in sys.argv:
        prime_cache()
    else:
        main()
