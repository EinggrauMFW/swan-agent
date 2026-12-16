# Optional: long site runs on GitHub Actions

Runs normally happen on your own machine: `swanagent batch runs/requests.txt -o runs/out`
runs a list of requests in the background and resumes after a stop ([usage](usage.md#long-and-many-runs)). This workflow is an alternative for when your machine cannot stay on:
`.github/workflows/site-run.yml` runs the same `runs/` folder on GitHub's runners.

## How to start one

1. Make a branch named `run/<anything>` from the commit you want to run.
2. Add a `runs/` folder (it is in `.gitignore`, so `git add -f runs`):

   | file | what it does |
   |---|---|
   | `requests.txt` | one request YAML per line (paths from the repository root); each becomes its own parallel job |
   | `*.yaml` | the requests; relative data paths are read from their folder (`../data/...` = `data/` at the root) |
   | `fetch.sh` | optional: download data into `data/`, e.g. `python -m swanagent.fetch era5 ...` |
   | `report.sh` | optional: runs after all jobs, with every run in `runs/out/<request stem>/`; write figures and tables to `runs/results/` |

3. Push the branch. The workflow builds SWAN 41.51 with OpenMP from the official tarball
   (cached after the first build), fetches the data, runs the requests with all the
   runner's cores, then commits `runs/results/` and the light run files (reports, tables
   under 20 MB, command files) back to the same branch. Full run folders stay downloadable
   as workflow artifacts for 7 days.

Run branches are for results, not for merging.

## Example: tide vs no tide at Pelabuhan Ratu

```
runs/requests.txt   runs/pratu_notide.yaml, runs/pratu_tide.yaml
runs/fetch.sh       GMRT bathymetry, ERA5 wind and waves, STOFS tide
runs/report.sh      scripts/compare_tide.py on the harbour and the bay grid
```

`runs/pratu_tide.yaml` is `examples/pelabuhanratu_tide.yaml`; the no-tide request is the
same without `water_level`.

## Limits

A job may run 6 hours (the workflow stops a run after about 5.5). Public repositories get
free minutes on standard runners (4 cores, 16 GB); private ones use the account's quota.

## ERA5 2D spectra (needs a CDS key)

`python -m swanagent.fetch era5-spectra` downloads ERA5 2D wave spectra from the
Copernicus Climate Data Store, which needs a free CDS account. To use it in this workflow,
add the key once as a repository secret: Settings > Secrets and variables > Actions > New
repository secret, name `CDSAPI_KEY`, value = the key from your `~/.cdsapirc` (the part
after `key:`). The workflow passes it to `runs/fetch.sh` as an environment variable; it is
never written to the repository or the logs.

Spectra come from tape, so each request can wait hours in the CDS queue. The fetch splits
the period into requests of at most one day of hourly spectra (17,280 fields; larger ones
fail with "cost limits exceeded", so 3-hourly spectra need fewer requests) and keeps at
most two waiting at a time, because the CDS rejects more. A GitHub job may run only 6
hours, so the fetch is resumable: it gives up after `--max-wait` minutes (default 320) and
leaves its requests queued at the CDS. Rerun the failed jobs later and it attaches to those
same requests (it lists your CDS jobs and matches the request) instead of queueing new
ones. Your queue is at https://cds.climate.copernicus.eu/requests.

Example, parametric vs spectral boundary at Pelabuhan Ratu:

```
runs/requests.txt   runs/pratu_param.yaml, runs/pratu_spec.yaml
runs/fetch.sh       GMRT, ERA5 parameters (ARCO), ERA5 2D spectra (CDS)
runs/report.sh      scripts/compare_spectra.py: boundary input check + points on both grids
```
