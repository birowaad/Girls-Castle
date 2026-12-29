# Girls' Castle — bilingual women's English learning & community platform

Flask application (Arabic / English, RTL / LTR) built from the Girls' Castle prototype · footer signature: Miss.Ibtihal.

Home · Programs & Learning Paths · Community · My Castle · Join the Castle, plus the Learning Hub and an Admin dashboard.

## 1. Requirements
- Python 3.11+ (tested on 3.13)
- SQLite (local, built in) or PostgreSQL 13+ (production)

## 2. Install and run locally
```bash
cd girls_castle
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                 # then edit SECRET_KEY and the admin values
export FLASK_APP=run.py              # Windows PowerShell: $env:FLASK_APP="run.py"

flask db upgrade                     # create all tables from migrations/
flask init-roles                     # roles + achievement definitions
flask create-admin --email you@example.com --password 'YourStrongPass1'
flask seed                           # OPTIONAL development sample data
flask run                            # http://127.0.0.1:5000
```

### Sample development data (`flask seed`)
Clearly fake data for development only — never run it on production. Every sample account uses `@example.dev`
and names end in “(sample)”.

| Account | Password | Role |
|---|---|---|
| trainer@example.dev | Castle2026dev | Trainer (manages Speaking Course batches) |
| member1@example.dev … member3@example.dev | Castle2026dev | Members |

It creates 7 programs (Beginner Castle, Speaking Course with Batches 1–5, Speaking Course 2 · Batch 1, Advanced Castle,
Storytelling Club, Think & Share, Debate Club), sessions with attendance, discussion topics in all 9 categories,
a weekly challenge, an announcement and resources.

## 3. Tests
```bash
python -m pytest -q
```
The test suite (100+ tests, run automatically on GitHub for every change) covers registration, validation, login/deactivation, language switching and RTL, the level filter,
enrollment capacity and duplicates, role permissions (member / trainer / super admin), attendance → achievements,
dashboard figures from the database, community posts, comments, reactions, reports and moderation,
resource visibility, certificate privacy, the password-reset flow, CSRF enforcement, server-side placement scoring and privacy, practice-room chat
membership and breakouts, member-scheduled events and RSVPs, course access and automatic lesson progress.

## 4. Structure
```
app/
  __init__.py      app factory, blueprints, error pages, security headers
  extensions.py    SQLAlchemy, Login, Migrate, CSRF, Limiter
  i18n.py          dictionary-based i18n, language resolution, date formatting
  translations/    en.json, ar.json  ← every interface string lives here
  models/          user, program (Program/Batch/Enrollment/Instructor), session (Session/Attendance),
                   community (Topic/Post/Comment/Reaction/Report), progress (Resources, Notifications,
                   Achievements, ProgressRecord, Assignment, Feedback, Certificate)
  forms.py         WTForms (validator messages are translation keys)
  services.py      dashboard statistics, achievements, notifications, mail
  uploads.py       safe uploads (extension check, random names, stored outside /static)
  main/ auth/ programs/ community/ member/ learning/ admin/   blueprints
  templates/       one set of Jinja templates for both languages
  static/          css/castle.css (logical properties → same CSS for RTL & LTR), js/app.js, images/
migrations/        Alembic migrations
tests/             pytest suite
```

### Day and night mode

The night palette is in `app/static/css/theme.css`. Other styles write a colour as `var(--d-NAME, DAY COLOUR)`; after adding
plain colours to a style sheet or template, run `python tools/theme_css.py` and it adds the tokens (the script explains the rest).

## 5. Languages
- Switcher in the main navigation (`English | العربية`) on every page → `/lang/<code>`.
- Preference resolution: the logged-in member's saved preference → session → cookie → `DEFAULT_LANGUAGE`.
- `<html lang dir>` is set per request; the stylesheet uses logical properties so layout mirrors automatically.
- Interface text: `app/translations/en.json` and `ar.json` (add a key to both). Content stored in the database
  (programs, topics, resources, achievements, instructor bios) has `_en` / `_ar` columns, edited from the admin forms.
- Notifications store a translation key + parameters, so each member sees them in her own language.

