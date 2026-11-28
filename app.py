"""GenAI-powered Winter Smog & Urban Air Pollution Assistant.

Works in two modes:
  1. LIVE GENAI  - set GEMINI_API_KEY (Google) or OPENAI_API_KEY to get
                   personalised suggestions and chat from a live model.
  2. SMART LOCAL - with no key, a built-in recommendation engine produces
                   location- and lifestyle-aware advice (demo / offline mode).

Air quality comes from Open-Meteo (free, no key required):
  - Geocoding:  https://geocoding-api.open-meteo.com/v1/search
  - Air quality: https://air-quality-api.open-meteo.com/v1/air-quality
"""

import os
import json
import re
import requests
from flask import Flask, render_template, request, jsonify


def load_env_file():
    """Tiny .env loader so users can paste keys without extra packages."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(path):
        return
    try:
        with open(path, encoding="utf-8") as handle:
            for raw in handle:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key:
                    os.environ.setdefault(key, value)
    except OSError as exc:
        print(f"[env] {exc}")


load_env_file()

app = Flask(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
OPENAI_ENDPOINT = "https://api.openai.com/v1/chat/completions"

# Google Gemini (recommended if you have a Google AI Studio key)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")
GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models"

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
AIRQUALITY_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"

# Fallback PM2.5 values (µg/m³) used only if the live API is unreachable.
MOCK_PM25 = {
    "delhi": 240, "new delhi": 240, "gurugram": 210, "noida": 200,
    "lucknow": 190, "kanpur": 205, "patna": 195, "kolkata": 150,
    "mumbai": 120, "pune": 95, "ahmedabad": 130, "jaipur": 160,
    "beijing": 160, "shanghai": 85, "seoul": 55, "tokyo": 25,
    "lahore": 230, "karachi": 150, "dhaka": 190, "kathmandu": 170,
    "mexico city": 110, "los angeles": 35, "new york": 18,
    "london": 22, "paris": 20, "berlin": 18, "madrid": 24,
    "sao paulo": 55, "johannesburg": 45, "cairo": 120, "tehran": 140,
}


# ---------------------------------------------------------------------------
# Air quality helpers
# ---------------------------------------------------------------------------
def geocode_city(city: str):
    """Resolve a city name to coordinates + country using Open-Meteo."""
    try:
        resp = requests.get(
            GEOCODE_URL,
            params={"name": city, "count": 1, "language": "en", "format": "json"},
            timeout=8,
        )
        resp.raise_for_status()
        results = resp.json().get("results") or []
        if results:
            top = results[0]
            return {
                "name": top.get("name", city.title()),
                "country": top.get("country", ""),
                "admin": top.get("admin1", ""),
                "latitude": top.get("latitude"),
                "longitude": top.get("longitude"),
            }
    except Exception as exc:  # network / parsing issues
        print(f"[geocode] {exc}")
    return None


def aqi_category(aqi):
    """Map a US AQI value to a label + colour + health guidance."""
    if aqi is None:
        return {"label": "Unknown", "color": "#8a8a8a", "advice": "Air quality data is unavailable right now."}
    if aqi <= 50:
        return {"label": "Good", "color": "#2e7d32", "advice": "Air is clean — outdoor activity is fine for everyone."}
    if aqi <= 100:
        return {"label": "Moderate", "color": "#f9a825", "advice": "Sensitive groups should watch for symptoms during long outdoor activity."}
    if aqi <= 150:
        return {"label": "Unhealthy for Sensitive Groups", "color": "#ef6c00", "advice": "Children, older adults and people with heart/lung conditions should limit outdoor exertion."}
    if aqi <= 200:
        return {"label": "Unhealthy", "color": "#c62828", "advice": "Everyone should reduce outdoor exertion; sensitive groups should stay indoors where possible."}
    if aqi <= 300:
        return {"label": "Very Unhealthy", "color": "#6a1b9a", "advice": "Avoid outdoor activity. Keep windows closed and run a purifier in the main room."}
    return {"label": "Hazardous", "color": "#4e0d0d", "advice": "Emergency conditions — stay indoors, seal gaps, and protect vulnerable family members."}


def fetch_air_quality(location):
    """Fetch live PM2.5 / US AQI for a location dict, with graceful fallback."""
    if not location:
        return None

    try:
        resp = requests.get(
            AIRQUALITY_URL,
            params={
                "latitude": location["latitude"],
                "longitude": location["longitude"],
                "current": "pm2_5,pm10,us_aqi",
                "timezone": "auto",
            },
            timeout=8,
        )
        resp.raise_for_status()
        current = resp.json().get("current") or {}
        pm25 = current.get("pm2_5")
        us_aqi = current.get("us_aqi")
        pm10 = current.get("pm10")

        # Open-Meteo can return null for a few hours; fall back to a PM2.5 estimate.
        if us_aqi is None and pm25 is not None:
            us_aqi = estimate_us_aqi(pm25)

        if pm25 is not None or us_aqi is not None:
            return {
                "pm25": round(pm25, 1) if pm25 is not None else None,
                "pm10": round(pm10, 1) if pm10 is not None else None,
                "us_aqi": round(us_aqi) if us_aqi is not None else None,
                "source": "Open-Meteo live",
            }
    except Exception as exc:
        print(f"[airquality] {exc}")

    # Offline fallback by city name.
    key = (location.get("name") or "").lower().strip()
    pm25 = MOCK_PM25.get(key)
    if pm25 is not None:
        return {
            "pm25": pm25,
            "pm10": None,
            "us_aqi": estimate_us_aqi(pm25),
            "source": "Offline reference data",
        }
    return None


def estimate_us_aqi(pm25):
    """Very small PM2.5 -> US AQI approximation for fallback display."""
    breakpoints = [
        (0.0, 12.0, 0, 50), (12.1, 35.4, 51, 100),
        (35.5, 55.4, 101, 150), (55.5, 150.4, 151, 200),
        (150.5, 250.4, 201, 300), (250.5, 500.4, 301, 500),
    ]
    for c_lo, c_hi, i_lo, i_hi in breakpoints:
        if c_lo <= pm25 <= c_hi:
            return round((i_hi - i_lo) / (c_hi - c_lo) * (pm25 - c_lo) + i_lo)
    return 500 if pm25 > 500 else 0


# ---------------------------------------------------------------------------
# Local recommendation engine (used when OpenAI is not configured)
# ---------------------------------------------------------------------------
def local_suggestions(city, aqi_info, lifestyle_text):
    """Return structured, tailored advice without any external LLM.

    Every item contains a qualitative explanation of its direct impact,
    matching the product requirement.
    """
    aqi = (aqi_info or {}).get("us_aqi")
    pm25 = (aqi_info or {}).get("pm25")
    cat = aqi_category(aqi)
    low = lifestyle_text.lower()

    has_kids = any(w in low for w in ["kid", "child", "school", "baby", "toddler", "family"])
    has_pets = any(w in low for w in ["pet", "dog", "cat"])
    commutes_car = any(w in low for w in ["car", "drive", "suv", "commute"])
    uses_gas = any(w in low for w in ["gas", "lpg", "stove", "wood", "coal", "biomass", "heater"])
    works_home = any(w in low for w in ["work from home", "wfh", "remote", "home"])
    elderly = any(w in low for w in ["elder", "grandparent", "senior", "asthma", "copd", "heart"])

    heavy = aqi is None or aqi > 150
    moderate = aqi is not None and 100 < aqi <= 150
    clean = aqi is not None and aqi <= 100

    # ---- 1. Low-emission daily routine --------------------------------
    routine = []
    if heavy:
        routine.append({
            "title": "Shift outdoor time to a clean-air window",
            "detail": "Keep errands, walks and school runs to late morning (roughly 10 am–1 pm) when the inversion layer often lifts. Move exercise indoors on very smoggy days.",
            "impact": "Less time breathing peak particulate matter means noticeably less irritation for lungs, eyes and throat — especially for children.",
        })
    elif moderate:
        routine.append({
            "title": "Choose midday for outdoor activity",
            "detail": "Plan walks, play and errands around midday, and keep vigorous exercise shorter in the early morning and evening.",
            "impact": "Avoiding the worst hours cuts the dose of particles your family inhales without giving up fresh air entirely.",
        })
    else:
        routine.append({
            "title": "Keep the active routine, add a smog check",
            "detail": "Outdoor activity is fine today. Check the AQI each morning before longer outings, and keep a mask handy for sudden changes.",
            "impact": "A 30-second daily check helps you catch bad-air days before exposure, so good habits stay consistent.",
        })

    if commutes_car:
        routine.append({
            "title": "Turn the commute into a cleaner trip",
            "detail": "Carpool or combine errands into one loop, keep tyres inflated, and switch off the engine while waiting at pickups.",
            "impact": "Fewer cold starts and shorter idling directly reduce the exhaust your family and neighbours breathe at street level.",
        })
    else:
        routine.append({
            "title": "Walk the quiet streets, not the main road",
            "detail": "For short trips, choose side streets and parks away from traffic; if you drive, park once and walk the last stretch.",
            "impact": "Pollutant levels fall sharply even one street away from heavy traffic, so the same trip becomes a lighter exposure.",
        })

    if has_kids:
        routine.append({
            "title": "Make the school run a clean-air habit",
            "detail": "Walk or cycle with children on low-traffic routes when air is moderate; on heavy smog days, drive with windows up and recirculation on, then wash hands and faces on arrival.",
            "impact": "Children breathe faster and take in more air per kilogram, so small changes on the school run protect them disproportionately.",
        })

    if elderly:
        routine.append({
            "title": "Plan a protected indoor day for vulnerable adults",
            "detail": "Keep the cleanest room set up with a purifier or fan-filter, and schedule phone check-ins instead of outdoor visits on bad days.",
            "impact": "Reducing peak exposure is the single most effective step for people with asthma, COPD or heart conditions.",
        })

    # ---- 2. Indoor air-quality hacks ----------------------------------
    indoor = [
        {
            "title": "Close windows at the right time — and ventilate smartly",
            "detail": "Keep street-facing windows shut during morning and evening traffic peaks. Open opposite-side windows for 5–10 minutes when the AQI dips.",
            "impact": "Short cross-ventilation refreshes stale indoor air while avoiding the long, low-level seepage that lets particles settle on surfaces.",
        },
        {
            "title": "Build a low-cost clean-air corner",
            "detail": "Put a HEPA purifier (sized to the room) or a box-fan + MERV-13 filter in the room where the family sleeps. Run it on medium overnight.",
            "impact": "Cleaning the air in one bedroom gives the deepest, longest exposure reduction — most people spend 7–9 hours there.",
        },
        {
            "title": "Wet-clean instead of dry-dusting",
            "detail": "Wipe surfaces with a damp cloth and mop floors weekly; avoid brooms, dry dusters and aerosol sprays that re-suspend particles.",
            "impact": "Wet cleaning removes settled dust instead of launching it back into the air your family breathes.",
        },
    ]

    if has_pets:
        indoor.append({
            "title": "Wipe paws and coats at the door",
            "detail": "Keep a damp towel by the entrance and wipe pets after walks, especially on smoggy days.",
            "impact": "Pets carry settled dust and pollen indoors; a 20-second wipe keeps that load out of beds and carpets.",
        })
    if uses_gas:
        indoor.append({
            "title": "Vent the kitchen every time you cook",
            "detail": "Run the exhaust fan or open a window while cooking with gas, and use the back burner where possible.",
            "impact": "Gas cooking releases nitrogen dioxide and fine particles; good ventilation keeps that spike out of the living space.",
        })
    if works_home:
        indoor.append({
            "title": "Protect your work-from-home air",
            "detail": "Keep the home office door closed during peak traffic, run a purifier near your desk, and take breaks in the cleanest room.",
            "impact": "A cleaner workspace lowers the afternoon headache and fatigue that often come with long indoor exposure.",
        })

    # ---- 3. Sustainable alternatives ----------------------------------
    sustainable = [
        {
            "title": "Replace one car trip with a shared or active trip",
            "detail": "Try public transport, carpooling, cycling or walking for one regular trip per week.",
            "impact": "Each avoided car trip removes tailpipe particles at street level — the air your neighbours and children actually breathe.",
        },
        {
            "title": "Switch to low-VOC, fragrance-free cleaning",
            "detail": "Choose unscented, plant-based or DIY vinegar-and-baking-soda cleaners instead of aerosol sprays.",
            "impact": "Fewer volatile chemicals indoors means less eye and throat irritation, and no secondary aerosols forming in your home.",
        },
        {
            "title": "Upgrade the way you heat and cook",
            "detail": "Service gas appliances yearly, avoid burning wood or coal indoors, and consider an induction cooktop when replacing a stove.",
            "impact": "Cleaner combustion directly cuts the fine particles and nitrogen oxides that build up in tightly sealed winter homes.",
        },
    ]

    if commutes_car:
        sustainable.append({
            "title": "Make your next vehicle electric or smaller",
            "detail": "When it is time to replace the car, compare a hybrid or EV, or downsize to a smaller vehicle for daily errands.",
            "impact": "Tailpipe emissions drop immediately at the kerb, improving local air for everyone on the same street.",
        })
    if has_kids:
        sustainable.append({
            "title": "Start a classroom clean-air project",
            "detail": "Ask the school to site the playground away from drop-off traffic and to plant a hedge or green screen along the road edge.",
            "impact": "Vegetation and distance from idling cars measurably lower the pollution children breathe during playtime.",
        })

    note = None
    if GEMINI_API_KEY or OPENAI_API_KEY:
        note = "A GenAI key is configured — live GenAI was attempted."
    else:
        note = ("Running in smart local mode. Add GEMINI_API_KEY (or OPENAI_API_KEY) to enable "
                "live GenAI wording and extra personalisation.")

    return {
        "mode": "local",
        "provider": "local",
        "model": "rule-based engine",
        "note": note,
        "headline": f"Tailored for {city}" + (f" · AQI {aqi} ({cat['label']})" if aqi else ""),
        "categories": [
            {"id": "routine", "icon": "🚶", "title": "Low-emission daily routine", "items": routine},
            {"id": "indoor", "icon": "🏠", "title": "Indoor air-quality hacks", "items": indoor},
            {"id": "sustainable", "icon": "🌱", "title": "Sustainable alternatives", "items": sustainable},
        ],
    }


# ---------------------------------------------------------------------------
# OpenAI / GenAI path
# ---------------------------------------------------------------------------
def build_prompt(city, country, aqi_info, lifestyle_text):
    aqi = (aqi_info or {}).get("us_aqi")
    pm25 = (aqi_info or {}).get("pm25")
    cat = aqi_category(aqi)
    return f"""You are a practical, warm GenAI assistant for families and communities coping with severe winter smog and urban air pollution.

