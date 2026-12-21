# Route catalogue (`routes.json`)

A route catalogue is a JSON file listing running routes. A plan refers to a route by its id (the intervals.icu event tag
`spree:route=<id>`), and Spree then shows the route's picture on the start and run screens, with a 🧭 Navigation
button that hands its GPX to Komoot, OsmAnd or any other app that opens GPX files.

[`routes.json`](../routes.json) in this repository is a working example. You can host your own catalogue anywhere.

## Using a catalogue

1. Put `routes.json`, the GPX files and the pictures on any public HTTPS host (GitHub Pages, your own web server, …).
2. In Spree: Settings → Connections → Plan → **Route catalogue (routes.json URL)**, enter the file's URL. The setting is
   empty by default, and then Spree fetches nothing and shows no routes.
3. Tag a planned run in intervals.icu with `spree:route=<id>`, and if you want, `spree:route_extra_km=<km>` for an out-and-back
   extension ("+ 1.5 km out and back"). See [intervals-icu-fields.md](intervals-icu-fields.md#spree-event-tags).

## Format

One JSON object with a `routes` array:

```json
{
  "routes": [
    {
      "id": "10",
      "name": "Treptower Hafen",
      "km": 10,
      "gpx": "https://example.org/routes/gpx/10.gpx",
      "png": "https://example.org/routes/png/10.png",
      "thumb": "https://example.org/routes/thumb/10.png"
    }
  ]
}
```

| Field | Type | Required | What Spree does with it |
|---|---|---|---|
| `id` | string (a number also works) | yes | the key that `spree:route=<id>` refers to; entries without an id are skipped. Also names the cached files, so keep ids stable |
| `name` | string | no (default "Route") | shown next to the picture ("🗺️ Treptower Hafen") and used as the picture's description |
| `km` | number | no | read, not shown today |
| `gpx` | URL to a GPX file | no | without it there is no Navigation button. Shared as `application/gpx+xml` |
| `png` | URL to an image (PNG or JPEG) | no | the picture on the route card (shown 170 dp high, cropped to the width; tap to zoom). Without it the card shows only the name and button |
| `thumb` | URL to a small preview image (PNG, ~360 px wide) | no | used by Spree's route picker rows for fast loading (falls back to `png` when absent; the full view continues to use `png`) |

Any other field is ignored, so a catalogue can carry its own data. This repository's file adds `km_min` and `km_max`
(the measured length range) and `bbox` (`[south, west, north, east]`), which Spree does not use.

## Caching and offline use

- Spree keeps the last catalogue it fetched and uses it offline. It looks a route id up in that copy first, and fetches
  the catalogue again only when the id is not in it.
- A route's GPX and picture are downloaded the first time they are needed and then kept, named after the route id.
  To publish a new picture or track for a route, give it a new id; otherwise phones that already have it keep the
  old files.

## Privacy

Routes in a public catalogue are public. Start and end the tracks away from your door (this repository cuts every
track at a street corner), and leave out routes that show where you live.