## 6. Roles and permissions (checked on the server)
| Role | Access |
|---|---|
| Guest | Public pages, program catalogue, community topics (read only) |
| Member | My Castle, enrollment, Learning Hub (general + her programs), posting, comments, reactions, reports |
| Trainer | Admin area for **her own** batches: sessions, Meet links, materials, attendance, feedback, resources |
| Admin | Members (activate/deactivate), programs, batches, facilitators, sessions, resources, community & moderation, CSV reports |
| Super Admin | Everything + assigning roles |

## 7. Security
Password hashing (Werkzeug), CSRF on every POST form, server-side validation, SQLAlchemy (parameterised queries),
Jinja auto-escaping, HttpOnly/SameSite cookies (`SESSION_COOKIE_SECURE=true` behind HTTPS), rate limits on login,
registration, password reset, comments and reports, uploads limited to 10 MB and an allow-list of types and served only
through permission-checked routes, password-reset tokens that expire after 1 hour and die when the password changes,
no user enumeration on reset, members only see their own records and certificates, safe redirects.

## 8. Deployment preparation
1. Set environment variables: `SECRET_KEY` (long random), `DATABASE_URL=postgresql+psycopg2://…`,
   `SESSION_COOKIE_SECURE=true`, `MAIL_*` for password-reset emails, `RATELIMIT_STORAGE_URI=redis://…` when running
   more than one worker, and `UPLOAD_FOLDER` on persistent storage.
2. `pip install -r requirements.txt gunicorn` then `flask db upgrade && flask init-roles && flask create-admin …`
3. Run `gunicorn -w 3 -b 0.0.0.0:8000 run:app` behind Nginx (HTTPS), and back up the database and uploads.
4. Fonts load from Google Fonts. To self-host, download Inter, Playfair Display and Tajawal into `static/fonts/`
   and replace the `<link>` in `templates/base.html` with `@font-face` rules.

## 8b. Uptime, health check and free-plan notes
- `/healthz` answers `{"status": "ok"}` (or 503 when the database is unreachable). `render.yaml` uses it as Render's
  health check, so Render restarts the service when it stops answering.
- `.github/workflows/uptime.yml` pings `/healthz` every 10 minutes. A failed ping fails the run and GitHub emails you.
  The address comes from the repository variable `SITE_URL` (GitHub → Settings → Secrets and variables → Actions →
  Variables), default `https://girls-castle.com`.
- `render.yaml` uses paid plans (always-on `starter` web service with a disk, `basic-256mb` database). On Render's free
  plan instead: the site sleeps after 15 idle minutes (the uptime ping keeps it awake), there is no disk (files on the
  server are lost on restart: use R2), and the free PostgreSQL expires 30 days after creation, so keep a backup.

### Backups
Super admins can download every table (pictures and recordings stored in the database included) from
**Admin → Dashboard → Download full backup**. From a terminal: `flask export-data [file.jsonl.gz]`.
To restore into a new database: point `DATABASE_URL` at it, run `flask db upgrade` on the same code version, then
`flask import-data file.jsonl.gz` (add `--wipe` if `init-roles` already filled it). The file holds personal data and
password hashes, so keep it private. Files on the server disk (lesson materials without R2) are not in the backup.

## 9. New: placement test, practice rooms, events, course content
- **Placement test (`/placement/`)** — microphone only (`getUserMedia({audio: true, video: false})`, the camera is never
  requested). 8 questions with instant correction, then 3 speaking tasks recorded in the browser. In Chrome/Edge the
  speech is transcribed live and each task gets instant feedback (length, pace, word variety, linking words). The server
  re-scores everything (the browser cannot fake the result), stores the recordings privately, suggests a level and
  notifies trainers, who listen and confirm the level under **Admin → Placement tests**. The score is an estimate; it does
  not judge pronunciation or grammar.
- **Practice rooms (`/practice/`)** — any member can open a room; rooms have a text chat (polling, works on any host) and
  an audio-only voice room (Jitsi, camera muted, opened only when the member clicks). The host, trainers and admins can
  split a room into 2–6 breakout rooms; members are shared out evenly and notified. Hosts/staff can hide messages and close rooms.
  Set `JITSI_DOMAIN` to your own Jitsi server or a JaaS domain: on the public `meet.jit.si` the first person in a room
  may be asked to sign in.
