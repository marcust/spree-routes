# Spree routes

Public running routes for the Spree run app: `routes.json` lists each route (id, name, km, GPX and PNG URL).
GPX files open in Komoot, OsmAnd or any app that imports GPX for turn-by-turn navigation.

Generated from the sports repo (`tools/routes`); do not edit by hand.

## Docs

How the Spree run app works with files and plans:

- [docs/fit-fields.md](docs/fit-fields.md): the FIT files Spree writes, with every `spree_*` developer field.
- [docs/intervals-icu-fields.md](docs/intervals-icu-fields.md): what Spree reads from and writes to intervals.icu,
  including the `spree:` event tags.
- [docs/planning-workouts-for-spree.md](docs/planning-workouts-for-spree.md): a brief for a coach agent that plans
  intervals.icu workouts for Spree: supported workout types, encoding, spoken cues, pitfalls, examples and a checklist.
