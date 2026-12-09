# Spree routes

Public running routes for the Spree run app: `routes.json` lists each route (id, name, km, GPX and PNG URL).
GPX files open in Komoot, OsmAnd or any app that imports GPX for turn-by-turn navigation.

Generated from the sports repo (`tools/routes`); do not edit by hand.

Routes marked "(neu)" (6, 9-treptow, 15, 18, 19, 26, 32) are drawn from map data, not from a run: built from
[BBBike](https://github.com/eserte/bbbike)'s Berlin data (GPL) with the fewest traffic lights, `km_min`/`km_max` are the
map length. All others come from GPS runs.

## Docs

How the Spree run app works with files and plans:

- [docs/fit-fields.md](docs/fit-fields.md): the FIT files Spree writes, with every `spree_*` developer field.
- [docs/intervals-icu-fields.md](docs/intervals-icu-fields.md): what Spree reads from and writes to intervals.icu,
  including the `spree:` event tags.
- [docs/planning-workouts-for-spree.md](docs/planning-workouts-for-spree.md): a brief for a coach agent that plans
  intervals.icu workouts for Spree: supported workout types, encoding, spoken cues, pitfalls, examples and a checklist.
- [docs/route-catalogue.md](docs/route-catalogue.md): the `routes.json` format, so you can host your own route catalogue
  and point Spree at it.