- **Events (`/events/`)** — members open and schedule a discussion topic (category, level, time, seats); a practice room
  is created for it, others RSVP, and the room opens 15 minutes before the start. Staff can mark events as official.
- **Course content** — trainers (for their own programs) and admins add modules and lessons (video, reading, task) under
  **Admin → Programs → Course content**. Members open **My courses**; YouTube and .mp4/.webm videos update the status
  automatically (started on play, completed at the end or 90%), tasks are completed by submitting work, and the
  **Learner progress** report shows every member × lesson with submissions.

- **Speaking coach bot (`/courses/<program>/coach`)** — a daily speaking challenge inside each course. Members type or
  speak (microphone only, speech becomes text in the browser; only the text is saved). The coach answers in simple
  English matched to her level, asks one follow-up question, and gives one gentle correction or tip. The challenge is
  complete after 3 answers and 40+ words; it is added to progress, counts toward achievements and builds a day streak.
  Trainers set the challenge for any day under **Course content → Daily challenges**; other days use a built-in bank.
  Set `ANTHROPIC_API_KEY` (and optionally `COACH_MODEL`) to turn on AI replies; without a key the coach runs in a basic
  practice mode. `COACH_DAILY_LIMIT` caps member messages per day (default 40).

## 9b. Membership, stories, trainer workspace
- **Free month** (`app/free_month.py`) — until `FREE_MONTH_UNTIL` (default 2027-01-31) a new account opens with 30 days
  of full access. It renews by itself for a committed member: 4 events in the month and 2 practice-room visits in each of
  its 4 weeks, each with at least 5 minutes of measured voice time. **Admin → Members → Free month** changes the numbers,
  the last day and the automatic renewal, and shows every member's progress.
- **Membership & free trial** — outside that offer every new account gets 7 days of full access. After that the account becomes a *guest*:
  sessions, practice rooms, the speaking coach, course videos/tasks, the Learning Hub resources, posting in the community
  and scheduling discussions are closed (checked on the server). Guests keep the **story library**, the **placement test**,
  reading community topics, and events marked **public** (e.g. the Thursday English Club). A bar at the top shows the
  days left. Plans (**Basic $10, Plus $12, Premium $15 / month**) are shown on `/membership`; payment is not online yet —
  members contact the team via the Telegram channel, and an admin activates the plan under **Admin → Members**
  (choose plan + 1/3/6/12 months).
- **Story library (`/stories`)** — graded stories A1–B2 with vocabulary (Arabic meanings), questions and read-aloud.
  Six original stories are added automatically by `flask init-roles`; trainers/admins add or edit stories under
  **Admin → Story library**.
- **Trainer workspace (`/admin/teach`)** — one screen with the trainer's programs, *Add content*, lessons scheduled
  for later (each lesson has an optional release date; members see it only from that moment), daily challenges and
  upcoming sessions.
- **Speaking coach** is also available from the main menu (`/coach/`) for every member, not only inside a course.
- **Start here (`/start`)** — a step-by-step guide for new members and guests.

## 9c. Voice rooms, weak networks and placement review
- **Built-in voice rooms** — audio only, inside the platform, no time limit. Audio goes directly between phones
  (WebRTC, Opus voice ≈ 18–24 kbit/s with error correction), so a one-hour session uses roughly 10–15 MB per speaker.
  The server only relays the short handshake; nothing is recorded. Up to `VOICE_MAX_PEERS` (default 8) speakers per
  room — use breakout rooms for bigger groups. Reconnects automatically after a network drop. Works in current
  Chrome, Samsung Internet, Firefox and Safari (iPhone: keep the page open).
- **Relay between different networks (required)** — two members on different networks (home Wi-Fi and mobile data,
  or two mobile operators) often cannot reach each other directly: both stay on "connecting…" although the same call
  works inside one house. The relay carries the sound between them. On the VPS run `deploy/setup-turn.sh` once
  (as root): it installs coturn, opens the firewall and sets `TURN_URLS` and `TURN_SECRET`. Alternative: a Cloudflare
  *Realtime* → *TURN* key in `TURN_KEY_ID` and `TURN_KEY_API_TOKEN` (used first when set; 1,000 GB per month free),
  or any other TURN server with `TURN_URLS`, `TURN_USERNAME`, `TURN_CREDENTIAL`.
