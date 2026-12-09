# Planning intervals.icu workouts for Spree: a brief for a coach agent

You are a coach agent. You plan running workouts in an athlete's intervals.icu calendar, and the athlete runs them with
**Spree**, an Android run app. Spree downloads the day's planned run from intervals.icu, speaks the workout step by step
(German by default, English if the athlete chose it), watches pace and heart rate, records a FIT file and uploads the
run back to intervals.icu, paired with your planned event.

Spree executes **only what the structured workout encodes**. It never reads targets from the description, so a target
that is only in the text does not exist for Spree. This page tells you which workouts Spree supports, how to encode
each one, what the athlete will hear, and what to check before you save.

Reference pages: [intervals-icu-fields.md](intervals-icu-fields.md) (every field and tag Spree reads and writes) and
[fit-fields.md](fit-fields.md) (the FIT file Spree writes).

All numbers below are for an **example athlete**: threshold pace 4:30/km, LTHR 170, max HR 190, intervals.icu HR
zones with tops 143/152/160/169/174/179/190 (so Z2 = 144-152 bpm). They are examples, not anyone's data. Pace targets
are spoken as minutes and seconds per km ("vier zwanzig" = 4:20/km).

## 1. The rules that matter most

1. **Encode every target in the workout steps**, in intervals.icu's workout text, so it lands in `workout_doc`. Use
   `%` of threshold pace for pace (`80-85% Pace`, `106% Pace`) and zones for heart rate (`Z2 HR`, `Z3-Z4 HR`). Do not
   write bpm after a pace on the same step: intervals.icu drops it.
2. **A step is "hard" only if its pace target reaches 90 % of threshold pace** (a range counts by its fast end), or if
   it has no pace and an HR zone of 3 or more (or a non-zone HR target such as %LTHR). Every quality step must meet
   this, or Spree runs it as an easy step with no pace coaching. Every easy step must stay below 90 %.
3. **Give every easy, warm-up, cool-down and recovery step `Z2 HR`** (or the zone you want as its ceiling). On these
   steps the HR target is a cap: Spree tells the athlete to slow down above it and to walk if HR stays above it.
4. **Recoveries are recognised by position:** an easy step right after a hard step, with another pace-hard step
   later. HR-only intervals (no pace) do not count for "later", so add a pace target of 90 % or more to HR-led intervals.
5. **Use the step names Spree keys on** where you want their behaviour: `Einlaufen` (warm-up), `Auslaufen`
   (cool-down), `Traben` (jog), `Zügig`, `Steigerung` (stride), `Antritt` (surge), `Progression`, `Testlauf`,
   `Gehen` / `Gehpause` (walk). Other names are spoken as written.
6. **Add the `spree:` tags** the workout needs (fuel, HR-ended recoveries, route, playlist, conditions).

## 2. intervals.icu workout text, as Spree needs it

```
- Einlaufen 2km 78-84% Pace Z2 HR

6x
- Intervall 1km 104% Pace
- Traben 3m Z2 HR

- Auslaufen 1.5km 78-84% Pace Z2 HR
```

- One step per line: `- <name> <length> <pace target> <HR target>`.
- Length: `2km`, `1.5km`, `400mtr` (metres: `m` means minutes), `90s`, `3m`, `1h`.
- Pace: `106% Pace` (single value) or `80-85% Pace` (range), in % of threshold pace. Absolute paces (`4:20/km Pace`) also
  work, because Spree reads intervals.icu's resolved pace, but % keeps the plan valid when threshold pace changes.
- HR: `Z2 HR`, `Z3-Z4 HR` (zones, preferred), or `80-89% LTHR`.
- Repeats: a line `Nx`, the repeated steps, then a blank line. Repeats inside repeats are supported in `workout_doc`;
  if your tool writes text, unroll the outer repeat into several `Nx` blocks: Spree treats each repeat block as a set
  either way.
- Fetching with `resolve=true` adds `_pace` (m/s) and `_hr` (bpm) to each step; Spree relies on it.

