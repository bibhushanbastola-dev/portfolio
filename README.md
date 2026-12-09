# Bibhushan Shree Bastola — Portfolio

A personal portfolio for a frontend-focused developer and first-year BIT student in Kathmandu, Nepal.

Built from scratch with **HTML, CSS, and vanilla JavaScript** — no frameworks, no build step, no trackers.

## Live site

https://bibhushanbastola-dev.github.io/portfolio/

## What's inside

- **Liquid-glass design system** — layered translucent surfaces, gradient borders, specular sheen, and an obsidian + violet palette.
- **Scroll choreography** — intersection-based reveals, a reading progress bar, active-section navigation, ambient parallax, and card tilt.
- **Motion with respect** — every animation is disabled or simplified under `prefers-reduced-motion`.
- **Progressive enhancement** — content is fully visible and navigable without JavaScript. If the script fails, a safety net reveals the page.
- **Graceful error handling** — inline form validation, a `mailto:` fallback, request timeouts, clipboard fallback, offline feedback, and a styled 404.
- **Accessible by default** — semantic landmarks, skip link, visible focus rings, labelled form fields, `aria-live` status messages, and keyboard-friendly navigation.
- **No external requests** — system font stack, inline SVG, and CSS-only artwork. Nothing is fetched from a third party.

## Structure

```
.
├── index.html
├── 404.html
├── assets/
│   ├── css/style.css
│   ├── js/main.js
│   ├── favicon.svg
│   ├── apple-touch-icon.png
│   ├── og.png
│   └── manifest.webmanifest
├── backend/
│   ├── server.py          admin panel, cards, contact inbox
│   ├── config.py · store.py · security.py · mailer.py
│   ├── templates/admin.html
│   ├── static/admin.css · admin.js
│   ├── tests/test_api.py · test_wsgi.py
│   └── README.md
├── app.py                 Vercel (WSGI) entry point
├── vercel.json            Vercel function config
├── .github/workflows/deploy.yml
├── render.yaml
├── robots.txt
├── sitemap.xml
└── README.md
```

## Run locally

No build step. Serve the folder with any static server:

```bash
python3 -m http.server 8080
```

Then open <http://localhost:8080>.

You can also open `index.html` directly, though a local server matches production more closely.

## Deploying

The included GitHub Actions workflow deploys the site to GitHub Pages on every push to `main`.

GitHub Pages is already enabled for this repository with **Source: GitHub Actions**. To deploy, just push to `main` — or run **Actions → Deploy to GitHub Pages → Run workflow** manually.

If you ever disable Pages and need to re-enable it, open **Settings → Pages** and set **Source** to **GitHub Actions**.

## Backend: admin panel & digital visiting cards

GitHub Pages cannot run a server, so `backend/` is a separate Python app. It adds:

- a **password-protected admin panel** (`/admin`) that only you can open;
- **digital visiting cards** — send a visitor a private link by email; they see a polished card with email, phone, WhatsApp and website buttons plus a **Save contact** (`.vcf`) download;
- **link control** — every send gets its own link that you can revoke or delete;
- a **contact inbox** — messages from the site's form are stored in the panel (optional email notification);
- **email delivery** via SMTP, with a safe dry-run mode when SMTP is not configured.

Run it locally:

```bash
python3 backend/server.py --set-password   # once
python3 backend/server.py
```

Then open <http://127.0.0.1:8787/admin>.

### Deploy it

- **Vercel (free, no card):** import the repo, add `PORTFOLIO_ADMIN_PASSWORD`, `UPSTASH_REDIS_REST_URL` and `UPSTASH_REDIS_REST_TOKEN` (a free Upstash Redis database). `app.py` and `vercel.json` are already set up. Cards and messages persist in Redis.
- **Render (about $7/month):** the included `render.yaml` blueprint runs an always-on service with a 1 GB disk.

Full setup, SMTP (Gmail app password), Vercel step-by-step, and security notes are in **[backend/README.md](backend/README.md)**. Data lives in `backend/data/` locally and in Redis on Vercel; neither is committed.

The static site keeps working on its own; the backend is optional infrastructure you run and control.

## Adding social links

When you're ready, add a row of links to the hero or footer. There are intentionally no social links right now, and no placeholder profiles.

## Contact form

The form works without a backend: it validates the fields and opens the visitor's email app with the message pre-filled. No data is stored.

To send submissions through a form service instead, add your endpoint to the form:

```html
<form id="contact-form" data-endpoint="https://formspree.io/f/your-id" ...>
```

or point it at your own backend (`data-endpoint="https://your-api.example.com/api/contact"`), where messages land in the admin inbox. The script then `POST`s JSON and shows success, timeout, and error states. Keep the `action="mailto:..."` attribute as the no-JavaScript fallback.

## Editing content

All copy lives in `index.html`. The design tokens — colors, radii, easing, container width — are at the top of `assets/css/style.css`.

---

Designed and built by Bibhushan Shree Bastola.
