"""Manual, isolated V2.2 model trial. Never writes V1/V2.1 data."""
import base64
import io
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

def main():
    date = read("data/latest_meta.json")["date"]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}",date):
        raise RuntimeError("Invalid date")
    payload = read(f"data/history/{date}.json")
    report = read(f"data/market_quotes/{date}.json")
    validate_inputs(payload,report,date)
    quotes = [{k:a.get(k) for k in ("code","name","value","unit","quote_date","change","source")}
              for a in report["assets"]]
    source_note = ("\n以下是原始行情，優先於摘要中的四捨五入報價。"
        "change 為來源相鄰有效報價的差異，未必是同一交易日變動。"
        "quote_date 是來源報價日；不同日期的匯率僅作非同步驗證，"
        "不能宣稱為同日收盤反應或推斷未證實因果。不得把資料缺失解讀為持平。\n"
        + json.dumps(quotes,ensure_ascii=False))
    old_logic = read(f"data/macro_pricing_logic/{date}.json")["logic"]
    logic = model_json(MODELS["pricing"],legacy.pricing_prompt(payload)+source_note,
                       schema(old_logic))
    if not logic["pricing_assessment"]["one_sentence_takeaway"].strip():
        raise RuntimeError("Empty pricing conclusion")
    print("[PASS] Carbon returned compatible JSON",flush=True)
    podcast_spec = schema({"title":"","summary":"","duration_target_seconds":180,
        "segments":[{"title":"","narration":"","pause_after_seconds":0.8}],
        "full_script":"","tts_notes":{}})
    # The existing prompt describes a podcast wrapper; explicitly request bare object.
    raw = model_json(MODELS["presenter"],legacy.presenter_prompt(logic,payload)+source_note+
        "\n輸出 podcast 物件本身，不加外層 podcast 欄位。",podcast_spec)
    if len(raw["segments"])<3 or any(not s["narration"].strip() for s in raw["segments"]):
        raise RuntimeError("Presenter script incomplete")
    podcast = legacy.normalize_podcast(raw,legacy.fallback_presenter_podcast(logic,payload))
    print("[PASS] Hydrogen returned compatible podcast JSON",flush=True)
    media = ROOT / "assets/v2_ai"
    media.mkdir(parents=True,exist_ok=True)
    run_id = os.getenv("GITHUB_RUN_ID","local")
    if not re.fullmatch(r"[a-zA-Z0-9-]+",run_id):
        raise RuntimeError("Invalid run ID")
    stem = f"{date}-{run_id}"
    image = {"status":"failed"}
    try:
        visual = (ROOT/"prompts/visual_market_note.txt").read_text(encoding="utf-8")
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
        print("[WARN] Image trial failed; retain diagram fallback",flush=True)
    # Use the proven edge-tts implementation, isolated in a temporary root.
    # It cannot overwrite official audio or presenter records.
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
                "models":MODELS,"logic":logic,"podcast":podcast,"image":image,"audio":audio}
    # Publish manifest only after both text stages succeed.
    legacy.write_json(ROOT/"data/v2_ai"/(date+".json"),manifest)
    print(f"[RESULT] text=ok image={image['status']} audio={audio['status']}",flush=True)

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
    print("[PASS] JSON validation, image format checks, source date and eight quotes")

if __name__=="__main__":
    if "--self-test" in sys.argv:
        self_test()
    else:
        main()
