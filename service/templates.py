"""Self-contained HTML templates styled to match runspree.app (zero external assets)."""
from __future__ import annotations

import html
import json
from typing import Any

BASE_CSS = """
:root {
  --bg0: #050713; --bg1: #0b0b24; --bg2: #190b30; --surface: #111538;
  --text: #eaf2ff; --dim: #8a97be; --soft: #c3ceea; --ink: #050814;
  --cyan: #2ee6ff; --green: #3dffa0; --pink: #ff4fa3; --purple: #b36bff; --red: #ff5a6e;
}
* { box-sizing: border-box; }
html { background: var(--bg0); }
body {
  margin: 0; color: var(--text); min-height: 100vh;
  font: 16px/1.6 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  background:
    radial-gradient(80vw 60vh at 0% 10%, #2ee6ff24, transparent 70%),
    radial-gradient(90vw 70vh at 100% 90%, #ff4fa31f, transparent 70%),
    linear-gradient(180deg, var(--bg0), var(--bg1) 50%, var(--bg2));
  background-attachment: fixed;
}
main { max-width: 680px; margin: 0 auto; padding: 24px 18px 64px; }
nav { display: flex; align-items: center; gap: 18px; flex-wrap: wrap; margin-bottom: 24px; font-size: 15px; }
nav a { color: var(--soft); text-decoration: none; }
nav a:hover { color: var(--text); }
nav a.brand {
  margin-right: auto; font-weight: 900; font-style: italic; letter-spacing: .06em; font-size: 20px;
  background: linear-gradient(90deg, var(--cyan), var(--green), var(--pink));
  -webkit-background-clip: text; background-clip: text; color: transparent;
}
h1 { font-size: 2rem; line-height: 1.2; margin: 8px 0 12px; color: var(--text); }
h1 span { color: var(--cyan); }
p.lead { color: var(--soft); margin: 0 0 22px; }
.card {
  background: #111538cc; border: 1px solid #2ee6ff55; border-radius: 18px; padding: 24px;
  box-shadow: 0 0 26px #2ee6ff1f, inset 0 0 24px #ffffff05;
}
.field { margin-bottom: 18px; }
label { display: block; font-weight: 600; margin-bottom: 6px; color: var(--text); }
.hint { display: block; font-size: 13px; color: var(--dim); margin-top: 4px; }
input[type="text"], input[type="email"], input[type="file"] {
  width: 100%; padding: 11px 13px; border-radius: 10px; border: 1px solid #b36bff66;
  background: #070a1c; color: var(--text); font: inherit;
}
input[type="text"]:focus, input[type="email"]:focus, input[type="file"]:focus {
  outline: none; border-color: var(--cyan); box-shadow: 0 0 0 3px #2ee6ff28;
}
.check { display: flex; gap: 10px; align-items: flex-start; cursor: pointer; font-weight: 400; color: var(--soft); font-size: 14.5px; }
.check input { margin-top: 4px; accent-color: var(--cyan); width: 18px; height: 18px; flex: 0 0 auto; }
.hp { position: absolute; left: -10000px; top: auto; width: 1px; height: 1px; overflow: hidden; }
.btn {
  display: inline-block; padding: 12px 22px; border-radius: 12px; border: 0; font: inherit;
  font-weight: 700; cursor: pointer; text-decoration: none;
  background: linear-gradient(90deg, var(--cyan), var(--green)); color: var(--ink);
  box-shadow: 0 0 22px #2ee6ff44;
}
.btn.secondary {
  background: transparent; color: var(--cyan); border: 1px solid #2ee6ff88; box-shadow: none; margin-left: 8px;
}
.alert {
  border-radius: 12px; padding: 12px 16px; margin-bottom: 18px; font-size: 15px;
  background: #ff5a6e1f; border: 1px solid #ff5a6e99; color: #ffd4da;
}
.ok {
  border-radius: 12px; padding: 14px 16px; margin-bottom: 18px;
  background: #3dffa01a; border: 1px solid #3dffa088; color: #d8ffec;
}
dl { display: grid; grid-template-columns: max-content 1fr; gap: 8px 16px; margin: 16px 0 24px; font-size: 15px; }
dt { color: var(--dim); }
dd { margin: 0; color: var(--text); font-family: ui-monospace, SFMono-Regular, Menlo, monospace; word-break: break-word; }
footer { margin-top: 32px; color: var(--dim); font-size: 13px; }
footer a { color: var(--soft); }
"""


def _page(title: str, body: str) -> str:
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{html.escape(title)}</title>\n"
        f"<style>{BASE_CSS}</style>\n"
        "</head>\n"
        "<body>\n<main>\n"
        "<nav>"
        '<a class="brand" href="https://runspree.app/">SPREE</a>'
        '<a href="/">Browse routes</a>'
        '<a href="/submit">Share a route</a>'
        '<a href="https://runspree.app/">runspree.app</a>'
        "</nav>\n"
        f"{body}\n"
        '<footer>Submissions are reviewed manually before appearing in the public catalogue. '
        '<a href="https://runspree.app/privacy.html">Privacy</a></footer>\n'
        "</main>\n</body>\n</html>\n"
    )


