# Spree FIT files

Spree is an Android run app. It records GPS and chest-strap heart rate, runs the day's intervals.icu workout with
spoken cues, and writes every run as a FIT activity file. The FIT file is the master record of a run: everything Spree
collects goes into it, and everything in Spree that reads run data reads it back from the FIT file. A third-party tool
gets the same data.

This page describes the files Spree writes today (FIT protocol 2.0, Garmin FIT SDK encoder). Standard FIT fields are
used where they exist; everything else is a developer field whose name starts with `spree_`.

Values in the examples are made-up example values, not anyone's data.

## Recognising a Spree file

| Where | Value |
|---|---|
| File name (on the phone) | `spree-<UTC start, yyyy-MM-ddTHH-mm-ss>.fit`, e.g. `spree-2026-12-05T09-03-12.fit` |
| `file_id.type` | `activity` |
| `file_id.manufacturer` | `development` (255) |
| `file_id.product` | `1` |
| `device_info.product_name` | `Spree` |
| `developer_data_id.application_id` | the 16 ASCII bytes of `spree-run-app-01` (`73 70 72 65 65 2d 72 75 6e 2d 61 70 70 2d 30 31`) |
| `developer_data_id.developer_data_index` | `0` (every Spree developer field uses index 0) |
| `developer_data_id.application_version` | `2` |

The application id is fixed, so a reader can tell Spree's developer fields apart from another app's fields with the
same number. There is no `developer_id` and no manufacturer id beyond `development`.

## Message order

1. `file_id`
2. `device_info` (the phone: `product_name` "Spree", `software_version`)
3. `developer_data_id`, then one `field_description` per developer field (all of them, also those a run does not use)
4. `workout` and one `workout_step` per step: the planned workout as Spree ran it (only when the run had a plan)
5. In time order: `record` (1 Hz), `event` (timer start/stop and user markers) and `device_info` (battery readings)
6. `lap`, one per executed step
7. `time_in_zone` for the session
8. `session`
9. `activity`

## Standard messages and fields

### record (1 per second)