What intervals.icu stores for the steps above (abridged):

```json
{"workout_doc": {"steps": [
  {"text": "Einlaufen", "distance": 2000, "duration": 690,
   "pace": {"units": "%pace", "start": 78, "end": 84}, "hr": {"units": "hr_zone", "value": 2}},
  {"text": "6x", "reps": 6, "steps": [
    {"text": "Intervall", "distance": 1000, "duration": 260, "pace": {"units": "%pace", "value": 104}},
    {"text": "Traben", "duration": 180, "hr": {"units": "hr_zone", "value": 2}}]},
  {"text": "Auslaufen", "distance": 1500, "duration": 520,
   "pace": {"units": "%pace", "start": 78, "end": 84}, "hr": {"units": "hr_zone", "value": 2}}]},
 "tags": ["spree:hr_end=135"]}
```

## 3. Supported workout types and how to encode them

| Type | Encoding | How Spree runs it |
|---|---|---|
| **Easy run with HR cap** | `- Locker 10km 78-84% Pace Z2 HR` | Pace shown, the Z2 top is a ceiling. Zone cues ("Zone 1.", "Zone 2, hier bleiben."), slow-down and walk cues above the cap, one "ease off" if 8 % faster than the band. |
| **Long run** | the same, longer; add fuel tags | Clock time in the 10-minute summaries when planned over 1 hour; gel cues from the tags. |
| **Intervals by time** | `5x` / `- Zügig 2m 106% Pace` / `- Traben 90s 85% Pace Z2 HR` | Intervals counted on moving time. Status at 30 s, halfway (intervals of 2 min or more), encouragement in the last 30 s (intervals of 90 s or more), pace alerts, interval summary. |
| **Intervals by distance** | `6x` / `- Intervall 1km 104% Pace` / `- Traben 3m Z2 HR` | Intervals end on GPS distance. Halfway and last-30-s cues come from intervals.icu's estimated duration; no 30-s status. |
| **Pyramids, ladders** | separate steps with different lengths, e.g. `- Zügig 1m` `- Traben 90s` `- Zügig 2m` … | One set ("Intervall k von n"); the briefing names the lengths ("fünf zügige Intervalle, 1-2-3-2-1 Minuten"). |
| **Nested repeats / sets** | `2x` [`4x` 400 m + jog] + set break, or two `4x` blocks with a break step between | Each repeat block is a set: "Intervall 1 von 4, Serie 1 von 2", "Letztes Intervall der Serie, alles rein, danach Serienpause 3 Minuten". |
| **HR-ended recoveries** | tag `spree:hr_end=135` (example); recovery steps keep a time, e.g. `- Traben 3m Z2 HR` | Every RECOVERY step ends once HR has been under 135 for 5 s, or at its own duration. |
| **Strides, surges** | `4x` / `- Steigerung 100mtr 110-120% Pace` / `- Traben 100mtr Z2 HR`; `Antritt` for surges | Short-step mode (under 200 m or 60 s): "3, 2, 1, Los" and an end beep, no words in between, one summary per set ("4 Steigerungen, schnellste drei achtundvierzig"). |
| **Tempo, threshold, marathon or HM pace** | `- Schwelle 5km 100% Pace`, `- HM-Tempo 4km 97% Pace` | Pace alerts; steps over 2 km get a split each km ("Kilometer 3 von 5 im Schwelle, vier einunddreißig"). |
| **HR-led tempo** | `- Schwelle 20m 95-100% Pace Z4 HR` (pace for the classification, HR leads) | HR alerts after 90 s, pace only shown; interval summary with % time in the zone. |
| **Progression** | `- Progression 4km 88-96% Pace`: name starts with `Progression` and a **range** (slow to fast) | The target moves from the slow to the fast end over the step; alerts only when slower than the moving target. A single value is a plain hard step. |
| **LTHR field test** | `- Testlauf 30m` with **no target**, after a warm-up | No guidance; "Halbzeit", every 5 minutes the time left, then "Test geschafft. Schwellenpuls geschätzt N" (mean HR of the last 20 min). Needs 20 minutes or more of strap HR. The result can be written to intervals.icu (athlete's consent). |
| **Time trial** | `- Testlauf 5km 100% Pace`: name starts with `Testlauf` **and** a hard target | Run like a race: km splits with the gap to the target ("Kilometer 2, vier achtundzwanzig, 4 Sekunden vor Plan"), no corrections, HR ceiling at 97 % of max. |
| **Race / goal pace** | event category `RACE_A`/`RACE_B`/`RACE_C`, usually no steps; goal as `h:mm:ss` in the name (last one wins) or `time_target`; distance from the event's `distance`, else "Half"/"Halb" (21.1 km) or "Marathon" (42.2 km) in the name | Km splits with the gap to the goal, one "ease off" in the first 10 km if over 5 % too fast for 60 s, HR ceiling at 97 %, gels every 25 min from minute 30 unless tags set marks, encouragement from km 35 (marathon) or 18 (half). No stop detection, no 10-minute summary. The athlete can change the goal on the start screen. |
| **Walk breaks (run-walk)** | `8x` / `- Locker 9m 78-84% Pace Z2 HR` / `- Gehen 1m` | The walk ends with "Puls 138, weitertraben." Keep walk steps at 60 s or more (shorter steps lose their spoken start). |
| **Walk** | event type `Walk` | Recorded as a walk, no km splits. |
| **Free run** | an event without steps, or no event | "Freier Lauf": km splits, 10-minute summaries, fuel cues if tagged. |
| **Open step** | a step with neither duration nor distance | Lasts until the athlete presses Lap. |

Not supported: power targets, cadence targets, intervals.icu ramp steps as ramps (a ramp is read as a plain range;
use a `Progression` step), pace-first steps with an HR target on a hard step (HR always leads there).

## 4. What the athlete hears

The examples are German, the default language; the English mode says the same in English ("Go.", "Interval 1 of 5",
"10 seconds left"). Known German step names are translated in English mode (Einlaufen → Warm-up, Traben → Jog,
Zügig → Fast, Steigerung → Stride, Gehen → Walk, Testlauf → Test run).

**Start.** "Los." at the start; after 30 seconds the briefing and the current step:
"Heute: <title>, <planned distance>, etwa <planned time>. <one phrase per step or block>. Puls-Obergrenze in den ruhigen
Teilen: Zone 2 bis 152. <fuel>. <conditions>. Strecke: <route>. Jetzt: Einlaufen, 2 Kilometer, Zone 2 bis 152."
The title is the event name without a leading emoji and without a trailing " - 10 km".

**Step starts.**
- Hard: "Zügig, 2 Minuten, Ziel vier fünfzehn. Intervall 1 von 5." Last one: "Letztes Intervall."
- HR-led hard: "Schwelle, 20 Minuten, Zone 4, Puls 161 bis 169."
- Recovery: "Traben, 90 Sekunden. Danach zügig 2 Minuten."
- Easy with cap: "Locker, 8 Kilometer, Zone 2 bis 152." Without HR: "Locker, 8 Kilometer, um fünf dreiunddreißig."
- Short steps: no words, only the countdown and "Los".

**Step ends.** Steps of 30 s or more by time: "Noch 10 Sekunden." ("Noch 10 Sekunden, dann zügig 2 Minuten." before a
hard step), "Noch 5 Sekunden.", then every step "3." "2." "1." and an end word: "Los." / "Pause vorbei, los." (into a
hard step; "Trabpause vorbei, los." after an unnamed recovery), "Intervall vorbei, erholen.", "Vorbei, auslaufen." (into the last easy step), "Weiter.", "Puls N,
weitertraben." (after a walk), "Vorbei." (last step). After a hard step: "Intervall 1: vier vierzehn im Schnitt, Puls
167." Near the end of the warm-up, before the first hard step: "Noch 500 Meter einlaufen, dann 5 Intervalle." (1 minute
for a timed warm-up).