Location: {city}{', ' + country if country else ''}
Air quality: US AQI {aqi if aqi is not None else 'unknown'} ({cat['label']}), PM2.5 {pm25 if pm25 is not None else 'unknown'} µg/m³.
Lifestyle / household context: {lifestyle_text or 'not provided'}

Return ONLY valid JSON in this exact shape:
{{
  "headline": "short personalised headline",
  "categories": [
    {{
      "id": "routine",
      "icon": "🚶",
      "title": "Low-emission daily routine",
      "items": [{{"title": "...", "detail": "...", "impact": "..."}}]
    }},
    {{
      "id": "indoor",
      "icon": "🏠",
      "title": "Indoor air-quality hacks",
      "items": [{{"title": "...", "detail": "...", "impact": "..."}}]
    }},
    {{
      "id": "sustainable",
      "icon": "🌱",
      "title": "Sustainable alternatives",
      "items": [{{"title": "...", "detail": "...", "impact": "..."}}]
    }}
  ]
}}

Rules:
- 3–4 items per category.
- Be specific to the location, AQI and household context.
- Each "impact" must explain the DIRECT effect of that choice in qualitative terms (e.g., "less particulate matter reaches deep lung tissue", "cuts kerbside exhaust for children walking to school"). Do NOT invent precise numeric reductions.
- Avoid medical diagnosis. Include a gentle nudge to follow local health advisories for vulnerable people.
- Keep language simple and family-friendly.
"""


def valid_plan(data):
    """Guard against malformed model output before we send it to the UI."""
    if not isinstance(data, dict):
        return False
    categories = data.get("categories")
    if not isinstance(categories, list) or not categories:
        return False
    for cat in categories:
        if not isinstance(cat, dict):
            return False
        items = cat.get("items")
        if not isinstance(items, list) or not items:
            return False
        for item in items:
            if not isinstance(item, dict):
                return False
            if not item.get("title") or not item.get("detail") or not item.get("impact"):
                return False
    return True


def gemini_generate(system_prompt, messages, json_mode=False):
    """Call the Google Gemini REST API and return plain text, or None on failure."""
    if not GEMINI_API_KEY:
        return None

    contents = []
    for msg in messages:
        role = "model" if msg.get("role") == "assistant" else "user"
        text = (msg.get("content") or "").strip()
        if text:
            contents.append({"role": role, "parts": [{"text": text}]})

    if not contents:
        return None

    generation_config = {
        "temperature": 0.6,
        "maxOutputTokens": 3072,
    }
    if json_mode:
        generation_config["responseMimeType"] = "application/json"

    body = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": contents,
        "generationConfig": generation_config,
    }

    try:
        # Send the key in a header, never in the URL, so it cannot leak into logs.
        resp = requests.post(
            f"{GEMINI_ENDPOINT}/{GEMINI_MODEL}:generateContent",
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": GEMINI_API_KEY,
            },
            json=body,
            timeout=35,
        )
        resp.raise_for_status()
        data = resp.json()
        candidates = data.get("candidates") or []
        if not candidates:
            print(f"[gemini] no candidates: {data.get('promptFeedback')}")
            return None
        parts = (candidates[0].get("content") or {}).get("parts") or []
        text = "".join(part.get("text", "") for part in parts).strip()
        return text or None
    except requests.exceptions.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else "?"
        detail = ""
        if exc.response is not None:
            try:
                detail = exc.response.text[:300].replace("\n", " ")
            except Exception:
                detail = ""
        print(f"[gemini] HTTP {status}: {detail}")
        return None
    except Exception as exc:
        print(f"[gemini] {type(exc).__name__}: {str(exc)[:200]}")
        return None


def gemini_suggestions(city, country, aqi_info, lifestyle_text):
    """Use Gemini for the structured clean-air plan."""
    prompt = build_prompt(city, country, aqi_info, lifestyle_text)
    text = gemini_generate(
        "You are a concise, practical air-quality assistant. Reply with JSON only.",
        [{"role": "user", "content": prompt}],
        json_mode=True,
    )
    if not text:
        print("[gemini] plan: empty response")
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        print(f"[gemini] plan: JSON parse failed ({exc})")
        return None
    if not valid_plan(data):
        print("[gemini] plan: validation failed")
        return None
    data["mode"] = "genai"
    data["provider"] = "gemini"
    data["model"] = GEMINI_MODEL
    data["note"] = f"Generated live with Google {GEMINI_MODEL}."
    return data


def gemini_chat(messages, context):
    """Use Gemini for the conversational assistant."""
    return gemini_generate(build_chat_system(context), messages, json_mode=False)


def genai_suggestions(city, country, aqi_info, lifestyle_text):
    """Try Gemini first, then OpenAI, then return None for the local engine."""
    if GEMINI_API_KEY:
        result = gemini_suggestions(city, country, aqi_info, lifestyle_text)
        if result:
            return result
    if OPENAI_API_KEY:
        return openai_suggestions(city, country, aqi_info, lifestyle_text)
    return None


def genai_chat(messages, context):
    """Try Gemini first, then OpenAI. Returns (reply, provider)."""
    if GEMINI_API_KEY:
        reply = gemini_chat(messages, context)
        if reply:
            return reply, "gemini"
    if OPENAI_API_KEY:
        reply = openai_chat(messages, context)
        if reply:
            return reply, "openai"
    return None, "local"


def openai_suggestions(city, country, aqi_info, lifestyle_text):
    """Call OpenAI and return structured JSON, or None on any failure."""
    if not OPENAI_API_KEY:
        return None
    try:
        resp = requests.post(
            OPENAI_ENDPOINT,
            headers={
                "Authorization": f"Bearer {OPENAI_API_KEY}",
                "Content-Type": "application/json",
            },
            json={
                "model": OPENAI_MODEL,
                "messages": [
                    {"role": "system", "content": "You are a concise, practical air-quality assistant. Reply with JSON only."},
                    {"role": "user", "content": build_prompt(city, country, aqi_info, lifestyle_text)},
                ],
                "temperature": 0.6,
                "response_format": {"type": "json_object"},
            },
            timeout=25,
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        data = json.loads(content)
        data["mode"] = "genai"
        data["provider"] = "openai"
        data["model"] = OPENAI_MODEL
        data["note"] = f"Generated live with {OPENAI_MODEL}."
        return data
    except Exception as exc:
        print(f"[openai] {exc}")
        return None


# ---------------------------------------------------------------------------
# Conversational assistant
# ---------------------------------------------------------------------------
def build_chat_system(context):
    city = (context.get("city") or "the user's area").strip()
    aqi = context.get("aqi")
    label = context.get("aqiLabel") or "unknown"
    pm25 = context.get("pm25")
    lifestyle = (context.get("lifestyle") or "").strip()

    return f"""You are SmogSense, a friendly, practical assistant helping families and communities deal with winter smog and urban air pollution.