| Field | Content |
|---|---|
| `timestamp` | sample time |
| `position_lat`, `position_long` | semicircles; only when the fix is usable (accuracy 25 m or better and less than 2 s old), else absent |
| `enhanced_altitude` | GPS altitude in m (only with a usable fix) |
| `heart_rate` | bpm from the chest strap; absent while the strap sends nothing |
| `cadence` | strides per minute (FIT convention for running: steps per minute / 2), from the phone's step counter |
| `distance` | cumulative distance in m (moving distance from Spree's own GPS filter) |
| `enhanced_speed` | speed in m/s from the distance over ±5 s, so it matches `distance` (the GPS's own Doppler speed is in `spree_gps_speed`) |
| `gps_accuracy` | horizontal accuracy in whole m, clipped to 0..254 (the exact value is in `spree_gps_accuracy`) |

### event

| `event` / `event_type` | When |
|---|---|
| `timer` / `start` | start of the recording, every resume (button or automatic after a stop) |
| `timer` / `stop_all` | every pause (button or automatic stop detection) and the end of the run: the trim point when the end was trimmed (see `trim` below), else the stop button |
| `user_marker` / `marker` | something that happened in the run; the developer fields `spree_marker` and `spree_marker_text` say what (below) |

Automatic stop detection is off in races, so a race has only the start and end timer events plus manual pauses.

Records after the final `timer` stop are outside the run's totals: the trimmed tail (the last seconds of slowing down
before the stop button) and, after the `recovery` marker, the recovery HR (HR-only records, no position, distance
frozen at the run's total) until `recovery_end`. Session and last lap end their timer, distance and averages at the
final stop.

### device_info (battery readings)

Besides the one at the start, Spree writes a `device_info` with `timestamp`, `device_index` 0 and `battery_level` (%)
at every battery level change of the phone, plus `spree_battery_temp` and `spree_battery_current` when the phone gives
them.

### workout and workout_step

Written when the run had a planned workout (steps or an intervals.icu event). Spree flattens repeats: every repetition
is its own `workout_step`, so `lap.wkt_step_index` points straight at the step that was run.

`workout`: `sport` (`running` or `walking`), `wkt_name` (first 100 characters), `num_valid_steps`.

`workout_step`:

| Field | Content |
|---|---|
| `message_index` | step index (0-based, flattened) |
| `wkt_step_name` | step name, first 50 characters (full name in `spree_step_name_full` when longer) |
| `duration_type` | `hr_less_than` for an HR-ended step, else `distance` when the step has a distance, else `time`, else `open` |
| `duration_hr` | HR-ended step: bpm + 100 (FIT's offset for absolute bpm) |
| `duration_distance` | m |
| `duration_time` | s |
| `target_type` | `heart_rate` when HR leads (a hard step with an HR target), else `speed` when the step has a pace band, else `open` |
| `custom_target_heart_rate_low/high` | bpm + 100 |
| `custom_target_speed_low/high` | m/s: the band Spree used (after its own widening of single values) |
| `intensity` | `warmup` (first easy step), `cooldown` (last easy step), `recovery` (a recovery step), else `active` |

### lap (one per executed step)

| Field | Content |
|---|---|
| `message_index`, `timestamp` (end), `start_time` | |
| `event` / `event_type` | `lap` / `stop` |
| `sport` | `running` or `walking` |
| `total_elapsed_time` | s, wall-clock time of the step |
| `total_timer_time` | s, moving time (stops taken out) |
| `total_distance` | m; for short distance steps (under 200 m) the fused distance (GPS Doppler speed + step counter), see `spree_gps_distance` |
| `enhanced_avg_speed` | m/s (distance / moving time) |
| `avg_heart_rate`, `max_heart_rate` | bpm |
| `lap_trigger` | `distance` or `time` (the step ended on its length), `manual` (the athlete pressed Lap to skip), `session_end` |
| `wkt_step_index` | index of the `workout_step` this lap ran; absent for a free run and for the stretch run after the workout ended |
| `intensity` | as for `workout_step` |

A free run (no plan) has one lap for the whole run. After the last step of a workout, recording goes on until the
athlete presses Stop; if that stretch is 100 m or more it becomes one more lap without `wkt_step_index`.

### time_in_zone

One message for the session (`reference_mesg` = session, `reference_index` 0):
`hr_zone_high_boundary[]` (the zone tops the run used, the last one is max HR), `time_in_hr_zone[]` (s per zone, time
above the last boundary counts into the last zone), `hr_calc_type` = `custom`, `max_heart_rate`,
`threshold_heart_rate` (LTHR). These are the zones of the zone model chosen in Spree's settings, see
`spree_zone_model`.

### session

`sport` (`running`/`walking`), `sub_sport` `generic`, `start_time`, `timestamp` (end), `trigger` `activity_end`,
`total_elapsed_time` (s, wall clock), `total_timer_time` (s, moving time), `total_distance` (m),
`enhanced_avg_speed` (m/s), `avg_heart_rate`, `max_heart_rate`, `first_lap_index` 0, `num_laps`.

### activity

`timestamp`, `total_timer_time`, `num_sessions` 1, `type` `manual`, `event` `activity` / `event_type` `stop`,
`local_timestamp` (today computed with the Europe/Berlin offset).

## Developer fields

All developer fields use `developer_data_index` 0. None has a scale or offset: numbers are stored as they are, in the
units given. A field whose value is unknown is left out of that message. Field numbers are fixed, so files stay
readable across Spree versions.

Base types: `string` (7), `uint8` (0x02), `uint16` (0x84), `sint32` (0x85), `uint32` (0x86), `float32` (0x88).

### On `lap` (field numbers 0-10)

| # | Name | Type | Units | Meaning | Written |
|---|---|---|---|---|---|
| 0 | `spree_step_name` | string | | the step's name as planned, e.g. `Zügig`, `Traben` | every lap |
| 1 | `spree_target_speed_low` | float32 | m/s | slow end of the pace band Spree used | steps with a pace target |
| 2 | `spree_target_speed_high` | float32 | m/s | fast end of the pace band | steps with a pace target |
| 3 | `spree_target_hr_low` | uint8 | bpm | low end of the HR band (for a capped easy step: the zone's bottom) | steps with an HR target or cap |
| 4 | `spree_target_hr_high` | uint8 | bpm | high end of the HR band (for a capped step: the cap) | steps with an HR target or cap |
| 5 | `spree_time_in_band` | float32 | s | seconds with HR inside the target band | hard steps where HR leads |
| 6 | `spree_time_above_cap` | float32 | s | seconds with HR above the cap | steps with a cap, when above 0 |
| 7 | `spree_missed_from_below` | uint8 | | 1 = the step's average pace was slower than the band | hard steps |
| 8 | `spree_gps_distance` | float32 | m | plain GPS distance of the step, next to the fused `total_distance` | short distance steps (under 200 m) |
| 9 | `spree_by_time` | uint8 | | 1 = the short step ended on its planned duration because GPS speed was not accurate enough | short steps (under 200 m or 60 s) |
| 10 | `spree_planned_duration` | float32 | s | the step's planned duration (intervals.icu's estimate) | short steps |

### On `record` (20-28, 91-98)

| # | Name | Type | Units | Meaning | Written |
|---|---|---|---|---|---|
| 20 | `spree_baro_alt` | float32 | m | barometric altitude from the phone's pressure sensor | phones with a barometer |
| 21 | `spree_speed_accuracy` | float32 | m/s | the fix's speed accuracy (Android `getSpeedAccuracyMetersPerSecond`) | when the phone gives it |
| 22 | `spree_fix_age` | uint32 | ms | age of the GPS fix at sampling time | samples with a position |
| 23 | `spree_gps_accuracy` | float32 | m | horizontal accuracy, unrounded | samples with an accuracy |
| 24 | `spree_gps_speed` | float32 | m/s | the GPS's own (Doppler) speed of the fix; it can read lower than the distance-based speed | when the phone gives it |
| 25 | `spree_accel_rms` | float32 | m/s^2 | RMS of the phone's linear acceleration (gravity removed) over the second ending at the record | phones with an accelerometer; files from Dec 2026 on |
| 26 | `spree_accel_peak` | float32 | m/s^2 | peak linear acceleration in that second | as above |
| 27 | `spree_gyro_rms` | float32 | rad/s | RMS of the phone's rotation rate in that second | phones with a gyroscope |
| 28 | `spree_steps` | uint8 | steps | steps from the phone's step detector inside that second (not the windowed cadence) | phones with a step detector |
| 91 | `spree_gnss_used` | uint8 | satellites | GNSS satellites used in the fix | with GPS |
| 92 | `spree_gnss_visible` | uint8 | satellites | GNSS satellites visible | with GPS |
| 93 | `spree_gnss_cn0` | float32 | dB-Hz | mean carrier-to-noise density of the satellites used | with GPS |
| 94 | `spree_gnss_cn0_top4` | float32 | dB-Hz | mean C/N0 of the best four used satellites | with GPS |
| 95 | `spree_azimuth` | float32 | deg | the phone's heading from the rotation vector sensor (0 = north), not the running direction | phones with a rotation vector |
| 96 | `spree_gps_bearing` | float32 | deg | the GPS fix's bearing (direction of travel) | fixes with a bearing |
| 97 | `spree_proximity_near` | uint8 | | 1 when the proximity sensor reads near (pocket or covered), 0 when far | phones with a proximity sensor |
| 98 | `spree_lux` | float32 | lux | ambient light | phones with a light sensor |

### On `event` (user markers, 30-31)

| # | Name | Type | Meaning |
|---|---|---|---|
| 30 | `spree_marker` | string | what happened: `pause`, `resume`, `lap` (Lap button), `mute` / `unmute` (guidance muted from the run screen), `hr_lost` / `hr_back` (chest strap disconnected / back), `fuel` (a gel cue was spoken), `trim` (the run's end before the final slowdown), `recovery` (the stop button; recovery HR records follow), `recovery_end` (the recovery HR ended), `ar_still` / `ar_walking` / `ar_running` / `ar_on_foot` (Google Activity Recognition transition) |
| 31 | `spree_marker_text` | string | detail, up to 200 characters: for `lap` the skipped step's name, for `fuel` the log line (German, e.g. `Gel-Hinweis bei km 8`), for `trim` the cut (`Ende gekürzt: 26 s, 14 m`), for `recovery_end` why: `strap` (10 s without HR), `done` (tapped), `cap` (20 min), `restart`; for `ar_*` `enter` or `exit` |

### On `device_info` (battery, 35-36)

| # | Name | Type | Units | Meaning |
|---|---|---|---|---|
| 35 | `spree_battery_temp` | float32 | C | battery temperature |
| 36 | `spree_battery_current` | sint32 | mA | battery current (Android `BATTERY_PROPERTY_CURRENT_NOW`, sign as the phone reports it) |

### On `session` (40-51)

| # | Name | Type | Units | Meaning |
|---|---|---|---|---|
| 40 | `spree_event_id` | string | | the intervals.icu event id of the planned run (absent for free runs) |
| 41 | `spree_activity_name` | string | | the activity name as uploaded (up to 200 characters) |
| 42 | `spree_hr_cap` | uint8 | bpm | the highest HR cap of the plan's easy and recovery steps |
| 43 | `spree_zone_model` | string | | zone model chosen in the settings: `INTERVALS`, `FRIEL`, `KARVONEN`, `HRMAX` or `CUSTOM` |
| 44 | `spree_hard_band` | float32 | % | pace band around a single-value hard target (default 5) |
| 45 | `spree_easy_band` | float32 | % | pace band around a single-value easy or recovery target (default 8) |
| 46 | `spree_hr_band` | uint8 | bpm | band around a single-value HR target (default 3) |
| 47 | `spree_lthr` | uint8 | bpm | LTHR the run used |
| 48 | `spree_max_hr` | uint8 | bpm | max HR the run used |
| 49 | `spree_threshold_speed` | float32 | m/s | threshold pace the run used (from intervals.icu) |
| 50 | `spree_hr_zones` | string | bpm | zone tops, comma-separated, last = max, e.g. `143,152,160,169,174,179,190` (example) |
| 51 | `spree_lthr_estimate` | uint8 | bpm | LTHR test result: mean HR of the last 20 minutes of the test step (only runs with an LTHR test of at least 20 minutes) |

### On `workout` (60-69)

| # | Name | Type | Units | Meaning |
|---|---|---|---|---|
| 60 | `spree_wkt_event_id` | string | | intervals.icu event id |
| 61 | `spree_wkt_category` | string | | `WORKOUT` or `RACE` |
| 62 | `spree_wkt_planned_distance` | float32 | m | planned distance |
| 63 | `spree_wkt_planned_duration` | float32 | s | planned duration |
| 64 | `spree_wkt_race_speed` | float32 | m/s | race goal speed (races with a goal) |
| 65 | `spree_wkt_race_distance` | float32 | m | race distance (races) |
| 66 | `spree_wkt_sport` | string | | `Run` or `Walk` |
| 67 | `spree_wkt_gel_km` | string | km | planned gel marks by distance, comma-separated, e.g. `8,14` |
| 68 | `spree_wkt_gel_min` | string | min | planned gel marks by elapsed time, comma-separated, e.g. `40,75` |
| 69 | `spree_wkt_fuel` | uint8 | | 1 = carry fuel (timed fuel cues on) |

### On `workout_step` (70-90)

| # | Name | Type | Units | Meaning |
|---|---|---|---|---|
| 70 | `spree_step_kind` | string | | how Spree ran the step: `EASY`, `RECOVERY`, `HARD`, `TEST` (LTHR test) or `OPEN` (no target) |
| 71 | `spree_step_speed_low` | float32 | m/s | slow end of the pace band |
| 72 | `spree_step_speed_high` | float32 | m/s | fast end of the pace band |
| 73 | `spree_step_speed_target` | float32 | m/s | the plan's own single value (spoken as the target); absent for ranges |
| 74 | `spree_step_hr_low` | uint8 | bpm | low end of the HR band |
| 75 | `spree_step_hr_high` | uint8 | bpm | high end of the HR band (the cap on easy steps) |
| 76 | `spree_step_hr_is_cap` | uint8 | | 1 = the HR band is a ceiling only (easy and recovery steps) |
| 77 | `spree_step_distance` | float32 | m | the step ends on this distance |
| 78 | `spree_step_duration` | float32 | s | the step ends on this time (steps without a distance) |
| 79 | `spree_step_planned_duration` | float32 | s | intervals.icu's estimated duration (also on distance steps) |
| 80 | `spree_step_rep` | uint16 | | repetition number inside its repeat block, 1-based |
| 81 | `spree_step_reps` | uint16 | | number of repetitions of that block |
| 82 | `spree_step_block` | uint16 | | id of the repeat expansion (a set); steps of the same set share it |
| 83 | `spree_step_hard_no` | uint16 | | number of this hard step among all hard steps |
| 84 | `spree_step_hard_total` | uint16 | | total hard steps in the workout |
| 85 | `spree_step_hr_end_below` | uint8 | bpm | HR-ended step: ends once HR has been under this for 5 s |
| 86 | `spree_step_hr_end_max` | float32 | s | HR-ended step: ends after this time anyway |
| 87 | `spree_step_progression` | uint8 | | 1 = progression: the target moves from the slow to the fast end over the step |
| 88 | `spree_step_trial` | uint8 | | 1 = time trial ("Testlauf" with a target): splits with the gap to the target, no corrections |
| 89 | `spree_step_hr_zone` | uint8 | | the plan's HR zone number (from a `Zn HR` target), resolved against Spree's zones |
| 90 | `spree_step_name_full` | string | | full step name when longer than 50 characters |

In total Spree defines 62 developer fields: 11 on `lap`, 4 on `record`, 2 on `event`, 2 on `device_info`, 12 on
`session`, 10 on `workout` and 21 on `workout_step`.

## Reading the fields

### Python with fitparse

fitparse resolves developer fields by their `field_description`, so they appear under their `spree_…` names.

```python
# uv run --with fitparse python3 read_spree.py spree-2026-12-05T09-03-12.fit
import sys
from fitparse import FitFile

fit = FitFile(sys.argv[1])

session = next(fit.get_messages("session")).get_values()
print("zone model", session.get("spree_zone_model"), "zones", session.get("spree_hr_zones"))

steps = [m.get_values() for m in fit.get_messages("workout_step")]
for lap in fit.get_messages("lap"):
    v = lap.get_values()
    i = v.get("wkt_step_index")
    kind = steps[i].get("spree_step_kind") if i is not None and i < len(steps) else None
    speed = v.get("enhanced_avg_speed")
    pace = f"{int(1000 / speed // 60)}:{int(1000 / speed % 60):02d}" if speed else "-"
    print(v.get("spree_step_name"), kind, round(v.get("total_distance") or 0), "m", pace, "/km",
          "HR", v.get("avg_heart_rate"),
          "band", v.get("spree_target_speed_low"), v.get("spree_target_speed_high"),
          "missed" if v.get("spree_missed_from_below") == 1 else "")

for ev in fit.get_messages("event"):
    v = ev.get_values()
    if v.get("event") == "user_marker":
        print(v.get("timestamp"), v.get("spree_marker"), v.get("spree_marker_text") or "")
```

### Java or Kotlin with the Garmin FIT SDK

The SDK hands developer fields to every message once the `field_description` messages have been read; `getName()`
gives the `spree_…` name.

```kotlin
import com.garmin.fit.*
import java.io.FileInputStream

fun main(args: Array<String>) {
    val decode = Decode()
    val listener = MesgListener { mesg ->
        if (mesg.num == MesgNum.LAP) {
            val lap = LapMesg(mesg)
            val dev = mesg.developerFields.associate { it.name to it.value }
            println("${dev["spree_step_name"]}: ${lap.totalDistance} m, step ${lap.wktStepIndex}, " +
                "band ${dev["spree_target_speed_low"]}..${dev["spree_target_speed_high"]} m/s")
        }
    }
    FileInputStream(args[0]).use { decode.read(it, listener) }
}
```

To check that a field is Spree's and not another app's with the same number, compare the `developer_data_id`
application id with `spree-run-app-01` before trusting the names.

## Notes

- Paces are speeds in m/s throughout. Pace in min/km = 1000 / speed / 60.
- HR bands on easy and recovery steps are caps: the high end is the limit, the low end is the zone's bottom (used for
  the "walk until" cue and zone cues).
- The bands in `workout_step` and on the laps are the bands Spree used during the run, after widening single-value
  targets by the settings in `spree_hard_band`, `spree_easy_band` and `spree_hr_band`.
- The planned workout in the file is self-contained: Spree reads past runs, their plans and their HR settings from the
  file alone.
- intervals.icu receives the original file on upload, so `GET /api/v1/activity/{id}/file` returns it with all
  developer fields.