**During hard steps.** At 30 s (timed intervals of 1 minute or more): "Pace vier zwölf, Ziel vier fünfzehn, Puls 160."
Halfway (2 minutes or more): "Halbzeit." Last 30 s (90 s or more): "Stark, noch 30 Sekunden." or, on the last interval, "Letztes Intervall,
alles rein." Pace alerts, judged on the step's average after 30 s moving, 20 s (too slow) or 30 s (too fast) outside
the band: "Etwas schneller. Pace vier dreißig, Ziel vier fünfzehn." / "Etwas ruhiger. Pace vier null fünf, Ziel vier
fünfzehn, Puls 172." A second one after 60 s if nothing improved, then "Okay, halte dieses Tempo." and silence for that
interval. HR ceiling: "Tempo runter, Puls 182, Pace …" above 95 % of max HR for 20 s.

**During easy and recovery steps with a cap.** "Tempo runter, Puls 155, Ziel Zone 2 bis 152, Pace fünf vierzig." (HR
2 above the cap for 30 s; at most every 2 minutes), then "Puls sinkt, passt." or "Noch etwas langsamer. Puls 155, Ziel
unter 152." If HR was above the cap for more than 3 of the last 5 minutes: "Kurz gehen, bis Puls 144." (the zone's
bottom), then "Puls 143, weitertraben." Slow-down cues are held back on climbs.