def render_submit_form(
    error: str | None = None,
    suggested_name: str = "",
) -> str:
    err_html = f'<div class="alert" role="alert">{html.escape(error)}</div>' if error else ""
    safe_name = html.escape(suggested_name, quote=True)
    body = f"""
<h1><span>Share</span> your route</h1>
<p class="lead">Submit a running route for review. Nothing goes public automatically — we strip heart rate, timestamps, device metadata, and personal data right on upload and keep only track geometry.</p>
<div class="card">
  {err_html}
  <form method="post" action="/submit" enctype="multipart/form-data">
    <div class="field">
      <label for="file">Route file (GPX, TCX, or FIT)</label>
      <input id="file" name="file" type="file" accept=".gpx,.tcx,.fit" required>
      <span class="hint">Max 10 MB. File type is detected from content, not extension. Trim start/end away from your home before uploading.</span>
    </div>
    <div class="field">
      <label for="suggested_name">Suggested route name</label>
      <input id="suggested_name" name="suggested_name" type="text" minlength="2" maxlength="120" required value="{safe_name}" placeholder="e.g. Treptower Park 10k Loop">
    </div>
    <div class="field">
      <label for="contact_email">Contact email (private)</label>
      <input id="contact_email" name="contact_email" type="email" maxlength="254" required placeholder="you@example.com">
      <span class="hint">Only stored privately in our review database so we can reach you if needed. Never published, never committed to git.</span>
    </div>
    <div class="hp" aria-hidden="true">
      <label for="website">Website</label>
      <input id="website" name="website" type="text" tabindex="-1" autocomplete="off">
    </div>
    <div class="field">
      <label class="check">
        <input type="checkbox" name="consent" value="yes" required>
        <span>I confirm I have the right to share this route and consent to its anonymized track geometry being published in the public Spree route catalogue after review. Heart rate, timestamps, elevation, and device metadata are stripped automatically.</span>
      </label>
    </div>
    <button class="btn" type="submit">Submit for review</button>
    <a class="btn secondary" href="/">Browse routes</a>
  </form>
</div>
"""
    return _page("Share your route · Spree Routes", body)


def render_success(result: dict[str, Any]) -> str:
    bbox = result["bbox"]
    bbox_str = f"[{bbox[0]:.6f}, {bbox[1]:.6f}, {bbox[2]:.6f}, {bbox[3]:.6f}]"
    workout_html = ""
    if result.get("workout_text"):
        steps = int(result.get("workout_steps") or 0)
        wtxt = html.escape(str(result["workout_text"]))
        workout_html = (
            f'<div class="field"><label>Detected workout ({steps} steps)</label>'
            f'<pre style="background:#050814cc;border:1px solid #b36bff55;border-radius:12px;'
            f'padding:12px 14px;overflow-x:auto;font-size:13.5px;color:#eaf2ff">{wtxt}</pre></div>'
        )
    body = f"""
<h1>Route <span>received</span></h1>
<div class="card">
  <div class="ok">Thank you! Your submission is queued for manual review. Nothing is published automatically.</div>
  <dl>
    <dt>Submission ID</dt><dd>{html.escape(str(result["id"]))}</dd>
    <dt>Status</dt><dd>{html.escape(str(result["status"]))}</dd>
    <dt>Suggested name</dt><dd>{html.escape(str(result["suggested_name"]))}</dd>
    <dt>Detected format</dt><dd>{html.escape(str(result["format"]).upper())}</dd>
    <dt>Distance</dt><dd>{float(result["km"]):.2f} km</dd>
    <dt>Track points</dt><dd>{int(result["point_count"])}</dd>
    <dt>Bounding box</dt><dd>{html.escape(bbox_str)}</dd>
  </dl>
  {workout_html}
  <p class="hint">Heart rate, timestamps, device metadata, and personal data were stripped from the stored preview track.</p>
  <div style="margin-top:20px">
    <a class="btn" href="/">Browse routes</a>
    <a class="btn secondary" href="/submit">Submit another</a>
  </div>
</div>
"""
    return _page("Submission received · Spree Routes", body)


def render_plan_trampoline(
    route_id: str,
    name: str | None,
    km: str | None,
    catalogue: str,
    deep_link: str,
    route_found: bool,
) -> str:
    label_parts = []
    if km:
        label_parts.append(f"{km} km")
    label_parts.append(name or f"Route {route_id}")
    heading = " · ".join(label_parts)
    back_href = f"/#{html.escape(route_id, quote=True)}"
    safe_link = html.escape(deep_link, quote=True)
    safe_cat = html.escape(catalogue)
    note = "" if route_found else '<p class="hint">Hinweis: Diese Route steht nicht im lokalen Katalog; die ID wird trotzdem übergeben.</p>'
    body = f"""
<h1>In <span>Spree</span> planen</h1>
<p class="lead">Öffnet den Plan-Dialog in Spree mit der ausgewählten Route.</p>
<div class="card">
  <dl>
    <dt>Route</dt><dd>{html.escape(heading)}</dd>
    <dt>Route-ID</dt><dd>{html.escape(route_id)}</dd>
    <dt>Katalog</dt><dd>{safe_cat}</dd>
  </dl>
  {note}
  <p style="margin:20px 0 12px">
    <a class="btn" id="open" href="{safe_link}">In Spree planen</a>
    <a class="btn secondary" href="{back_href}">Route im Browser ansehen</a>
  </p>
  <p class="hint">Öffnet sich Spree nicht automatisch? Spree ist eine Android-Lauf-App: <a href="https://runspree.app/">Spree holen · runspree.app</a> (oder prüfe App-Info → Standardmäßig öffnen).</p>
</div>
<script>setTimeout(function(){{window.location.href={json.dumps(deep_link)};}},150);</script>
"""
    return _page(f"In Spree planen · {heading}", body)


def render_plan_error(message: str) -> str:
    body = f"""
<h1>In <span>Spree</span> planen</h1>
<div class="card">
  <div class="alert" role="alert">{html.escape(message)}</div>
  <a class="btn" href="/">Routen durchsuchen</a>
</div>
"""
    return _page("Route fehlt · Spree Routes", body)
