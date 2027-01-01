# Validate model wave heights against a buoy

This exercise compares a small synthetic buoy CSV with an equally small synthetic
SWAN point table. No station download, credentials, or SWAN executable is needed.
Install the `swanagent` CLI first (see [installation](../../install.md)); use the
`plot` extra if you want the two PNG plots.

## 1. Make the two inputs

Save this as `make-buoy-example.py` and run `python make-buoy-example.py` from a
new working directory:

```python
from pathlib import Path

run = Path("buoy-example-run")
run.mkdir(exist_ok=True)
(run / "example.swn").write_text(
    "PROJECT 'demo' 'A1'\nSET NAUTICAL\n"
    "POINTS 'BUOY' 100. 100.\n"
    "TABLE 'BUOY' NOHEAD 'buoy.tab' TIME XP YP HS OUTPUT 20240308.000000 1. HR\n",
    encoding="utf-8",
)
(run / "buoy.tab").write_text(
    "20240308.000000 100 100 1.1\n20240308.010000 100 100 1.4\n"
    "20240308.020000 100 100 1.6\n20240308.030000 100 100 1.2\n"
    "20240308.040000 100 100 1.5\n20240308.050000 100 100 1.3\n",
    encoding="utf-8",
)
Path("buoy-example.csv").write_text(
    "time,hs\n2024-03-08T00:00,1.0\n2024-03-08T01:10,1.3\n"
    "2024-03-08T02:00,1.5\n2024-03-08T03:00,1.1\n"
    "2024-03-08T04:00,1.4\n2024-03-08T05:00,1.2\n",
    encoding="utf-8",
)
```

The CSV's `time` is in UTC (or carries its offset, as in `2024-03-08T07:00+07:00`) and `hs` is significant wave height in metres.
The 01:10 sample is deliberately 10 minutes away from the nearest model output.
The `.swn` file describes the saved output to the parser; it is not used to run a simulation.

## 2. Match observations to model output

```sh
swanagent validate buoy-example-run --insitu buoy-example.csv --point BUOY --spinup 0 --max-dt-min 15 -o buoy-validation
```

The CLI matches each observation to the nearest model timestamp, dropping pairs
outside the tolerance. `BUOY` names the one-location SWAN output block in this
example. For a run made from a request, give the point's name in the request; it is
required when the run has several points. Optional `tp` and `dir` columns are scored too. The normal 12-hour spin-up exclusion would drop every row of the tiny
fixture, so the command turns it off; choose a suitable spin-up for real runs.
Without plotting dependencies, add `--no-plot` for the same metric calculation.

## 3. Check the result

- `insitu.md` reports six matched pairs, positive bias of about 0.10 m
  (model above the buoy), and RMSE of about 0.10 m.
- `insitu_colocated.csv` lists the paired values and observation timestamps.
  `insitu_stats.json` contains the numeric metrics for later checks.
- In `insitu_timeseries.png` look for the model line consistently above the
  buoy line. In `insitu_qq.png` compare points to the 1:1 line; systematic
  departures indicate differences in the distributions.

Rerun the command with `--max-dt-min 5` and a different output directory: only
five rows match. This demonstrates how time tolerance changes coverage. The
fixture illustrates the workflow, not whether SWAN predicts waves accurately
at any site. See [validation methods](../validation.md) for other formats
(including NDBC), metric definitions and limitations.
