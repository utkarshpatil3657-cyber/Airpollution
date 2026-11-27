# SmogSense — GenAI Clean-Air Assistant for Families & Communities

SmogSense helps households navigate severe winter smog and urban air pollution. It combines **live air-quality data** with **location- and lifestyle-aware recommendations** for:

- Low-emission daily routines
- Indoor air-quality hacks
- Sustainable alternatives

Every recommendation includes a plain-language **“Direct impact”** note explaining how that choice helps — e.g. less particulate matter reaching deep lung tissue, or lower kerbside exhaust for children walking to school.

---

## ✨ Features

| Feature | Details |
|---|---|
| **Live AQI** | Free Open-Meteo geocoding + air-quality APIs (no key required). Shows US AQI, PM2.5, PM10, category and health advice. |
| **Location-aware** | Type any city, or use the browser’s “Use my location” button. |
| **Lifestyle tailoring** | Optional context: young children, elderly/asthma, car commute, gas stove/heating, work-from-home, pets. |
| **Two AI modes** | **GenAI live** when `GEMINI_API_KEY` (Google) or `OPENAI_API_KEY` is set; **Smart local engine** otherwise, so the app always works. |
| **Chat assistant** | Floating “Ask SmogSense” chat for follow-up questions about masks, purifiers, exercise, school runs, indoor air and sustainable swaps. It automatically uses your latest city/AQI context. |
| **Structured output** | Three categories, 3–4 items each, rendered as accessible cards. |
| **Graceful fallback** | If live AQI is unavailable, uses offline reference data for major cities; if that is unavailable, still gives generic guidance. |
| **Responsive UI** | Mobile-first dark interface, no build step, no sign-up. |

---

## 🚀 Run it

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

### 2. (Optional) Enable live GenAI

**Google Gemini (recommended):** create a free key at
<https://aistudio.google.com/app/apikey>.

The easiest way is to use the included `.env` loader:

1. Copy `.env.example` to `.env`.
2. Put your key in it:

   ```env
   GEMINI_API_KEY=your-google-ai-studio-key
   GEMINI_MODEL=gemini-3.5-flash
   ```

3. Restart `python app.py`. The UI badge should say **Gemini live**.

You can also set it in the shell instead:

```powershell
# Windows PowerShell
$env:GEMINI_API_KEY="your-google-ai-studio-key"
python app.py
```

```bash
# macOS / Linux
export GEMINI_API_KEY="your-google-ai-studio-key"
python app.py
```

The older OpenAI option is still supported (`OPENAI_API_KEY`). Provider priority:
**Gemini → OpenAI → local engine**. Without a key, the app still runs using the built-in recommendation engine and local chat responder.

### 3. Start the server

**Windows (double-click):** `start.bat`

**Or from a terminal:**

```bash
python app.py
```

Open **http://localhost:5000**.

To use a different port:

```bash
# Windows PowerShell
$env:PORT=8000
python app.py
```

---

## 🧠 How it works

```
Browser
  │  POST /api/suggest {city, country, lifestyle}  (or lat/lon)
  │  POST /api/chat    {messages, context}
  ▼
Flask (app.py)
  ├─ 1. Geocode city          → Open-Meteo Geocoding API
  ├─ 2. Fetch live air quality → Open-Meteo Air Quality API
  ├─ 3. Try GenAI              → Gemini (JSON mode) → OpenAI (JSON mode)
  ├─ 4. Chat                   → Gemini / OpenAI, with local responder fallback
  └─ 5. Fallback               → local recommendation engine
  ▼
JSON response → rendered cards with direct-impact notes / chat bubbles
```

### API endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/` | Web UI |
| `GET` | `/api/health` | `{ok, genai, provider, model}` — shows the active provider |
| `POST` | `/api/suggest` | Generate the clean-air plan |
| `POST` | `/api/chat` | Ask the assistant a follow-up question |

Example requests:

```bash
curl -X POST http://localhost:5000/api/suggest \
  -H "Content-Type: application/json" \
  -d '{"city":"Delhi","country":"India","lifestyle":"two kids, car commute, gas stove"}'

curl -X POST http://localhost:5000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"Is it safe to run outside?"}],"context":{"city":"Delhi","aqi":212,"aqiLabel":"Very Unhealthy"}}'
```

---

## 🎛️ Customisation

| Change | Where |
|---|---|
| Gemini model | `GEMINI_MODEL` env var, `gemini_suggestions()` / `gemini_chat()` in `app.py` |
| OpenAI model | `OPENAI_MODEL` env var, `openai_suggestions()` / `openai_chat()` in `app.py` |
| Prompt wording | `build_prompt()` and `build_chat_system()` in `app.py` |
| Local advice rules | `local_suggestions()` and `local_chat_reply()` in `app.py` |
| AQI thresholds / colours | `aqi_category()` in `app.py` |
| Offline city data | `MOCK_PM25` in `app.py` |
| Colours / layout / copy | `templates/index.html` |
| Add more lifestyle chips | `.chips` block and the matching rules in `local_suggestions()` |
| Chat quick prompts | `#chatQuick` block in `templates/index.html` |

---

## ☁️ Deploy

Any Flask-friendly host works (Render, Railway, Fly.io, Heroku, a VPS).

1. Set `GEMINI_API_KEY` (or `OPENAI_API_KEY`) in the host’s environment variables (optional).
2. Start command: `gunicorn app:app` (add `gunicorn` to `requirements.txt`).
3. Use the platform’s `PORT` env var — `app.py` already reads it.

For production, set `debug=False` in the `app.run(...)` call or run through `gunicorn`.

---

## ⚠️ Notes & limitations

- **Not medical advice.** On severe smog days, follow local health advisories and keep medicines ready for vulnerable family members.
- The local engine is deterministic and rule-based; it is labelled **Smart local** in the UI. Add a Gemini or OpenAI key for genuinely generative, more nuanced wording.
- Live AQI depends on Open-Meteo coverage; some small towns may return no data. The app degrades gracefully.
- GenAI responses are requested as JSON for the plan; if parsing or validation fails, the app automatically falls back to the local engine instead of showing an error.
- The chat keeps the last 18 messages in the browser and sends only user/assistant turns to the backend. Do not paste sensitive personal information into the chat.

---

## 📄 License

Free to adapt for community, educational or non-commercial use. Attribution appreciated.
