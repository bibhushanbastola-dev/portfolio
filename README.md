# Bibhushan Shree Bastola — Portfolio

A personal portfolio for a frontend-focused developer and first-year BIT student in Kathmandu, Nepal.

Built from scratch with **HTML, CSS, and vanilla JavaScript** — no frameworks, no build step, no trackers.

## Live site

https://bibhushanbastola-dev.github.io/portfolio/

## What's inside

- **Liquid-glass design system** — layered translucent surfaces, gradient borders, specular sheen, and an obsidian + crimson palette.
- **Liquid light** — a lightweight WebGL shader paints scrolling crimson caustics behind the page; the CSS aurora is the fallback when WebGL is unavailable or motion is reduced.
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
├── .github/workflows/deploy.yml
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

## Adding social links

When you're ready, add a row of links to the hero or footer. There are intentionally no social links right now, and no placeholder profiles.

## Contact form

The form works without a backend: it validates the fields and opens the visitor's email app with the message pre-filled. No data is stored.

To send submissions through a form service instead, add your endpoint to the form:

```html
<form id="contact-form" data-endpoint="https://formspree.io/f/your-id" ...>
```

The script will then `POST` JSON and show success, timeout, and error states. Keep the `action="mailto:..."` attribute as the no-JavaScript fallback.

## Editing content

All copy lives in `index.html`. The design tokens — colors, radii, easing, container width — are at the top of `assets/css/style.css`.

---

Designed and built by Bibhushan Shree Bastola.