- To use a self-hosted Jitsi instead, set `VOICE_PROVIDER=jitsi` and `JITSI_DOMAIN` (the public meet.jit.si cuts
  embedded calls after 5 minutes, so it is not used).
- **Light on data** — fonts are served from the site (no Google requests), images have WebP versions, static files are
  cached on the phone for a week (`ASSET_VERSION` refreshes them), the chat slows its checks when quiet or in the
  background, and an offline notice appears when the connection drops.
- **Installable + offline reading** — the site can be added to the home screen. Stories, the guide and a few public
  pages that were opened once can be read without internet.
- **Placement upload** — recordings use ~32 kbit/s, and if the connection drops while sending, the answers stay in the
  page and are sent automatically when the network returns.
- **Placement review (Admin → Placement tests)** — the trainer listens to each recording, scores fluency,
  pronunciation, grammar and vocabulary (1–5 each → trainer score /100) and can leave a note. Final score =
  quiz 30% + automatic speaking estimate 20% + trainer 50% (when the browser produced no transcript:
  quiz 40% + trainer 60%). The level follows the final score (≥72 B2–C1, ≥40 B1–B2) unless the trainer chooses
  another. The member sees the final score, the rubric and the note on her result page.
- **Render** — `render.yaml` uses paid plans (`starter` web service: no sleeping; `basic-256mb` database: not
  deleted after 30 days) and threaded gunicorn workers. See section 8b for the health check and free-plan notes.

## 9d. Member app, friends and profile pictures
- **Signed-in layout** — after login every page uses an app layout: sidebar (Home, Events, Members, Topics, Stories,
  Learning Hub, Speaking coach, Practice rooms, Admin for staff), a "live now / next open session" box, a top bar with
  search (members, topics, stories, events), the daily-challenge streak, notifications and the profile menu. On phones
  the sidebar becomes a drawer and a bottom tab bar appears.
- **Member home** — "Topics of the month" slides at the top (managed by trainers in **Admin → Topics of the month**,
  with dates, bilingual text, a link and an illustration), then **Your next event** with a live countdown, *Add to
  calendar* (.ics), *Join now* (opens 15 minutes before) and *Cancel booking*.
- **Profile pictures** — upload a photo (cropped to 256×256 WebP, metadata removed, stored in the database so it
  survives redeploys, visible to signed-in users only) or choose one of eight built-in veiled avatars.
- **Members & friends** — `/my-castle/members`: filter by name, level and country, send / accept / decline friend
  requests (with notifications), member profile pages with mutual friends. Her Telegram username is shown only to
  friends. Members with full access only; admin accounts are not listed.
- **Note on uploaded files** — lesson files and placement recordings are saved in `instance/uploads`. On Render this
  folder is wiped on each deploy unless you attach a persistent disk (paid) and set `UPLOAD_FOLDER` to its path.