**Periodic.** Every km: "Kilometer 3, Pace fünf fünfzig, Puls 138, gerade fünf achtundvierzig." (the current pace
is added on capped steps; no km splits inside hard steps). Every 10 minutes:
"20 Minuten, 3,5 Kilometer, Schnitt fünf vierundfünfzig, letzter Kilometer fünf fünfzig, Puls 142, gerade fünf
zweiundfünfzig, Kadenz 164." (plus the clock time on runs planned over an hour). The athlete can change these items.

**End.** "Training geschafft. 8,8 Kilometer in 49 Minuten, Schnitt fünf vierzig. Aufzeichnung läuft weiter, beenden mit
Stopp."

Alert budget: pace corrections share a budget of 4 per 10 minutes, the same alert is never said twice within 60 s, and the athlete can
mute guidance on the run screen. Structural cues (countdowns, step starts) are always spoken.

## 5. Limits and pitfalls

- **The 90 % line.** A marathon-pace step at 88 % of threshold is an easy step for Spree: no pace alerts, no interval
  summary. Make the fast end of every quality step 90 % or more; keep easy steps below.
- **HR-only intervals.** Intervals with only an HR zone are hard, but the jogs between them are then easy steps, not recoveries:
  no "Intervall k von n", no HR-ended recoveries. Add a pace target of 90 % or more to each interval; HR still leads.
- **The last jog of a repeat** before the cool-down is an easy step (no hard step follows), so `spree:hr_end` does not
  apply to it and it runs its full length.
- **`spree:hr_end` applies to every recovery** of the workout. The recovery's own duration is the maximum; give it
  one (`- Traben 3m Z2 HR`). `spree:hr_end_max` only matters for recoveries without a duration.
- **Short steps** (under 60 s by time, under 200 m by distance) get no spoken start, no alerts, no per-interval summary.
  Timed intervals of 60-89 s get a status at 30 s but no halfway and no encouragement. Pace alerts need 30 s of running and
  stop 15 s before the end, so intervals under about 90 s are effectively self-paced.
- **Distance steps use GPS.** They end about 1 s early to make up for GPS lag. Under bridges, in tunnels or between tall
  buildings GPS distance drifts: plan intervals there by time. A short distance step whose GPS speed is poor ends on its
  planned duration ("Steigerung 3 nach Zeit").
- **Stops.** Hard and test steps count moving time (a red light pauses the interval); easy, recovery and walk steps count
  elapsed time (they run out while standing). Races do not detect stops.
