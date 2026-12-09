# Portfolio backend

A small, dependency-free Python backend for the portfolio:

- **Admin panel** at `/admin` — password protected, only you can open it.
- **Digital visiting cards** — create a private link, email it to a visitor, they get a polished card page with email / phone / WhatsApp / website buttons and a **Save contact** (`.vcf`) download.
- **Contact inbox** — messages from the portfolio's contact form are stored and shown in the admin panel, with optional email notification.
- **No build step, no pip packages, no database server** — just Python 3.9+ and a JSON file.

```
backend/
├── server.py          HTTP server, routes, card rendering
├── config.py          environment configuration
├── store.py           JSON storage with atomic writes
├── security.py        password hashing, sessions, rate limits, validation
├── mailer.py          SMTP delivery (with dry-run fallback)
├── templates/admin.html
├── static/admin.css · admin.js · admin-icon.svg
├── tests/test_api.py  40 end-to-end checks
└── data/              db.json + outbox.jsonl (git-ignored, private)
```

## 1. Run it locally

```bash
# from the repository root
python3 backend/server.py --set-password     # once: choose an admin password
python3 backend/server.py
```

Open **http://127.0.0.1:8787/admin** and sign in.

Your data lives in `backend/data/db.json`. Back it up by copying that folder.
The admin password is stored only as a salted PBKDF2-SHA256 hash.

Useful flags:

```bash
python3 backend/server.py --port 8788
python3 backend/server.py --host 0.0.0.0 --public-url https://cards.example.com
```

## 2. Send a card

1. **Card details** — name, role, tagline, email, phone, availability, skills, links, accent colour, expiry.
2. **Send card** — enter the visitor's email and an optional note.
3. Without SMTP configured, sending runs in **dry-run** mode: nothing is emailed, the message is saved to `backend/data/outbox.jsonl`, and the private link appears in the panel so you can send it yourself.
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

The static site works with `mailto:` by default. To route messages into this backend instead, set the form's endpoint to your deployed API:

```html
<form id="contact-form" data-endpoint="https://your-api.example.com/api/contact" ...>
```

The current script already validates fields, posts JSON, shows success/timeout/error states, and falls back to email with JavaScript disabled.

The portfolio origin is allowed by default (`https://bibhushanbastola-dev.github.io`). For a custom domain add:

```bash
export PORTFOLIO_ALLOWED_ORIGINS="https://your-domain.com"
```

## 5. Deploy

GitHub Pages cannot run this server. Use any Python host; the repository includes a **Render** blueprint (`render.yaml`).

Render (free tier):

1. Create a free account at <https://render.com> and connect GitHub.
2. **New → Blueprint**, pick this repository. Render reads `render.yaml`.
3. Set the secret environment variables when prompted: `PORTFOLIO_ADMIN_PASSWORD`, `SMTP_USER`, `SMTP_PASS`, `SMTP_FROM`.
4. Deploy, then open `https://<service>.onrender.com/admin`.

**Free-tier disk is ephemeral:** `backend/data/` resets when the service restarts or redeploys, which deletes cards and messages. For durable storage, attach a Render disk mounted at `/var/data` and set:

```bash
PORTFOLIO_DATA_DIR=/var/data
```

Any other host works the same way:

```bash
python3 backend/server.py --host 0.0.0.0 --port $PORT --public-url https://your-host
```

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
python3 backend/tests/test_api.py
```

Starts a real server on a random port with a temporary data folder and checks auth, CSRF, settings, card rendering, `.vcf` download, dry-run email, CORS, the contact inbox, rate limits, revocation and password changes.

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