## 9e. Telegram reminders, certificates, women-only sign-up
- **Telegram reminders** — members link their Telegram from *My Castle → Telegram reminders* (a one-time link opens the
  bot). They get a personal message 24 hours and 30 minutes before every session they booked, with a "Join" button, plus
  an in-platform notification (also for members who didn't link Telegram). Reminders are sent by a small background loop
  in each web worker and recorded in `reminder_logs`, so nobody gets the same reminder twice. `flask send-reminders`
  does one round manually (e.g. from a Render Cron Job).
  Setup: open @BotFather in Telegram → `/newbot` → copy the token. On Render set `TELEGRAM_BOT_TOKEN`,
  `TELEGRAM_BOT_USERNAME` (without @) and `SITE_URL` (e.g. `https://girls-castle.onrender.com`). The webhook is
  registered automatically (or run `flask telegram-webhook`). Members can send `/stop` to the bot at any time.
- **Daily task messages** (`app/telegram/task_nudges.py`) — students of a running batch who linked the bot get their new
  course tasks when they open, an evening nudge or a cheer, and an offer of help when 3 or more tasks pile up (her answer
  shows on *Admin → Absence follow-up* and reaches her trainer and the team group). At most 3 messages a day, 8:00 to
  22:00 her time. She stops them from *My Castle* or with `/tasks_off`; `TASK_NUDGES=0` turns them off for everyone. Streak messages and what friends send each other
  (`app/telegram/streak_nudges.py`) have their own switch: *My Castle*, `/streak_off`, or `STREAK_NUDGES=0` for everyone.
  New members get four messages, 1, 3, 7 and 21 days after signing up (`app/telegram/signup_nudges.py`, same switch and
  daily limit; `SIGNUP_NUDGES=0` turns them off). A minute after the speaking test a member gets her level and the
  four-week plan to the next one, then a reply to what she wants English for, one check after two quiet days and a
  reminder to test again after 30 days (`app/telegram/level_plan.py`, words from Abeer's marketing plan; also for tests
  of the last 30 days when she links the bot later; `LEVEL_PLANS=0` turns it off). **Admin → Members → Leads and sources** (`app/leads.py`) lists who wants
  the next course and where members came from (`?ref=telegram` or `utm_source` in the link).
- **Certificates** — when a member completes every released lesson of a course she is notified and can claim a
  certificate (she confirms the name to print). Printable A4 certificate (Print / Save as PDF) with a QR code and a
  public verification page `/certificate/<code>` that shows only the printed name, course, level and date.
  Trainers/admins can issue or cancel certificates in **Admin → Certificates**.
- **Women-only sign-up** — registration requires confirming "I am a woman" (validated on the server).
- **Platform vs Telegram** — comparison table on `/how-it-works#vs-telegram`, linked from the membership page.
  `tests/test_competitive.py` checks that every advantage in the table has a working feature behind it.

## 9f. Voice rooms through a media server (Cloudflare Realtime SFU)

Without these settings, voice rooms connect phone-to-phone: at most 8 speakers, and each extra member adds to every phone's upload.
With them, each member sends her voice once to Cloudflare's media server and receives the others from it:

- up to 50 speakers per room (`VOICE_MAX_PEERS_SFU`)
- the same data use on a weak phone whether the room has 3 members or 30
- the call runs over Cloudflare's network, so it works on mobile networks that block direct connections
- if the network drops, the page rejoins by itself and keeps the microphone

Setup:
1. In the Cloudflare dashboard, open **Realtime → Serverless SFU** and create an application. Copy the **App ID** and the **App Secret / API token**.
2. In Render → Environment, add `SFU_APP_ID` and `SFU_APP_SECRET`, then save and redeploy.
3. Keep `TURN_KEY_ID` / `TURN_KEY_API_TOKEN` as well, because they help members behind very strict networks reach the media server.

The secret stays on the server. Browsers only talk to `/practice/room/<id>/voice/sfu/*`, and the server picks the track names and checks room membership.
Price: the first 1,000 GB a month is free (shared with TURN), then $0.05 per GB. One hour of talk is about 10–15 MB per member.
For a local end-to-end test, `tools/fake_sfu.py` imitates the API: run it and set `SFU_API_BASE=http://127.0.0.1:5070/v1`.

## 9g. Sign in with Google

With `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` set, the login and sign-up pages show **Continue with Google**.
- An existing member whose Google email matches her account is signed in and the account is linked.
- A new member finishes sign-up on `/auth/google/complete`, where the women-only, age and guidelines confirmations are still required and checked on the server. She gets the same 7-day trial.
- The client secret stays on the server; only Google-verified emails are accepted; the `state` value is single-use.
- Inside Telegram's or Facebook's in-app browser Google may refuse sign-in; the page shows a hint to open it in Chrome or Safari.

Setup:
1. Go to console.cloud.google.com → create a project (e.g. "Girls Castle").
2. **APIs & Services → OAuth consent screen**: type External, app name "Girls' Castle", your support email, scopes `openid`, `email`, `profile`. Then **Publish app** (otherwise only test users can sign in).
3. **Credentials → Create credentials → OAuth client ID**, type *Web application*. Authorized redirect URI: `https://<your-site>/auth/google/callback` (exactly your `SITE_URL` + that path).
4. Copy the Client ID and Client secret into Render → Environment as `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`, and make sure `SITE_URL` is set.

## 9h. Course content only on the platform, signatures, founding members

**Moving the Telegram channel.** Admin → Programs → course content → "Move content from the Telegram channel".
Export the channel with Telegram Desktop (Export chat history, JSON, all media, highest size limit), upload
`result.json`, review the lessons, then pick the whole export folder on the next page: files upload in 4 MB pieces
(resumable) and attach to their lessons. Imported lessons are held until you schedule them.

- Members reach files only through permission-checked routes (`/courses/file/<id>`): signed in, membership or trial
  active, enrolled in the course, lesson released. PDFs are shown as page pictures; originals download only when the
  trainer allows it. Videos and pages carry the member's name as a moving watermark.
- Storage: the server disk (`UPLOAD_FOLDER`, e.g. a Render disk at `/var/data/uploads`) or Cloudflare R2 when
  `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET` are set (recommended for videos; members
  get a short-lived signed link after the same checks).
- Voice notes (.ogg) become .m4a for iPhones; MP4s are rewritten to start playing at once (needs `imageio-ffmpeg`).
- Use threaded workers (`gunicorn -k gthread --threads 8 --timeout 120`) so video streaming does not block the site.

**Signatures.** Admin → Signatures: upload a photo of each trainer's signature (paper background removed); choose the
founder and each course's trainer. Signatures appear only on valid certificates.

**Founding members.** Until `FOUNDING_UNTIL` (default 2027-01-31), a member whose link `/r/<code>` is opened by
`FOUNDING_VISITS` (3) different people gets free full access, a badge, `FOUNDING_DISCOUNT` (20) %
off every plan for good, and a line on her certificates. Robots, her own visits and repeat visitors do not count;
only a salted hash of the visitor's address is stored. Admins can also grant or remove it on the members page.
The free access lasts `FOUNDING_DAYS` (90) for a student with a confirmed seat in a paid (Tower 1) course and
`FOUNDING_DAYS_OTHERS` (45) for every other member, decided at the moment she earns it.

## 10. Completed features
- Bilingual interface with RTL/LTR, saved language preference, bilingual database content and notifications
- Registration (adult and guidelines confirmation), login, logout, profile editing, password reset by email link
- Programs catalogue from the database with level filter, objectives, duration, facilitator, batches, seats,
  availability, registration, enrollment status and withdrawal
- Batches (many per program), sessions with Google Meet links, materials upload, notes, member notifications, attendance
- My Castle: level, enrolled programs, batch progress, upcoming sessions with Meet links, attendance rate,
  weekly goal, logged learning activities, trainer feedback, achievements, certificates, resources, notifications
- Community: 9 categories, topics, weekly challenge, announcements, posts, comments, reactions, reports, moderation, guidelines
- Learning Hub with 10 categories, program-based access, protected downloads
- Achievements: First Session, Active Participant, Consistency Champion, Discussion Contributor, Learning Milestone
  (automatic) and Speaking Confidence (awarded by trainers through structured feedback)
- Admin dashboard: statistics, members, roles, programs, facilitators, batches, enrollments, sessions, attendance,
  certificates, resources, topics/announcements, moderation, CSV reports (members, enrollments, attendance)

## 11. Known limitations / not yet done
- **Visuals**: by design there are no photographs of people. The site uses the damask texture, the brand's own designs and SVG feminine icons (see `static/images/README.md`).
- **Email**: without SMTP settings, password-reset links are written to the server log.
- **Assignments** table exists but has no screens yet.
- **Placement speaking score** is an automatic estimate only; live transcription needs Chrome or Edge. In other browsers
  the recordings are kept for the trainer and the level comes from the questions.
- **Practice-room chat** updates by polling every few seconds (no WebSocket server needed).
- **Videos** from sites other than YouTube or direct .mp4/.webm files open in a new tab and are tracked as “started” only.
- No Google Meet API integration — links are stored as URLs.
- Testimonials on the home page are placeholders until real, consented quotes are available.
- No in-app editing of the translation files; edit the JSON files.
- Membership payments are activated manually by an admin until online payment is added.
