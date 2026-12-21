# Spree routes

Public running routes for the Spree run app: `routes.json` lists each route (id, name, km, GPX and PNG URL).
GPX files open in Komoot, OsmAnd or any app that imports GPX for turn-by-turn navigation.

Generated from the sports repo (`tools/routes`) and curated community submissions via `routes.runspree.app`.

Routes marked "(neu)" (6, 9-treptow, 15, 18, 19, 26, 32) are drawn from map data, not from a run: built from
[BBBike](https://github.com/eserte/bbbike)'s Berlin data (GPL) with the fewest traffic lights, `km_min`/`km_max` are the
map length. All others come from GPS runs.

## Viewer features (`https://routes.runspree.app/`)

- **Find running routes**: Leaflet map with "nur Routen in diesem Bereich", client-side place search via OpenStreetMap / Nominatim (throttled, on submit only, with attribution), distance filter buckets (`Alle`, `≤ 8 km`, `9–15 km`, `16–24 km`, `25+ km`), and list sorting by distance from the searched place or map center.
- **"In Spree planen" button**: every route card links to the HTTPS trampoline:
  `https://routes.runspree.app/plan?route=<id>&name=<urlencoded>&km=<km>&catalogue=https%3A%2F%2Froutes.runspree.app%2Froutes.json`
  which forwards to `spree://plan?route=<id>&name=<urlencoded>&km=<km>&catalogue=<urlencoded>` (with a fallback page linking to `https://runspree.app/` if Spree is not installed). Missing `name`/`km` are filled from `routes.json`.

## Route submission service (`routes.runspree.app`)

Located in [`service/`](service/), deployed as a hardened container on valine (`127.0.0.1:18083`) behind Caddy.

- `GET`/`HEAD /`: serves the static route viewer (`index.html`, `routes.json`, `gpx/`, `png/`, `thumb/`, `/run/`, `/plan`). `/service` and `/.git` are not web-accessible.
- `GET`/`HEAD /plan`: HTTPS trampoline to `spree://plan?...`.
- `GET`/`HEAD /submit`: upload form for GPX, TCX, or FIT files (max 10 MB, content-based detection, XML DTD/entities disabled).
- `POST /submit` (`POST /api/submit` for JSON): validates GPS track points, strips all heart rate, timestamps, elevation, extensions, device/creator metadata, and personal data into a geometry-only GPX, stores the raw file in a private non-web-accessible quarantine directory (`/var/lib/spree-routes/quarantine`), and records metadata (including private contact email) in SQLite (`/var/lib/spree-routes/submissions.db`).
- **FIT workouts**: if an uploaded FIT contains `workout`/`workout_step` messages (e.g. from Spree), the service extracts a sanitized workout summary JSON and intervals.icu-style workout text (matching Spree's `WorkoutText.fromSteps` / `spree://workout` format; repeats collapsed, HR zone tags preferred over raw bpm, event IDs and measured lap HR stripped) alongside the submission metadata for review.
- Nothing uploaded goes public automatically.

### Redeploy

```bash
/home/marcus/web/spree-routes/service/redeploy.sh
```

Pulls `origin/main`, builds `valine/spree-routes:<short-sha>`, updates the compose image tag in `marcust/valine/stacks/spree-routes/compose.yaml`, restarts the container, and checks `http://127.0.0.1:18083/healthz`.

### Review CLI

Run on valine (uses `uv` with `defusedxml`, `staticmap`, and `pillow`):

```bash
REVIEW=/home/marcus/web/spree-routes/service/spree-routes-review

# List pending submissions (emails hidden unless --show-email is passed; Wkt shows workout step count)
$REVIEW list
$REVIEW list --status all

# Show full metadata, private email, start/end coords, OSM preview link,
# plus extracted workout text and spree://workout link when present
$REVIEW show <id>

# Dry-run or approve (simplifies to ~10 m, writes clean GPX, renders PNG and 360 px thumbnail,
# updates routes.json, commits & pushes to main, deletes quarantined original)
$REVIEW approve <id> --route-id <slug> --dry-run
$REVIEW approve <id> --route-id <slug> [--name "Display Name"] [--km 10] [--no-push]

# Reject and delete quarantined original (+ sanitized GPX)
$REVIEW reject <id> --reason "Too close to residential address"

# Permanently delete a submission row and its files (e.g. test cleanup)
$REVIEW delete <id>
```

## Docs

How the Spree run app works with files and plans:

- [docs/fit-fields.md](docs/fit-fields.md): the FIT files Spree writes, with every `spree_*` developer field.
- [docs/intervals-icu-fields.md](docs/intervals-icu-fields.md): what Spree reads from and writes to intervals.icu,
  including the `spree:` event tags.
- [docs/planning-workouts-for-spree.md](docs/planning-workouts-for-spree.md): a brief for a coach agent that plans
  intervals.icu workouts for Spree: supported workout types, encoding, spoken cues, pitfalls, examples and a checklist.
- [docs/route-catalogue.md](docs/route-catalogue.md): the `routes.json` format, so you can host your own route catalogue
  and point Spree at it.