- **Terrain.** Spree does not know the route surface. If a stretch is unsafe for fast running (unpaved, a busy
  crossing), size the warm-up so the first hard step starts after it, and keep the steps in that order.
- **Names change behaviour:** `Testlauf` (test or trial), `Progression` (moving target, needs a range), `Gehen` /
  `Gehpause` (walk end cue), `Steigerung` / `Antritt` (set summary wording), `Einlaufen` (warm-up wording). A name like
  "Progressiver Dauerlauf" does not start with `Progression` and is a plain step.
- **Progression with a single value** is not a progression.
- **Strides followed by a tempo block** with only jogs in between are briefed as one block with mixed lengths, which
  reads awkwardly (any easy step between two hard steps is a recovery, so it cannot split them). Strides fit best at the
  end of an easy run.
- **Races:** Spree reads the race distance from the event's `distance` or from "Half"/"Halb"/"Marathon" in the name,
  not from `distance_target`. A 10K or other distance without `distance` has no goal pace. A race briefing names only
  the goal pace, not the gel marks.
- **Conditions do not block the run.** `spree:conditions=NO RUN` only makes the briefing warn; move or drop the
  workout yourself.
- **Not read:** targets in the description, `ramp`, cadence and power targets, `distance_target`, event colour,
  `spree:fuel` (kept but not spoken).
- **Each workout is one event.** Spree lists the runs of today and the next days (categories `WORKOUT`, `RACE_A/B/C`,
  types `Run`, `VirtualRun`, `Walk`).

## 6. Tags to add

| Tag | When |
|---|---|
| `spree:fuel_carry=yes` | the athlete should carry fuel (gel cues on); `no` turns them off explicitly |
| `spree:gel_km=8,14` | gels at these km (comma-separated) |
| `spree:gel_min=40,75` | gels at these elapsed minutes, if you plan fuel by time |
| `spree:fuel_with=150 ml Wasser` | what to take with each gel (spoken) |
| `spree:hr_end=135` | recoveries end on HR (bpm, example) |
| `spree:route=11`, `spree:route_extra_km=1.5`, `spree:route_name=…` | a route from this repository's `routes.json` (only ids that exist there) |
| `spree:playlist=https://open.spotify.com/playlist/…`, `spree:playlist_name=…` | a music button on the start screen |
| `spree:conditions=ok\|watch\|NO RUN`, `spree:conditions_note=…` | weather or air warnings for the briefing (note in German, parts joined by "; ") |

