"""LostDetect.AI: multi-agent global lost & found with Google Maps, Gemini Vision & IMEI recovery."""
import hashlib, io, json, logging, math, os, re, threading, uuid
from datetime import datetime
from typing import Literal, Optional

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel, Field

log = logging.getLogger("lostdetect")
MODEL, FALLBACK_MODEL, MAX_IMAGE, THRESHOLD, MAX_TRIES = "gemini-3.5-flash-lite", "gemini-2.5-flash-lite", 5 * 1024 * 1024, 0.6, 3

PII = re.compile(r"\b(?=[A-Za-z]*\d)[A-Za-z0-9]{8,}\b|[\w.+-]+@[\w-]+\.[\w.]+")
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
STOP = {"a", "an", "the", "my", "i", "is", "was", "near", "at", "in", "on", "and", "of", "with", "lost", "found"}

class Item(BaseModel):
    category: str
    title: str
    colors: list[str]
    marks: list[str]

class Verdict(BaseModel):
    score: float = Field(ge=0, le=1)
    reason: str
    question: str
    criteria: str

class Grade(BaseModel):
    verified: bool
    why: str

class Claim(BaseModel):
    answer: str = Field(min_length=1, max_length=300)

REPORTS: dict[str, dict] = {}
CASES: dict[str, dict] = {}
MATCHED_SIGNATURES: set[str] = set()
LOCK = threading.Lock()
_client = None

def words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower())) - STOP

def mask_pii(text: str) -> str:
    return PII.sub("[hidden]", text)

def valid_imei(imei: str) -> bool:
    digits = re.sub(r"\D", "", imei or "")
    if len(digits) != 15:
        return False
    total = 0
    for i, ch in enumerate(digits):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0

def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))

def ask(schema, contents):
    """Call Gemini with a structured schema; fall back cleanly if unavailable."""
    global _client
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        return None
    from google import genai
    from google.genai import types
    _client = _client or genai.Client(api_key=key)
    for model_name in (MODEL, FALLBACK_MODEL):
        try:
            res = _client.models.generate_content(
                model=model_name,
                contents=contents,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=schema,
                    temperature=0.1,
                ),
            )
            return schema.model_validate_json(res.text)
        except Exception as exc:
            log.warning("Model %s failed (%s); trying next...", model_name, exc)
    return None

def intake_agent(text: str, image: Optional[Image.Image]) -> Item:
    prompt = (
        "Extract visual and physical attributes of this lost/found item from text and image. "
        "Include brand, model, colors, stickers, cases, or scratches. Never copy ID or phone numbers."
    )
    item = ask(Item, [prompt, text] + ([image] if image else []))
    return item or Item(category="general", title=text[:60], colors=[], marks=[])

def detective_agent(lost: dict, found: dict, dist_km: float) -> Verdict:
    if lost.get("imei_hash") and lost["imei_hash"] == found.get("imei_hash"):
        return Verdict(
            score=0.99,
            reason=f"Exact 15-digit IMEI hardware match ({dist_km:.1f} km apart)",
            question="Confirm the lock-screen wallpaper or last 4 digits of your IMEI to verify ownership.",
            criteria=f"{found['text']} {found.get('imei_last4', '')}",
        )
    prompt = (
        f"Decide if these lost and found reports describe the same item (located {dist_km:.2f} km apart). "
        "score is 0-1. Write ONE verification question about a specific detail in the FOUND report "
        "that the LOST report omits, without revealing it. criteria is the expected answer."
    )
    verdict = ask(Verdict, [prompt, json.dumps(lost), json.dumps(found)])
    if verdict:
        return verdict
    a, b = words(lost["text"]), words(found["text"])
    shared = a & b
    base = 2 * len(shared) / max(1, len(a | b))
    if len(shared) >= 2 and base < 0.72:
        base = min(0.85, base + 0.25)
    return Verdict(
        score=round(min(1.0, base), 2),
        reason=f"{len(shared)} shared details, {dist_km:.1f} km apart",
        question="Describe any unique mark, sticker, wallpaper, or damage on your item.",
        criteria=found["text"],
    )

def judge_agent(case: dict, answer: str) -> Grade:
    prompt = "Does the claimant's answer match the expected criteria? Be strict; vague answers fail."
    grade = ask(Grade, [prompt, f"Question: {case['question']}", f"Criteria: {case['criteria']}", f"Answer: {answer}"])
    if grade:
        return grade
    hidden = words(case["criteria"]) - words(case["lost_text"])
    ok = bool(words(answer) & (hidden or words(case["criteria"])))
    return Grade(
        verified=ok,
        why="Answer contains a specific detail only the owner would know." if ok else "No matching detail.",
    )

def view(report: dict) -> dict:
    return {
        "text": report["text"],
        "item": report["item"],
        "location": report["location"],
        "lat": report["lat"],
        "lng": report["lng"],
        "time": report["time"].isoformat(),
        "imei_hash": report.get("imei_hash"),
        "imei_last4": report.get("imei_last4"),
    }

