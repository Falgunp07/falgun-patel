# Ridgeline weather checker

Run from the directory where you want the CSV, with Python 3.10+ and the extracted pack folder as the argument.

```powershell
python F:/Assessment/ridgeline/checker.py "C:/path/to/extracted-pack"
```

The checker reads station IDs and logging cadence from the installation sheet. It writes seven columns to `flags.csv`, replacing any previous file of that name in the working directory. Review messages go to standard error. Neither the input files nor their original row order are modified. Times in the CSV are inclusive interval-end labels on the effective UTC timeline. Raw source-line ranges identify the affected occurrences for clock shifts and replays. Exclusions concern only the stated channel or metadata field.

## Detection and assumptions

- **Time and completeness.** A clock correction requires a weather discontinuity and three distinct, ordered, checksum-verified dated GPS fixes on each side, with offsets consistent within five seconds and at most two hours between consecutive fixes. After correcting the timeline in memory, the checker identifies later copies of identical observations, preserves conflicting observations for review and finds internal missing labels. Edge gaps need independent operating dates. Missing rain remains unknown.
- **Temperature and humidity.** Six elapsed hours at a constant temperature triggers comparison with two stations within 50 km. Their aligned observations must cover 75% of the run and show coherent swings of at least 3 °C. For ten-minute data, an isolated excursion must exceed or equal 8 °C relative to each adjacent reading, with its neighbors within 2 °C. Humidity requires six hours near saturation, repeated overshoot and a sustained rain-free period at or above 102%. Ordinary rainy saturation remains usable. A failed sensor during uninterrupted rain may escape detection.
- **Location.** At least 12 distinct valid RMC fixes spanning 24 hours must place the installation coordinates farther than both 1 km and ten times the GPS cluster's 95th-percentile radius. Withhold the disputed coordinates from geographic peer selection pending site verification. This also limits peer-based checks at that station. Consistently wrong receiver positions and installations near the antimeridian need independent review.
- **Pressure.** Subtract the median concurrent change at nearby stations from the candidate's change. A candidate must exceed a 2 hPa floor or ten median absolute deviations of the residual changes, whichever is larger. At least two peers must support the step relative to the preceding three days, both in the next two days and a separate three-day validation window. Use the observed local step when regional movement is within estimated noise, otherwise use the peer-adjusted step. Later daily residuals check persistence. Multiple supported changes go to review. The adjustment restores relative continuity. It cannot establish absolute calibration.
- **Rain.** On a documented gauge-cleaning date, seek two or more consecutive bright, low-humidity bursts exceeding the station's prior wet-interval baseline (five times the 90th percentile, with a 3 mm floor) while at least two reporting peers are dry. Trace backward through observed zeros and require corroborating regional rain on multiple intervals to mark earlier totals unreliable. The first supported wet interval bounds the exclusion. The actual obstruction could have begun earlier, and the released water cannot be allocated to earlier days. The method can miss cleanings at night or in wet weather.
- **Wind.** After a documented anemometer change, compare the station's daily wind total with coincident peer winds, requiring at least 75% daily coverage. Two successive groups of three observed post-service days must show a ratio change exceeding both 45% of the earlier median and 2.5 median absolute deviations. Only supported full days are excluded. The service day goes to review. A factor estimated across different sites would conflate exposure with calibration.
- **Daytime temperature.** After documented paint, shield or relocation work, compare the station's bright and dark temperature residuals against matched peers. Use daily medians with at least four samples per light category and at least six qualifying days on either side. A shift exceeding both 1 °C and twice the pre-service median absolute deviation triggers review. Local exposure, seasonal changes and cloud conditions can also change this contrast.

Regional checks use up to four nearest eligible installations within 100 km. Two reporting peers are a minimum, and simultaneous regional changes may mask a common fault. Rain, wind and daytime-temperature checks use dated English service notes with recognizable keywords. Service dates are treated as calendar-day clues; ambiguous times, unfamiliar wording and local/UTC date boundaries can reduce coverage. Fixed minimum sample sizes and physical cutoffs are conservative design choices. They have not been calibrated on an independent labeled network.

## Original-pack audit

The committed CSV contains 14 rows. The original-pack CLI regression compares all seven fields against that file and checks the investigated stations and periods separately.

| Station | Verified result |
|---|---|
| S01 | No exclusions. The 14 March low pressure and strong wind coincide with regional weather. |
| S02 | Apply −6.5 hPa from 21 March 17:20 UTC. No correction during the regional pressure minimum. |
| S03 | Exclude the 481-reading temperature plateau and the four individual temperature excursions. |
| S04 | Rain is unknown from 29 March 02:50 through 2 April 16:00; exclude the three subsequent release readings through 16:30 (33.4 mm). Later tips are preserved. Review only: the bright-minus-dark temperature residual changed by +2.8 °C after repainting; daytime maxima deserve caution. |
| S05 | Withhold disputed installation coordinates (20.5 km discrepancy) and exclude the high-biased humidity episode. Saturation in the later storm remains usable. |
| S06 | Add six hours on the indicated source lines. All 6,048 observations are recoverable. |
| S07 | Exclude wind speeds from 27 March onward. The 26 March change near 15:40 remains a candidate boundary for manual review. |
| S08 | Exclude 144 appended copies. Mark 214 missing intervals. Preserve the original 5 April records. |

Every previously investigated issue is represented by a CSV flag or a review message. The earlier estimate of roughly +2 °C at S04 used S02 alone. The checker uses a multi-station bright-minus-dark contrast. Both estimates support caution. The other stations' genuine 29–30 March precipitation is retained. There is no independent ground truth from which to estimate a false-positive or missed-event rate.

## Reproduce the tests

From the project directory:

```powershell
$env:RIDGELINE_PACK = "C:/path/to/extracted-pack"
python -m unittest discover -s tests -v
```

Without the environment variable, only original-pack integration tests skip. Synthetic cases cover clock shifts, conflicting and replayed observations, overshoot during rain, regional pressure and wind changes, independent sensor steps, local rain, disputed GPS fixes, and uniform versus sunlight-dependent warming. A four-station synthetic pack runs through the full analysis with different station IDs, dates, cadence and pressure correction.