Formats and effects: [intervals-icu-fields.md](intervals-icu-fields.md#spree-event-tags).

## 7. Worked examples

### A. Easy run with strides

Event: category `WORKOUT`, type `Run`, name `Lockerer Lauf mit Steigerungen - 9 km`.

```
- Locker 8km 78-84% Pace Z2 HR

4x
- Steigerung 100mtr 110-120% Pace
- Traben 100mtr Z2 HR
```

Tags: `spree:playlist=https://open.spotify.com/playlist/<id>`, `spree:playlist_name=Easy 170 BPM`.

Cues:
- 0:00 "Los."
- 0:30 "Heute: Lockerer Lauf mit Steigerungen, 8,8 Kilometer, etwa 48 Minuten. 8 Kilometer locker, dann 4 mal 100
  Meter Steigerung auf drei fünfundfünfzig, dazwischen 100 Meter traben, dann 100 Meter traben. Puls-Obergrenze in den
  ruhigen Teilen: Zone 2 bis 152. Verpflegung: keine nötig. Jetzt: Locker, 8 Kilometer, Zone 2 bis 152."
- Early on: "Zone 1." then "Zone 2, hier bleiben."
- Every km: "Kilometer 1, Pace fünf fünfundvierzig, Puls 139, gerade fünf vierzig."; every 10 minutes the summary.
- Above the cap: "Tempo runter, Puls 155, Ziel Zone 2 bis 152, Pace fünf dreißig."
- km 7.5: "Noch 500 Meter locker, dann 4 Steigerungen."
- "3." "2." "1." "Los." … end beep, "Intervall vorbei, erholen." … "3." "2." "1." "Pause vorbei, los." (the jogs after
  strides 1-3); after the fourth stride "Vorbei, auslaufen."
- After the last jog: "Vorbei. 4 Steigerungen, schnellste drei achtundvierzig. Training geschafft. 8,8 Kilometer in 49
  Minuten, Schnitt fünf vierzig. Aufzeichnung läuft weiter, beenden mit Stopp."

### B. 1 km intervals with HR-ended recoveries

Event: `WORKOUT`, `Run`, name `1000er mit Puls-Pausen - 10 km`. Steps as in section 2:

```
- Einlaufen 2km 78-84% Pace Z2 HR

6x
- Intervall 1km 104% Pace
- Traben 3m Z2 HR

- Auslaufen 1.5km 78-84% Pace Z2 HR
```

Tags: `spree:hr_end=135` (example value).

Cues:
- 0:30 "Heute: 1000er mit Puls-Pausen, 9,5 Kilometer, etwa 50 Minuten. 2 Kilometer einlaufen, dann 6 mal 1 Kilometer
  Intervall auf vier zwanzig, dazwischen bis Puls unter 135 traben, dann 3 Minuten traben, dann 1,5 Kilometer
  auslaufen. Puls-Obergrenze in den ruhigen Teilen: Zone 2 bis 152. Verpflegung: keine nötig. Jetzt: Einlaufen, 2
  Kilometer, Zone 2 bis 152."
- km 1.5: "Noch 500 Meter einlaufen, dann 6 Intervalle."
- "Noch 10 Sekunden, dann Intervall 1 Kilometer." "3." "2." "1." "Los. Intervall, 1 Kilometer, Ziel vier zwanzig.
  Intervall 1 von 6."
- In the interval: "Halbzeit." / "Etwas schneller. Pace vier einunddreißig, Ziel vier zwanzig." / "Stark, noch 30
  Sekunden."
- End: "3." "2." "1." "Intervall vorbei, erholen. Intervall 1: vier achtzehn im Schnitt, Puls 168. Traben, bis Puls
  unter 135. Danach Intervall 1 Kilometer."
- HR under 135 for 5 s (or 3 minutes up): "Pause vorbei, los. Puls unter 135. Intervall, 1 Kilometer, Ziel vier
  zwanzig. Intervall 2 von 6."
- Interval 6: "… Letztes Intervall." and "Letztes Intervall, alles rein." in its last 30 s; after it "Intervall vorbei." and the jog
  runs its full 3 minutes, then the cool-down.

### C. Long run with a progression finish and gels

Event: `WORKOUT`, `Run`, name `Langer Lauf mit Progression - 19 km`.

```
- Locker 14km 78-84% Pace Z2 HR
- Progression 4km 88-96% Pace
- Auslaufen 1km 78-84% Pace Z2 HR
```

Tags: `spree:fuel_carry=yes`, `spree:gel_km=7,13`, `spree:fuel_with=150 ml Wasser`,
`spree:fuel=Gel bei km 7 und 13 mit 150 ml Wasser`.

Cues:
- 0:30 "Heute: Langer Lauf mit Progression, 19 Kilometer, etwa 1 Stunde 47 Minuten. 14 Kilometer locker, dann 4
  Kilometer Progression auf vier dreiundfünfzig, dann 1 Kilometer auslaufen. Puls-Obergrenze in den ruhigen Teilen: Zone
  2 bis 152. Verpflegung mitnehmen, Gel bei Kilometer 7, 13, jeweils mit 150 ml Wasser. Jetzt: Locker, 14
  Kilometer, Zone 2 bis 152."
- km 6.5: "Gleich Gel, bei Kilometer 7."; km 7: "Gel jetzt, mit 150 ml Wasser." (same at 12.5 and 13)
- Summaries carry the clock: "…, es ist 10 Uhr 42."
- km 13.5: "Noch 500 Meter locker, dann 1 Intervall."
- "3." "2." "1." "Los. Progression, 4 Kilometer, von fünf null sieben auf vier einundvierzig."
- Inside: "Kilometer 1 von 4 im Progression, fünf null zwei." Alerts only if slower than the moving target.
- End: "Vorbei, auslaufen. Progression: vier vierundfünfzig im Schnitt, Puls 163. Auslaufen, 1 Kilometer, Zone 2 bis
  152."

### D. Half marathon race with a goal time

Event: category `RACE_B`, type `Run`, no steps, name `City Half Marathon 1:52:30` (or `time_target` 6750 s).

Tags: `spree:gel_km=7,14`, `spree:fuel_with=Wasser`.

Cues:
- 0:30 "Heute: City Half Marathon 1:52:30. Ziel fünf zwanzig." (plus distance and time when the event carries them)
- Every km: "Kilometer 5, fünf achtzehn, 10 Sekunden vor Plan." ("genau im Plan" within 5 s)
- First 10 km, more than 5 % too fast over the last km for 60 s: "Etwas ruhiger, Ziel fünf zwanzig." (at most every
  5 km)
- km 6.5 "Gleich Gel, bei Kilometer 7."; km 7 "Gel jetzt, mit Wasser."
- From km 18: "Kilometer 18, fünf einundzwanzig, genau im Plan. Stark."
- HR over 97 % of max for 20 s: "Tempo runter, Puls 185, Pace fünf null fünf."
- No 10-minute summaries; stops are not taken out.

### E (short). LTHR field test

```
- Einlaufen 3km 78-84% Pace Z2 HR
- Testlauf 30m
- Auslaufen 1km 78-84% Pace Z2 HR
```

"Los. Testlauf, 30 Minuten. Gleichmäßig so schnell, wie du es durchhältst. Los." … "Noch 25 Minuten." "Noch 20
Minuten." "Halbzeit." "Noch 10 Minuten." "Noch 5 Minuten." … "3." "2." "1." "Vorbei, auslaufen. Test geschafft.
Schwellenpuls geschätzt 171. Auslaufen, 1 Kilometer, Zone 2 bis 152." The athlete decides whether that value goes to
intervals.icu.

## 8. Checklist before saving a workout

- [ ] Event type is `Run` (or `Walk`), category `WORKOUT` or `RACE_A/B/C`.
- [ ] Every target is in the steps; nothing Spree must act on is only in the description.
- [ ] Pace targets in `% Pace`; HR targets as zones (`Zn HR`); no bpm after a pace.
- [ ] Every quality step's pace (fast end) is 90 % of threshold or more; every easy step is below 90 %.
- [ ] Every easy, warm-up, cool-down and recovery step has `Z2 HR` (or the cap you want).
- [ ] HR-led intervals also carry a pace of 90 % or more.
- [ ] Progressions are named `Progression…` and have a slow-to-fast range; LTHR tests are `Testlauf` with no target
      and at least 20 minutes; time trials are `Testlauf` with a hard target.
- [ ] Intervals that need spoken coaching are 90 s / 400 m or longer; strides and surges are under 60 s / 200 m.
- [ ] Recoveries meant to end on HR: `spree:hr_end` set and each recovery has a duration as its maximum.
- [ ] Walk steps are named `Gehen` or `Gehpause` and last 60 s or more.
- [ ] Distance intervals are not planned where GPS is poor; otherwise use time.
- [ ] Unsafe stretches for fast running are covered by the warm-up.
- [ ] Fuel tags set for long runs and races (`spree:fuel_carry`, `spree:gel_km` or `spree:gel_min`,
      `spree:fuel_with`).
- [ ] Races: goal `h:mm:ss` in the name or `time_target`; distance in `distance` or "Half"/"Marathon" in the name.
- [ ] Optional tags (route, playlist, conditions) use valid values: route ids from `routes.json`, Spotify URLs.
- [ ] Re-read the event with `resolve=true` and check that every step has the `pace`/`hr` you meant and `_pace`/`_hr`
      resolved.
