# Portfolio backend

A small Python backend for the portfolio:

- **Admin panel** at `/admin` — password protected, only you can open it.
- **Digital visiting cards** — create a private link, email it to a visitor, they get a polished card page with email / phone / WhatsApp / website buttons and a **Save contact** (`.vcf`) download.
- **Contact inbox** — messages from the portfolio's contact form are stored and shown in the admin panel, with optional email notification.
- **No build step, no database server** — locally it is pure Python 3.9+ standard library and a JSON file. On Vercel it uses Flask as the WSGI host and Upstash Redis for durable storage (`app.py`).

```
backend/
├── server.py          HTTP server, routes, card rendering
├── config.py          environment configuration
├── store.py           JSON file store + Redis store
├── security.py        password hashing, sessions, rate limits, validation
├── mailer.py          SMTP delivery (with dry-run fallback)
├── templates/admin.html
├── static/admin.css · admin.js · admin-icon.svg
├── tests/test_api.py  40 end-to-end checks
├── tests/test_wsgi.py 29 Vercel-path checks
└── data/              db.json + outbox.jsonl (git-ignored, private)

app.py                 WSGI entry point for Vercel
vercel.json            function config (bundles backend/)
```

## 1. Run it locally

```bash
# from the repository root
python3 backend/server.py --set-password     # once: choose an admin password
python3 backend/server.py
```

Open **http://127.0.0.1:8787/admin** and sign in.

Your data lives in `backend/data/db.json`. Back it up by copying that folder.
On Vercel it lives in Redis instead (see section 5).
The admin password is stored only as a salted PBKDF2-SHA256 hash.

Useful flags:

```bash
python3 backend/server.py --port 8788
python3 backend/server.py --host 0.0.0.0 --public-url https://cards.example.com
```

## 2. Send a card

1. **Card details** — name, role, tagline, email, phone, availability, skills, links, accent colour, expiry.
2. **Send card** — enter the visitor's email and an optional note.
3. Without SMTP configured, sending runs in **dry-run** mode: nothing is emailed, the message is saved to the data folder (`backend/data/outbox.jsonl` locally), and the private link appears in the panel so you can send it yourself.
4. With SMTP configured, the visitor receives a styled email with a button to their card.

Each send creates a **new private link**, so one recipient's link can be revoked without affecting anyone else. Links can be revoked or deleted in **Links**.

## 3. Email (SMTP)

Dry-run needs no setup. To send real email, set environment variables before starting the server:

```bash
export SMTP_HOST="smtp.gmail.com"
export SMTP_PORT="587"
export SMTP_STARTTLS="true"
export SMTP_USER="bibhushanbastola@gmail.com"
export SMTP_PASS="your-16-character-app-password"
export SMTP_FROM="bibhushanbastola@gmail.com"
export SMTP_FROM_NAME="Bibhushan Shree Bastola"

python3 backend/server.py
```

Gmail requires 2-Step Verification and an **App Password** (Google Account → Security → App passwords); your normal password will not work.

Other providers work too — anything with SMTP:

| Provider | Host | Port | Notes |
|---|---|---|---|
| Gmail | smtp.gmail.com | 587 | STARTTLS + app password |
| Outlook | smtp.office365.com | 587 | STARTTLS |
| Zoho | smtp.zoho.com | 587 | STARTTLS |
| Mailgun | smtp.mailgun.org | 587 | SMTP user/password |

Never commit real credentials. They are read from the environment only.

## 4. Connect the portfolio contact form

The static site's form posts to the deployed backend (currently `https://myport-eight-alpha.vercel.app/api/contact`) and falls back to `mailto:` when JavaScript is disabled. To point it at a different deploy, set the endpoint on the form:

```html
<form id="contact-form" data-endpoint="https://your-api.example.com/api/contact" ...>
```

Remove `data-endpoint` to return to email-only. Messages then appear in the admin panel's **Messages** tab.

The portfolio origin is allowed by default (`https://bibhushanbastola-dev.github.io`). For a custom domain add:

```bash
export PORTFOLIO_ALLOWED_ORIGINS="https://your-domain.com"
```

## 5. Deploy

GitHub Pages can only serve the static site. The backend needs somewhere that runs Python — either **Vercel** (serverless, free) or a **small always-on server** (Render paid, Fly, a VPS).

### Vercel (free, no card) — recommended

Vercel's filesystem is read-only and instances are short-lived, so the backend uses **Upstash Redis** (free, no card) instead of `db.json`. That switch is automatic: when `UPSTASH_REDIS_REST_URL` and `UPSTASH_REDIS_REST_TOKEN` are set, the app stores everything in Redis. `app.py` is the serverless entry point.

