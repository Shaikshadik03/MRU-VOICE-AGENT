# MRU-VOICE-AGENT

> **Unofficial Student-Built Prototype:** This project is an independent AI voice admissions counselor demo for **Malla Reddy University (MRU), Maisammaguda, Hyderabad**. It is not an official university portal. Always verify current fee structures, entrance cutoffs, and placement statistics directly at [mallareddyuniversity.ac.in](https://www.mallareddyuniversity.ac.in) or via the official admissions desk (`+91-94971-94971` / `admissions@mallareddyuniversity.ac.in`).

---

## Features

- **Voice & Text Counselor Interface**: Glassmorphism orb UI with browser Web Speech API (`SpeechRecognition`), `speechSynthesis` voice playback, mute toggle, and an always-available text chat fallback bar.
- **Secure FastAPI AI Proxy**: `GEMINI_API_KEY` stays strictly on the server (`.env` / environment variables), never in browser `localStorage` or client requests.
- **Configurable Gemini Models**: Defaults to `gemini-4-hydrogen` and validates model selection against an explicit server allowlist (`gemini-4-hydrogen`, `gemini-4-carbon`, `gemini-4-neon`, `gemini-3.8-flash`, `gemini-3.5-flash-lite`).
- **Hardened Call Lifecycle**:
  - `AbortController` cancels in-flight `/api/chat` requests immediately on `End Call`.
  - Unique per-call `session_id` prevents delayed responses or speech callbacks from leaking into new calls.
  - Bounded mic error retries (`MAX_MIC_RETRIES = 3`) with immediate stop on permanent permission denial (`not-allowed`, `service-not-allowed`, `audio-capture`).
  - Bounded conversation history (`MAX_HISTORY_TURNS = 10`) enforced on both client and server.
- **Verified University Knowledge Base**: Grounded via `data/mru_knowledge.json` (official campus contacts, accredited schools/programs, and verification timestamp) without hardcoded unverified tuition or salary promises.
- **Admission Enquiry & Counseling Slot Booking**: Student enquiry capture and date/time slot booking with conflict checking (`409 Conflict` if already booked).
- **Database Persistence (SQLite + Supabase)**: Zero-config local SQLite (`data/mru_voice.db`) by default, with plug-and-play Supabase REST integration (`supabase/schema.sql`) when `SUPABASE_URL` and `SUPABASE_KEY` are configured.
- **Token-Protected Admin Dashboard**: `/admin` portal guarded by `ADMIN_TOKEN` (held in memory only) to filter and update enquiry/appointment statuses and inspect call logs.

---

## Architecture

```text
Browser UI (index.html, index.css, app.js, admin.html, admin.js)
        │  REST JSON (no API keys in browser storage)
        ▼
FastAPI Backend (backend/main.py)
  ├── /api/chat          ──▶ GeminiClient (backend/gemini_client.py) ──▶ Gemini API (x-goog-api-key)
  ├── /api/knowledge     ──▶ Verified KB (data/mru_knowledge.json)
  ├── /api/enquiries     ──▶ StorageRepository (backend/database.py)
  ├── /api/appointments  ──▶   ├── SQLite (default: data/mru_voice.db)
  └── /api/admin/*       ──▶   └── Supabase REST (when SUPABASE_URL + SUPABASE_KEY are set)
```

---

## Local Setup

### 1. Prerequisites
- Python 3.11+
- Modern browser (Chrome / Edge recommended for Web Speech API; text chat works across all browsers)

### 2. Install Dependencies
```bash
pip install -r requirements.txt
```

### 3. Configure Environment
Copy `.env.example` to `.env` and fill in your values:
```bash
cp .env.example .env
```

Key variables in `.env`:
- `GEMINI_API_KEY`: Your server-side Gemini API key from Google AI Studio (keep private; never commit `.env`).
- `GEMINI_MODEL`: Default model (e.g., `gemini-4-hydrogen`).
- `DEMO_MODE`: Set `true` only if you want deterministic offline knowledge-base replies without a `GEMINI_API_KEY`.
- `ADMIN_TOKEN`: Strong secret token required to unlock `/admin` and `/api/admin/*`.
- `DATABASE_BACKEND`: `auto` (default: uses Supabase when configured, otherwise local SQLite), `sqlite`, or `supabase`.

### 4. Run the Server
```bash
uvicorn backend.main:app --reload --port 8000
```
Open:
- Voice Counselor: `http://127.0.0.1:8000/`
- Admin Dashboard: `http://127.0.0.1:8000/admin`

---

## Supabase Database Setup (Optional)

1. Open your Supabase project's **SQL Editor** and execute `supabase/schema.sql`.
2. Add your project URL and server-side key to `.env`:
   ```env
   DATABASE_BACKEND=supabase
   SUPABASE_URL=https://your-project-ref.supabase.co
   SUPABASE_KEY=your-service-role-or-server-key
   ```
3. Restart the FastAPI server.

---

## Automated Tests

Tests mock external Gemini/Supabase network calls cleanly and run Playwright E2E checks against a live FastAPI test server in headless Chrome:

```bash
pytest
```

Test coverage includes:
- API key isolation (never returned in HTTP responses or browser `localStorage`)
- Model allowlist validation, missing/invalid upstream credentials, malformed Gemini JSON, timeout/rate-limit handling, and bounded history trimming
- Enquiry & counseling appointment validation, double-booking conflict prevention (`409`), and SQLite + mocked Supabase persistence
- Admin authentication (`401`/`503`) and static file allowlist checks (`/.env`, `/backend/*`, `/data/*.db` return `404`)
- Playwright browser tests covering call start/end, aborting an in-flight call, fast call restart isolation, denied microphone fallback, offline handling, long conversations, verified admission info modal, enquiry/booking flows, admin UI, and desktop + mobile (`375x667`) layouts

---

## Known Limitations & Future Phase

- **Browser Speech APIs**: `SpeechRecognition` requires Chromium-based browsers and microphone permission on `localhost` or HTTPS. When unavailable or denied, the integrated text fallback input remains active.
- **PSTN Telephone Calling**: Real inbound/outbound telephony is intentionally scoped as an optional future phase (e.g., integrating a Twilio Voice TwiML / Media Streams webhook backed by the same `GeminiClient` and `StorageRepository`). The UI currently provides a `tel:` shortcut to MRU's published admissions desk (`+91-94971-94971`).
