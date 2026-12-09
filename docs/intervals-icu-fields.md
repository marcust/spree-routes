# Spree and intervals.icu

Spree takes its plan from intervals.icu and gives the finished run back to it. This page lists every field Spree reads
and writes, as the app does it today. For how to plan workouts that run well in Spree, see
[planning-workouts-for-spree.md](planning-workouts-for-spree.md); for the run file, see [fit-fields.md](fit-fields.md).

Numbers in examples are example values (an example athlete with threshold pace 4:30/km, LTHR 170 and max HR 190), not
anyone's data.

## Access

- API base `https://intervals.icu/api/v1`, HTTP Basic auth with intervals.icu's fixed API-key user name and the
  athlete's API key as the password.
- Athlete id `0` (the key's own athlete) unless one is set in the app.
- Everything read is cached on the phone, so the start screen and the run work offline with the last copy.

## What Spree reads

### Planned runs: events

`GET /athlete/{id}/events?oldest=<today>&newest=<today+21>&category=WORKOUT,RACE_A,RACE_B,RACE_C&resolve=true`

The run history also reads past planned runs (last 365 days) and one day's events the same way.

`resolve=true` matters: intervals.icu then adds `_pace` (m/s) and `_hr` (bpm) to each step, resolved against the
athlete's sport settings.

#### Event fields

| Field | Use |
|---|---|
| `type` | only `Run`, `VirtualRun` (run as `Run`) and `Walk` are taken; everything else is ignored |
| `category` | `WORKOUT` → a workout; `RACE_A`, `RACE_B`, `RACE_C` → race mode. `NOTE` and others are not fetched |
| `id` | the event id: pairs the upload with the plan and goes into the FIT file |
| `name` | title. Shown, spoken in the briefing (a leading emoji and a trailing ` - <n> km` are left out), and the base of the activity name. Races: the last `h:mm:ss` in it is the goal time; without a `distance`, "Halb"/"Half" in the name means 21.0975 km and "Marathon" 42.195 km |
| `description` | passed on to the uploaded activity under `--- Plan ---`; a few lines are read as fallbacks (below) |
| `workout_doc` | the structured workout (below); without steps the run is a free run (or a race) |
| `workout_doc.duration`, else `moving_time` | planned duration: briefing, fuel timing, "time left" |
| `workout_doc.distance`, else `distance` | planned distance: briefing, "distance left" |
| `distance` | races: race distance in m (see `name` for the fallback) |
| `time_target` | races: goal time in s, when the name has no `h:mm:ss` |
| `tags` | `spree:` tags (below); other tags are ignored |

Fields Spree does not read: `distance_target`, `load_target`, `indoor`, `start_date_local` (the day comes from the
query), `external_id`, `color`, attachments.

#### workout_doc steps

Spree reads `workout_doc.steps`. A step with `steps` inside is a repeat: `reps` times its inner steps, at any depth
(repeats inside repeats work). Spree flattens everything into one list; each expansion of a repeat block is a "set".

| Step field | Use |
|---|---|
| `text` | the step name; spoken. Empty → "Zügig" for hard steps, "Trabpause" ("Recovery jog" in English) for the recovery between hard steps, "Locker" otherwise. Some names change behaviour (see the planning page): `Testlauf`, `Progression`, `Gehen`/`Gehpause`, `Steigerung`, `Antritt`, `Einlaufen` |
| `distance` | m; the step ends on this distance (GPS) |
| `duration` | s; the step ends on this time if it has no `distance`. On distance steps intervals.icu adds an estimated duration: Spree uses it for countdowns, the briefing, the HR-ended maximum and the short-step fallback |
| `reps`, `steps` | repeats |
| `pace` | `{"units":"%pace","value":106}` or `{"units":"%pace","start":80,"end":85}`; absolute paces work through `_pace` |
| `_pace` | resolved pace in m/s (`value`, `start`, `end`) |
| `hr` | `{"units":"hr_zone","value":2}`, `{"units":"hr_zone","start":3,"end":4}`, `{"units":"%lthr",...}`, `{"units":"%hr",...}` (% of max) |
| `_hr` | resolved HR in bpm; used for `%lthr` / `%hr` / bpm targets, not for zones |
| `ramp`, `warmup`, `cooldown`, `cadence`, `power`, `intensity` | ignored |

Targets:

- **Pace, single value:** Spree builds its own band: ±5 % on hard steps, ±8 % on easy and recovery steps (on pace, in
  the app's settings). The single value is what it speaks.
- **Pace, range:** used as it is.
- **HR zone (`Zn HR`):** resolved against Spree's own zones (the zone model chosen in the app, by default the
  intervals.icu zones from the sport settings), not against intervals.icu's resolved `_hr`. Zone N spans from one above
  the previous zone's top to its own top; `Z3-Z4 HR` spans Z3's bottom to Z4's top.
- **HR as %LTHR, %max or bpm:** read from `_hr` as a range; a single value gets ±3 bpm.
- **Both pace and HR on one step:** on a hard step HR leads and pace is only shown; on an easy or recovery step the HR
  band is a cap (ceiling) and the pace is shown.

How a step is classified (this decides the cues):

| Kind | Rule |
|---|---|
| HARD | pace target at 90 % of threshold pace or faster (a range counts by its fast end); or no pace and an HR zone of 3 or higher; or no pace and an HR target that is not a zone (%LTHR, %max, bpm) |
| RECOVERY | a step that would be EASY, right after a HARD step, with another pace-HARD step later in the workout |
| EASY | any other step with a target |
| TEST | no target at all and the name starts with `Testlauf`: the LTHR field test |
| OPEN | no target at all: structural cues only |

A HARD step named `Testlauf…` is a time trial; a HARD step named `Progression…` with a pace range is a progression.

#### Description lines (fallbacks)

Spree never takes targets from text. It reads these lines when the matching tag is missing:

| Line | Use | Tag that replaces it |
|---|---|---|
| `🎧 Playlist: <name>: https://open.spotify.com/…` | Spotify button | `spree:playlist`, `spree:playlist_name` |
| `🗺️ Route: <name>: <https url>` | route picture button and "Strecke: <name>" in the briefing | `spree:route` (button), `spree:route_name` (name only) |
| `Verpflegung mitnehmen` anywhere | fuel cues on | `spree:fuel_carry` (`no` wins over the phrase) |
| A head line containing `Bedingungen` (⚠️ = watch) or `Kein Lauf` / `NO RUN`, then lines up to a blank line; or a line containing `Luft` | conditions in the briefing | `spree:conditions`, `spree:conditions_note` |

### Sport settings

`GET /athlete/{id}/sport-settings`: Spree takes the entry whose `types` contain `Run`.

| Field | Use |
|---|---|
| `threshold_pace` | m/s. Resolves `%pace` and decides which steps are hard (90 % and faster) |
| `lthr` | bpm. Anchor of the zones and of the HR ceiling logic |
| `max_hr` | bpm. The HR ceiling (95 % of it, 97 % in races and time trials) |
| `hr_zones` | zone tops in bpm, the last is max HR, e.g. `[143,152,160,169,174,179,190]` (example). Used for `Zn HR` targets when the zone model is "like intervals.icu" |
| `id` | needed to write the settings back |

Missing values fall back to built-in defaults.

### Past activities (run history)

- `GET /athlete/{id}/activities?oldest=…&newest=…` (last 365 days) and, for the archive, the same since 2000 with
  `fields=id,type,start_date,start_date_local,name,distance,moving_time,average_heartrate,paired_event_id,external_id,file_type`.
  Only `Run` and `VirtualRun` are kept. `external_id` matches intervals.icu activities to Spree's own files.
- `GET /activity/{id}/file` (the original upload, when it is a FIT file), else `GET /activity/{id}/fit-file`
  (intervals.icu's generated FIT). Run data in Spree always comes from FIT files, never from streams.

## What Spree writes

### The finished run: activity upload

`POST /athlete/{id}/activities` (multipart, part `file` = the FIT file) with query parameters:

| Parameter | Value |
|---|---|
| `name` | the event name, with its ` - <n> km` replaced by the distance actually run (e.g. `Lockerer Dauerlauf - 10,1 km`); a run without steps whose name has no ` - <n> km` gets `<name> <n> km` |
| `description` | Spree's run summary (German), then a blank line, `--- Plan ---` and the event's description |
| `external_id` | `spree-<UTC start as ISO instant>`, e.g. `spree-2026-12-05T09:03:12.123Z`; the same id goes to Strava. A repeated upload is a duplicate, not a second activity |
| `paired_event_id` | the event id when the run had a plan, so intervals.icu links the activity to the planned workout |

Timing: the upload waits 2 minutes after Stop (the finish screen can discard the run in that time) and is retried until
it succeeds. Runs under 200 m or under 5 minutes are uploaded only when the athlete taps "upload".

The run summary has: distance, moving time and average pace, stops taken out, one line per hard interval (pace, HR, target,
"✗ verfehlt" when missed from below), minutes above the HR cap, and notes such as walk breaks for the cap, targets the
app eased off, the LTHR test estimate, gel cues and alerts held back on climbs.

### Sport settings write-back

`PUT /athlete/{id}/sport-settings/{settingsId}` with only the fields that change, any of `lthr`, `max_hr`,
`hr_zones`. Spree writes nothing without the athlete's consent:

- **On a tap:** the finish screen of an LTHR test offers to write the test's LTHR; the zone screen can write the zone
  model's values.
- **Automatically,** only after the athlete answered "yes" once (asked once, outside a run), and per switch in
  Settings:
  - **Max HR only goes up:** written only when the strap-measured maximum (highest HR held for 5 s in Spree's own
    chest-strap runs, last 12 months) is above the `max_hr` intervals.icu already has. Never lowered, never from wrist
    data, never from percentiles of ordinary runs. Switch on after "yes".
  - **LTHR only from a test:** the result of an LTHR test run (mean HR of the test's last 20 minutes), written after the
    2-minute discard window. Never from the best 20 minutes of an ordinary run. Switch on after "yes".
  - **Zones opt-in:** with a zone model other than "like intervals.icu" and the "zones" switch on (off by default), the
    model's `hr_zones` are written whenever they differ.
  - When intervals.icu's zones are exactly the Friel zones of the old LTHR and max, they move with a written LTHR or max.
  - Resting HR is never written.
  - Every automatic write is logged in Settings and announced by a notification.
- `threshold_pace` is never written.

### What Spree does not write

Events (no edits to planned workouts, tags or descriptions), wellness, gear, comments.

One internal detail: a race goal changed on the start screen is kept on the phone (as `spree_goal_s` on the cached
event) and is not written to intervals.icu.

## spree: event tags

intervals.icu events have no custom fields, so the plan side passes Spree's metadata as event `tags` of the form
`key=value`. Spree splits each tag at the first `=` and trims both sides; tags without `=` are ignored. A tag wins over
the description line it replaces. List values are separated by commas, so a decimal comma is not possible inside a
list (use a dot).

| Tag | Format, units | Example | Effect |
|---|---|---|---|
| `spree:route` | id of a route in [`routes.json`](../routes.json) | `spree:route=11` | route card on the start and run screens with the picture; the GPX opens in a navigation app |
| `spree:route_extra_km` | km, dot or comma decimal | `spree:route_extra_km=1.5` | the card adds "+ 1,5 km out and back" (go past the turnaround for half of it and come back) |
| `spree:route_name` | text | `spree:route_name=Treptower Hafen` | renames the description's route link (`🗺️ Route:` line) and the "Strecke:" line of the briefing. Without that description line it has no effect |
| `spree:playlist` | URL (Spotify) | `spree:playlist=https://open.spotify.com/playlist/…` | Spotify button on the start screen |
| `spree:playlist_name` | text | `spree:playlist_name=Intervals 170 BPM` | the button's label |
| `spree:conditions` | `ok`, `watch` or `NO RUN` | `spree:conditions=watch` | `watch`: the briefing says "Achtung, Bedingungen beachten" plus the note; `NO RUN`: "Achtung, laut Plan heute kein Lauf" plus the note. The run is not blocked. `ok`: only an air-quality line of the note (one containing "Luft") is read |
| `spree:conditions_note` | text, parts joined by `; ` (German) | `spree:conditions_note=Glätte möglich; Luft gut` | detail for the warning (up to 240 characters spoken); in English mode only the warning is said |
| `spree:fuel_carry` | `yes` or `no` | `spree:fuel_carry=yes` | fuel cues on or off. `yes` without gel marks: "Zeit für ein Gel" at minute 45 and then every 35 minutes, while at least 15 planned minutes remain |
| `spree:gel_km` | km, comma-separated | `spree:gel_km=8,14` | "Gleich Gel, bei Kilometer 8" 500 m before, "Gel jetzt" at the mark; the briefing names the marks |
| `spree:gel_min` | minutes of elapsed time, comma-separated | `spree:gel_min=40,75` | "Gleich Gel, in 2 Minuten" (marks from minute 3), then "Gel jetzt" |
| `spree:fuel_with` | short text | `spree:fuel_with=150 ml Wasser` | said with each gel cue and in the briefing ("jeweils mit 150 ml Wasser") |
| `spree:fuel` | text | `spree:fuel=Gel bei km 8 und 14 + Elektrolyte` | the plan's fuelling text; read and kept, not spoken or shown today |
| `spree:hr_end` | bpm, 60-220 | `spree:hr_end=135` | every RECOVERY step of the workout ends once HR has been under this value for 5 s (FIT `duration_type` `hr_less_than`) |
| `spree:hr_end_max` | s | `spree:hr_end_max=180` | maximum length of an HR-ended step when the step itself has no duration (the step's own duration wins; default 180 s) |

Notes:

- Gel cues in a hard step wait until the next easy step. Races without gel marks get "Gel jetzt" at minute 30 and then
  every 25 minutes.
- Route ids refer to the routes in the catalogue set in Spree (this repository's `routes.json` is one; the format is in
  [route-catalogue.md](route-catalogue.md)). For other routes leave `spree:route` out.
- The app's deep link, this site's page `run/` with `?date=YYYY-MM-DD&event=<event id>` (`.../spree-routes/run?date=…`), opens Spree with
  that run selected (it never starts the run); a calendar entry may carry it.