1. **Create the database.** <https://console.upstash.com> → **Create Database** → pick the region closest to your Vercel region (Vercel's default is `iad1`, so `us-east-1`). On the database page, open **REST API** and copy the URL and token.
2. **Import the repo.** <https://vercel.com/new> → import `bibhushanbastola-dev/portfolio`. Framework preset should detect **Flask** (from `requirements.txt`); leave the root directory as the repository root.
3. **Add environment variables** (Production and Preview):

   | Name | Value |
   |---|---|
   | `PORTFOLIO_ADMIN_PASSWORD` | a password of 10+ characters |
   | `UPSTASH_REDIS_REST_URL` | from step 1 |
   | `UPSTASH_REDIS_REST_TOKEN` | from step 1 |
   | `SMTP_*` | optional, see section 3 |

   Leave `PORTFOLIO_PUBLIC_URL` unset — it is detected from Vercel's domain. Set it only if you add a custom domain later.
4. **Deploy**, then open `https://<project>.vercel.app/admin` and sign in.

Cards, sessions and messages live in Redis, so they survive redeploys and cold starts. The first request after idle takes about a second.

**Lost the password?** Run the reset against the same Redis from your Mac:

```bash
export UPSTASH_REDIS_REST_URL="..."
export UPSTASH_REDIS_REST_TOKEN="..."
python3 backend/server.py --set-password
```

### Render (paid)

`render.yaml` is a blueprint for an always-on service with a 1 GB disk.

Render's **free** web services cannot attach a disk and block outbound SMTP (ports 25/465/587), so cards would vanish on restart and emails would fail. The blueprint uses the $7/month instance for that reason.

1. Create an account at <https://render.com> and connect GitHub.
2. **New → Blueprint**, pick this repository.
3. Set `PORTFOLIO_ADMIN_PASSWORD` and, if you want real email, the `SMTP_*` values.
4. Deploy, then open `https://<service>.onrender.com/admin`.

### Any other host

Anywhere that runs a long-lived Python 3.9+ process with a writable disk works:

```bash
python3 backend/server.py --host 0.0.0.0 --port $PORT --public-url https://your-host
```

Fly.io is a cheaper always-on option (about $2/month, covered by its monthly free credit) but needs its CLI. Ask and it can be set up too.

> **Email on hosts that block SMTP:** some platforms (Render free, Railway Hobby) block outbound SMTP. Vercel blocks only port 25, so port 587 works there. If a host blocks it, the send still creates the private card link and shows it in the admin panel, so you can deliver it yourself.

## 6. Security

- Password hashed with PBKDF2-HMAC-SHA256 (600,000 iterations, random salt).
- Server-side sessions in `HttpOnly`, `SameSite=Lax` cookies; `Secure` when the public URL is HTTPS.
- CSRF token required on every state-changing admin request.
- Login limited to 5 attempts / 15 minutes per IP; contact form 5 / 10 minutes; sending 30 / hour.
- Request bodies capped at 64 KB; static paths are traversal-safe.
- Strict Content-Security-Policy on the admin panel and card pages.
- Email addresses validated, header injection blocked, all rendered values HTML-escaped.
- Admin API returns no data without a valid session.

## 7. Tests

```bash
python3 backend/tests/test_api.py     # local server, file store
python3 backend/tests/test_wsgi.py    # Vercel path, Redis store (needs Flask)
```

`test_api.py` starts a real server on a random port with a temporary data folder and checks auth, CSRF, settings, card rendering, `.vcf` download, dry-run email, CORS, the contact inbox, rate limits, revocation and password changes.

`test_wsgi.py` drives `app.py` through WSGI against a fake Upstash server, including a simulated cold start, so the serverless path is tested without deploying. It needs Flask installed (`pip install flask`).

## API summary

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/api/health` | public | service status |
| POST | `/api/login` | public | sign in |
| POST | `/api/logout` | cookie | sign out |
| GET | `/api/me` | session | session + CSRF token |
| GET/PUT | `/api/settings` | session | card/profile settings |
| POST | `/api/password` | session + CSRF | change password |
| POST | `/api/logout-all` | session + CSRF | end all sessions |
| GET/POST | `/api/cards` | session | list / create card links |
| POST | `/api/cards/<id>/revoke` | session + CSRF | revoke a link |
| DELETE | `/api/cards/<id>` | session + CSRF | delete a link |
| GET | `/api/sends` | session | send history |
| POST | `/api/send` | session + CSRF | create link + email it |
| GET | `/api/messages` | session | contact inbox |
| POST | `/api/messages/<id>/read` | session + CSRF | mark read |
| POST | `/api/messages/read-all` | session + CSRF | mark all read |
| DELETE | `/api/messages/<id>` | session + CSRF | delete message |
| GET | `/api/stats` | session | dashboard numbers |
| POST | `/api/contact` | public + CORS | portfolio contact form |
| GET | `/c/<token>` | public | visiting card page |
| GET | `/c/<token>.vcf` | public | contact download |