Current context:
- Location: {city}
- US AQI: {aqi if aqi is not None else 'unknown'} ({label})
- PM2.5: {pm25 if pm25 is not None else 'unknown'} µg/m³
- Household/lifestyle notes: {lifestyle or 'not provided'}

Rules:
- Reply in plain text. Do not use Markdown tables or code blocks. You may use short bullet lines beginning with "•".
- Keep answers concise: 3–6 sentences or a short bullet list.
- Be specific to the location, AQI and household context.
- For each recommendation, briefly explain the DIRECT qualitative impact (e.g. "less particulate matter reaches deep lung tissue", "cuts kerbside exhaust for children").
- Do not invent precise numeric health improvements.
- Do not diagnose. For severe symptoms or emergencies, tell the user to contact a medical professional or local emergency services.
- Mention local health advisories where relevant.
- If the user asks something unrelated to air quality, health, weather or sustainability, gently steer back to how you can help.
"""


def local_chat_reply(messages, context):
    """Rule-based chat fallback so the assistant works without an API key."""
    last = ""
    for msg in reversed(messages):
        if msg.get("role") == "user":
            last = msg.get("content", "")
            break
    text = last.lower().strip()
    city = (context.get("city") or "your area").strip()
    aqi = context.get("aqi")
    label = context.get("aqiLabel") or "unknown"
    lifestyle = (context.get("lifestyle") or "").lower()

    if aqi is not None:
        aqi_intro = f"Live air quality for {city}: US AQI {aqi} ({label}). "
    else:
        aqi_intro = (f"I don't have live AQI for {city} yet. Enter your city in the main form and generate a plan, "
                     "then I can use that context. ")

    if re.search(r"\b(hi|hello|hey|namaste|good morning|good evening)\b", text):
        return ("Hi! I'm SmogSense. I can help with smog-safe routines, indoor air, masks, purifiers, "
                "school runs, commuting and sustainable swaps. Tell me your city or ask something like "
                "'Is it safe to run outside?' or 'How do I choose a purifier?'")

    if any(w in text for w in ["mask", "n95", "kn95", "respirator"]):
        return (aqi_intro + "For smog, a well-fitted N95 or KN95 is the best everyday choice. "
                "It should seal around the nose and cheeks with no gaps; a loose surgical mask filters far less. "
                "Wear it for commutes, school pickups and busy streets, and replace it when damp or dirty.\n\n"
                "Direct impact: a good seal keeps fine particles out of the deep lungs instead of letting them slip around the edges. "
                "Children should use child-sized masks and be supervised.")

    if any(w in text for w in ["purifier", "hepa", "filter", "air cleaner"]):
        return (aqi_intro + "Choose a HEPA purifier sized for the room and run it in the bedroom overnight on medium. "
                "Keep windows closed while it runs, place it away from curtains, and avoid ozone-generating 'ionic' devices. "
                "A box fan with a MERV-13 filter is a low-cost backup.\n\n"
                "Direct impact: filtering the room where your family sleeps gives the longest, deepest reduction in inhaled particles. "
                "Clean the pre-filter monthly so airflow stays strong.")

    if "plant" in text or "plants" in text:
        return ("Plants are lovely for wellbeing, but they do not meaningfully remove PM2.5 from a room. "
                "A HEPA purifier or a box-fan filter will do far more on a smoggy day. Keep plants if you enjoy them, "
                "but don't rely on them for clean air.\n\n"
                "Direct impact: real filtration removes fine particles; plants mainly improve how the room feels.")

    if "humidifier" in text or "humidity" in text:
        return ("A humidifier can ease dry throat irritation but does not remove PM2.5. Keep indoor humidity around 30–50%; "
                "higher levels encourage mould and dust mites. Use distilled water and clean the tank regularly.\n\n"
                "Direct impact: comfortable humidity helps your airways feel less irritated, while filtration is what actually lowers particle levels.")

    if any(w in text for w in ["ventilat", "window", "fresh air", "open the"]):
        return (aqi_intro + "Keep street-facing windows closed during morning and evening traffic peaks. "
                "When the AQI dips, open windows on opposite sides for 5–10 minutes to flush stale air, then close them again. "
                "Use the kitchen or bathroom exhaust fan when cooking or showering.\n\n"
                "Direct impact: short cross-ventilation refreshes the room without letting particles settle into fabrics and corners all day.")

    if any(w in text for w in ["exercise", "workout", "run", "jog", "walk", "outside", "outdoor", "play"]):
        if aqi is None:
            return ("Check your local AQI before heading out. As a rule, move vigorous exercise indoors when the AQI is above 150, "
                    "and keep outdoor sessions shorter and away from main roads. A well-fitted N95 helps on commutes but is uncomfortable for hard exercise.\n\n"
                    "Direct impact: less intense breathing during peak pollution means fewer particles reach the deep lungs.")
        if aqi > 150:
            return (aqi_intro + "It is not a good day for outdoor exercise. Move the workout indoors, keep windows closed, "
                    "and use a purifier if you have one. If you must go out, keep it short, choose side streets and wear a well-fitted N95.\n\n"
                    "Direct impact: avoiding peak pollution prevents the deep, rapid breathing that pushes fine particles furthest into the lungs.")
        if aqi > 100:
            return (aqi_intro + "Sensitive groups — children, older adults, and anyone with asthma or heart conditions — should shorten or skip outdoor exertion. "
                    "Others can do lighter activity, ideally away from traffic and in the late morning.\n\n"
                    "Direct impact: reducing effort and exposure time lowers the dose of particles your lungs have to clear.")
        return (aqi_intro + "Outdoor activity is reasonable today. Keep longer runs away from busy roads and check the AQI again before evening, "
                "when pollution often rises.\n\n"
                "Direct impact: choosing cleaner streets and times keeps your exposure low even on an acceptable air day.")

    if any(w in text for w in ["kid", "child", "children", "school", "baby", "toddler", "playground"]):
        return (aqi_intro + "For the school run, walk or cycle on low-traffic side streets when air is moderate. "
                "On heavy smog days, drive with windows up and air recirculation on, then wash hands and faces on arrival. "
                "Ask the school to keep playtime away from idling cars and drop-off traffic.\n\n"
                "Direct impact: children breathe faster and take in more air per kilogram, so small route changes protect them disproportionately.")

    if any(w in text for w in ["pet", "dog", "cat", "paws"]):
        return ("Keep pets indoors during peak smog and wipe their paws and coats with a damp towel after walks. "
                "Avoid strenuous play outside on very unhealthy days, and keep their water clean.\n\n"
                "Direct impact: pets carry settled dust indoors on their fur, so a quick wipe keeps that particle load out of beds and carpets.")

    if any(w in text for w in ["cook", "cooking", "gas", "stove", "lpg", "heater", "heating", "wood", "coal", "biomass", "fireplace"]):
        return (aqi_intro + "Always run the kitchen exhaust fan or open a window while cooking with gas. "
                "Avoid burning wood, coal or biomass indoors, and service gas appliances yearly. When replacing a stove, consider induction.\n\n"
                "Direct impact: cleaner combustion sharply cuts the fine particles and nitrogen oxides that build up in sealed winter homes.")

    if any(w in text for w in ["clean", "cleaning", "dust", "vacuum", "mop"]):
        return ("Wet-clean floors and surfaces with a damp cloth or mop, and use a HEPA vacuum if you have one. "
                "Avoid brooms, dry dusters and aerosol sprays that launch particles back into the air. Choose unscented, low-VOC cleaners.\n\n"
                "Direct impact: wet cleaning removes settled dust instead of suspending it, so your family breathes less of it.")

    if any(w in text for w in ["commute", "car", "traffic", "bus", "metro", "train", "drive"]):
        return ("For daily trips, carpool or combine errands, keep tyres inflated, and switch off the engine while waiting. "
                "In the car, use recirculation and keep windows up in traffic; on foot, choose side streets away from main roads.\n\n"
                "Direct impact: fewer cold starts and less idling reduce the exhaust your family and neighbours breathe at street level.")

    if any(w in text for w in ["sustain", "emission", "carbon", "electric", "ev", "solar", "green"]):
        return ("Start with one regular car trip replaced by public transport, carpooling, cycling or walking. "
                "At home, switch to low-VOC cleaners, avoid indoor burning, and choose efficient appliances when replacing old ones. "
                "At community level, ask schools and local councils for green screens and no-idling zones near playgrounds.\n\n"
                "Direct impact: each avoided trip and cleaner combustion source removes particles right where people live and walk.")

    if any(w in text for w in ["sleep", "bedroom", "night"]):
        return ("Keep the bedroom windows closed on smoggy nights, run a HEPA purifier on medium, and shower before bed to rinse particles from hair and skin. "
                "Wash bedding weekly and avoid candles or incense in the bedroom.\n\n"
                "Direct impact: most people spend 7–9 hours in the bedroom, so cleaner night air gives the largest single exposure reduction.")

    if any(w in text for w in ["headache", "cough", "breath", "wheeze", "chest", "asthma", "sick", "dizzy"]):
        return (aqi_intro + "Reduce exposure first: stay indoors, close windows, run a purifier if available, and keep prescribed medicines within reach. "
                "If breathing difficulty, chest pain, confusion or symptoms are severe or worsening, contact a medical professional or emergency services immediately.\n\n"
                "This is general information, not a diagnosis. People with asthma, COPD or heart conditions should follow their personal action plan.")

    if any(w in text for w in ["what is aqi", "air quality index", "pm2.5", "pm25", "pm 2.5"]):
        return ("AQI is a scale that turns pollutant concentrations into an easy-to-read number. Higher values mean more pollution and greater health risk. "
                "PM2.5 is the fine particulate matter that matters most in winter smog because it can travel deep into the lungs and bloodstream. "
                "Use the AQI category — Good, Moderate, Unhealthy, Very Unhealthy, Hazardous — to decide how much outdoor activity is sensible.\n\n"
                "Direct impact: checking the category before school runs or exercise helps you avoid the worst exposures without guessing.")

    if any(w in text for w in ["emergency", "hazardous", "severe", "500", "smoke"]):
        return ("Treat hazardous air as an emergency: stay indoors, close windows and seal obvious gaps with damp towels, run a purifier in the main room, "
                "and avoid cooking with gas or burning anything indoors. Check on older neighbours and anyone with heart or lung conditions. "
                "Follow local health authority advisories.\n\n"
                "Direct impact: sealing and filtering the room you use most sharply lowers the particles you inhale during the worst hours.")

    return (aqi_intro + "I can help with smog-safe routines, indoor air, masks, purifiers, exercise, school runs, commuting, cleaning, heating and sustainable swaps. "
            "Try asking: 'Is it safe to exercise outside?', 'How do I choose a purifier?', or 'What should we do on a hazardous day?'")


def openai_chat(messages, context):
    """Return a GPT reply string, or None if unavailable."""
    if not OPENAI_API_KEY:
        return None
    try:
        clean = []
        for msg in messages[-16:]:
            role = msg.get("role")
            content = (msg.get("content") or "").strip()
            if role in ("user", "assistant") and content:
                clean.append({"role": role, "content": content[:2500]})

        resp = requests.post(
            OPENAI_ENDPOINT,
            headers={
                "Authorization": f"Bearer {OPENAI_API_KEY}",
                "Content-Type": "application/json",
            },
            json={
                "model": OPENAI_MODEL,
                "messages": [{"role": "system", "content": build_chat_system(context)}] + clean,
                "temperature": 0.65,
            },
            timeout=25,
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"].strip()
    except Exception as exc:
        print(f"[openai chat] {exc}")
        return None


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/chat", methods=["POST"])
def api_chat():
    payload = request.get_json(silent=True) or {}
    raw_messages = payload.get("messages")
    context = payload.get("context") or {}

    if not isinstance(raw_messages, list) or not raw_messages:
        return jsonify({"error": "A messages array is required."}), 400

    messages = []
    for msg in raw_messages[-20:]:
        if not isinstance(msg, dict):
            continue
        role = msg.get("role")
        content = (msg.get("content") or "").strip()
        if role in ("user", "assistant") and content:
            messages.append({"role": role, "content": content[:2500]})

    if not messages or messages[-1]["role"] != "user":
        return jsonify({"error": "The last message must be from the user."}), 400

    reply, provider = genai_chat(messages, context)
    if reply:
        return jsonify({"reply": reply, "mode": "genai", "provider": provider})

    return jsonify({"reply": local_chat_reply(messages, context), "mode": "local", "provider": "local"})


@app.route("/api/health")
def api_health():
    if GEMINI_API_KEY:
        provider, model = "gemini", GEMINI_MODEL
    elif OPENAI_API_KEY:
        provider, model = "openai", OPENAI_MODEL
    else:
        provider, model = "local", "rule-based engine"
    return jsonify({
        "ok": True,
        "genai": provider != "local",
        "provider": provider,
        "model": model,
    })


@app.route("/api/suggest", methods=["POST"])
def api_suggest():
    payload = request.get_json(silent=True) or request.form.to_dict()
    city = (payload.get("city") or "").strip()
    country = (payload.get("country") or "").strip()
    lifestyle = (payload.get("lifestyle") or "").strip()
    lat = payload.get("latitude")
    lon = payload.get("longitude")

    # Allow "use my location" without typing a city.
    location = None
    if lat is not None and lon is not None:
        try:
            location = {
                "name": "Your location",
                "country": country,
                "admin": "",
                "latitude": float(lat),
                "longitude": float(lon),
            }
            city = city or "Your location"
        except (TypeError, ValueError):
            location = None

    if not location and not city:
        return jsonify({"error": "Please enter a city or use your current location."}), 400

    if not location:
        location = geocode_city(city)
    if not location:
        # We can still give generic advice, but make it explicit.
        location = {"name": city.title(), "country": country, "admin": "", "latitude": None, "longitude": None}

    aqi_info = fetch_air_quality(location)
    if location.get("country") and not country:
        country = location["country"]

    # 1) Try live GenAI (Gemini first, then OpenAI)
    result = genai_suggestions(location["name"], country, aqi_info, lifestyle)
    # 2) Fall back to the built-in engine (which keeps the app usable without keys)
    if not (result and valid_plan(result)):
        result = local_suggestions(location["name"], aqi_info, lifestyle)
        if GEMINI_API_KEY or OPENAI_API_KEY:
            result["note"] = "Live GenAI was unavailable, so this plan comes from the smart local engine."

    cat = aqi_category((aqi_info or {}).get("us_aqi"))
    result.update({
        "city": location["name"],
        "region": location.get("admin") or "",
        "country": country,
        "aqi": (aqi_info or {}).get("us_aqi"),
        "pm25": (aqi_info or {}).get("pm25"),
        "pm10": (aqi_info or {}).get("pm10"),
        "aqiLabel": cat["label"],
        "aqiColor": cat["color"],
        "aqiAdvice": cat["advice"],
        "aqiSource": (aqi_info or {}).get("source", "Unavailable"),
    })
    return jsonify(result)


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    debug = os.getenv("FLASK_DEBUG", "0").lower() in ("1", "true", "yes")
    app.run(host="0.0.0.0", port=port, debug=debug)
