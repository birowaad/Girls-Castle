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
19 tests cover registration, validation, login/deactivation, language switching and RTL, the level filter,
enrollment capacity and duplicates, role permissions (member / trainer / super admin), attendance → achievements,
dashboard figures from the database, community posts, comments, reactions, reports and moderation,
resource visibility, certificate privacy, the password-reset flow and CSRF enforcement.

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

## 9. Completed features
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

## 10. Known limitations / not yet done
- **Visuals**: by design there are no photographs of people. The site uses the damask texture, the brand's own designs and SVG feminine icons (see `static/images/README.md`).
- **Email**: without SMTP settings, password-reset links are written to the server log.
- **Assignments** table exists but has no screens yet.
- **Placement test** from the design prototype is not ported; levels are self-selected and confirmed by trainers.
  Speaking fluency is not measured automatically (by design).
- No Google Meet API integration — links are stored as URLs.
- Testimonials on the home page are placeholders until real, consented quotes are available.
- No in-app editing of the translation files; edit the JSON files.
- Telegram is linked from the footer and profile only; there is no bot integration.
