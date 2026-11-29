Falgun Patel  
Email: falgunpatel071@gmail.com
Video: https://drive.google.com/file/d/1y9kauTdoWTfWy7bZs61llUwbsDj5QGzp/view?usp=drive_link
Run: `python checker.py "C:/path/to/extracted-pack"`

# Ridgeline weather checker

## Setup and output

1. Install Python 3.10 or newer. The checker uses only the standard library.
2. Download or clone this repository. Extract the supplied data ZIP separately and keep it out of Git.
3. Open a terminal in the repository root. Run the command above, replacing the example path with the folder containing `stations.csv`.

The checker writes `flags.csv` to the current directory, replacing any existing copy. Each row identifies the station, channel, inclusive UTC interval, issue, action and supporting evidence. Source-line references distinguish repeated clock labels from duplicate observations. Cases needing judgment are printed to standard error. Open [the network health report](report.html) for the coordinator’s decisions.

## Checks and thresholds

| Check | Decision rule |
|---|---|
| Clock, duplicates and gaps | Correct a clock jump only when three valid, checksum-verified GPS fixes on each side support it within 5 seconds, with no more than 2 hours between fixes. On the corrected timeline, exclude later exact copies, retain conflicting records for review and identify missing internal intervals using the station’s logging cadence. |
| Frozen temperature | Review a constant run lasting ≥6 hours. Exclude it when two stations within 50 km have ≥75% matched coverage and both vary by ≥3 °C across the same cool and warm periods. |
| Temperature spike | For ten-minute data, exclude the middle of three consecutive readings when it lies ≥8 °C above both neighbors or below both, and the neighbors differ by ≤2 °C. |
| Humidity | Require ≥6 hours at ≥99% RH, with at least half the readings above 100%, plus ≥1 hour at ≥102% with zero recorded rain. Saturation during rain alone remains usable. |
| Site coordinates | Compare the installation sheet with ≥12 valid GPS fixes spanning ≥24 hours. Withhold the listed position when the discrepancy exceeds both 1 km and ten times the GPS cluster’s 95th-percentile radius. |
| Pressure | Compare a sudden step with concurrent peer changes. The threshold is the larger of 2 hPa and ten median absolute deviations (MADs) of the peer-adjusted changes. Require two peers to confirm persistence in separate two- and three-day windows before estimating a relative correction. |
| Rain | On a documented cleaning day, look for consecutive bursts above the larger of 3 mm and five times the station’s historical 90th-percentile wet reading, with bright light, low humidity and dry peers. Earlier zeros become suspect only where peers corroborate rain. |
| Wind speed | After an anemometer change, compare station-to-peer wind ratios on days with ≥75% coverage. Two groups of three days must shift by more than both 45% of the earlier median and 2.5 MADs. Hold affected speeds for calibration. |
| Daytime heating | After documented site work, compare daytime and nighttime temperature differences against peers. A shift of ≥1 °C and ≥2 pre-service MADs, with ≥6 qualifying days on each side, triggers review. |

## Validation

The last full run passed **27 tests** using the original pack and synthetic records with different station IDs, dates, logging intervals and fault sizes. The original pack produced **14 flags: 2 corrections and 12 exclusions**. The tests also cover genuine regional weather, rainy saturation and unsupported clock jumps. To reproduce the full suite from the repository root in PowerShell:

```powershell
$env:RIDGELINE_PACK = "C:/path/to/extracted-pack"
python -m unittest discover -s tests -v
```

## Assumptions and limits

Regional comparisons use up to four eligible stations within 100 km. Sparse coverage and faults shared by several stations can hide problems. Service-related checks depend on recognizable English maintenance notes; uncertain service times require review. Operating dates are needed to identify gaps at the edges of the pack. The checker leaves missing rain unknown and applies no absolute pressure calibration, wind-speed rescaling or daylight-temperature correction. Independent labeled data would be needed to estimate a general false-positive rate.