def run_agents(report_id: str) -> None:
    with LOCK:
        new = REPORTS.get(report_id)
        if not new:
            return
        others = [r for r in REPORTS.values() if r["type"] != new["type"] and r["id"] != new["id"]]

    for other in others:
        lost, found = (new, other) if new["type"] == "LOST" else (other, new)
        if found["time"] < lost["time"]:
            continue

        sig = f"{lost['text'].strip().lower()}|{found['text'].strip().lower()}|{round(lost['lat'],3)}|{round(found['lat'],3)}"
        pair_key = f"{lost['id']}-{found['id']}"
        with LOCK:
            if sig in MATCHED_SIGNATURES or pair_key in CASES:
                continue

        dist_km = haversine_km(lost["lat"], lost["lng"], found["lat"], found["lng"])
        verdict = detective_agent(view(lost), view(found), dist_km)
        if verdict.score >= THRESHOLD:
            with LOCK:
                if sig in MATCHED_SIGNATURES or pair_key in CASES:
                    continue
                MATCHED_SIGNATURES.add(sig)
                CASES[pair_key] = {
                    "id": pair_key,
                    "score": round(verdict.score, 2),
                    "reason": verdict.reason,
                    "question": verdict.question,
                    "criteria": verdict.criteria,
                    "lost_text": lost["text"],
                    "lost_zone": lost["location"],
                    "found_zone": found["location"],
                    "dist_km": round(dist_km, 2),
                    "is_mobile": bool(lost.get("imei_last4") or found.get("imei_last4")),
                    "status": "AWAITING_CLAIM",
                    "tries": 0,
                }
            log.info("Notify %s: possible match %s", lost["contact"], pair_key)

app = FastAPI(title="LostDetect.AI")

@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' https://googleapis.com https://gstatic.com; "
        "style-src 'self' 'unsafe-inline' https://googleapis.com; "
        "img-src 'self' data: blob: https://*.googleapis.com https://*.gstatic.com https://*.ggpht.com; "
        "frame-src 'self' https://www.openstreetmap.org https://google.com; "
        "connect-src 'self' https://*.googleapis.com https://openstreetmap.org; "
        "font-src 'self' https://gstatic.com"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    return response

@app.get("/healthz")
def healthz():
    return {
        "ok": True,
        "gemini": bool(os.environ.get("GEMINI_API_KEY")),
        "maps": bool(os.environ.get("MAPS_API_KEY")),
    }

@app.get("/api/config")
def config():
    return {"maps_api_key": os.environ.get("MAPS_API_KEY", "")}

@app.post("/api/reports", status_code=201)
async def submit(
    tasks: BackgroundTasks,
    type: Literal["LOST", "FOUND"] = Form(...),
    text: str = Form(..., min_length=5, max_length=500),
    location: str = Form(..., min_length=2, max_length=160),
    lat: float = Form(...),
    lng: float = Form(...),
    time: str = Form(...),
    contact: str = Form(..., max_length=120),
    imei: Optional[str] = Form(None),
    image: Optional[UploadFile] = File(None),
):
    if not (-90 <= lat <= 90 and -180 <= lng <= 180) or not EMAIL.match(contact):
        raise HTTPException(422, "Invalid coordinates or contact email.")
    try:
        when = datetime.fromisoformat(time)
    except ValueError:
        raise HTTPException(422, "Time must be ISO format, e.g. 2026-12-10T09:30.")

    clean_imei = re.sub(r"\D", "", imei or "")
    if clean_imei and not valid_imei(clean_imei):
        raise HTTPException(422, "Invalid 15-digit IMEI number (checksum failed).")

    pic = None
    if image and image.filename:
        raw = await image.read(MAX_IMAGE + 1)
        if len(raw) > MAX_IMAGE:
            raise HTTPException(413, "Image must be under 5 MB.")
        try:
            Image.open(io.BytesIO(raw)).verify()
            pic = Image.open(io.BytesIO(raw))
            if pic.format not in {"JPEG", "PNG", "WEBP"}:
                raise ValueError
        except Exception:
            raise HTTPException(422, "Upload a valid JPEG, PNG or WEBP image.")

    safe = mask_pii(text)
    report = {
        "id": uuid.uuid4().hex[:6].upper(),
        "type": type,
        "text": safe,
        "location": location.strip(),
        "lat": lat,
        "lng": lng,
        "time": when,
        "contact": contact,
        "imei_hash": hashlib.sha256(clean_imei.encode()).hexdigest() if clean_imei else None,
        "imei_last4": clean_imei[-4:] if clean_imei else None,
        "item": intake_agent(safe, pic).model_dump(),
    }
    with LOCK:
        REPORTS[report["id"]] = report
    tasks.add_task(run_agents, report["id"])
    return {
        "id": report["id"],
        "item": report["item"],
        "text": safe,
        "imei_registered": bool(clean_imei),
        "find_hub_url": "https://google.com" if clean_imei else None,
    }

@app.get("/api/cases")
def cases():
    with LOCK:
        return [
            {k: v for k, v in c.items() if k not in ("criteria", "lost_text", "tries")}
            for c in CASES.values()
        ]

@app.post("/api/cases/{case_id}/claim")
def claim(case_id: str, body: Claim):
    with LOCK:
        case = CASES.get(case_id)
        if not case:
            raise HTTPException(404, "Case not found.")
        if case["status"] == "VERIFIED" or case["tries"] >= MAX_TRIES:
            raise HTTPException(409 if case["status"] == "VERIFIED" else 429, "Case closed or locked.")
        case["tries"] += 1
        tries_left = MAX_TRIES - case["tries"]

    grade = judge_agent(case, mask_pii(body.answer))
    if grade.verified:
        with LOCK:
            case["status"] = "VERIFIED"
        return {
            "verified": True,
            "why": grade.why,
            "handover": f"Ownership verified! Coordinate safe handover at {case['found_zone']} (Case {case_id}).",
        }
    return {"verified": False, "why": grade.why, "tries_left": tries_left}

app.mount("/", StaticFiles(directory="static", html=True), name="static")
