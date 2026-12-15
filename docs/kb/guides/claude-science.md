# Using the skills in Claude Science

[Claude Science](https://claude.com/docs/claude-science/overview) is Anthropic's desktop app
for research work (beta, Windows, macOS, Linux). Claude runs Python, R and shell commands
(PowerShell on Windows) on your own computer, inside an operating-system sandbox. The SWAN
skills work there as they do in Claude Code or Antigravity: SWAN, downloads and figures all
run on your machine. This page lists what is different and what to allow.

What the app does is taken from its documentation
([Connectors and skills](https://claude.com/docs/claude-science/connectors-and-skills),
[Core concepts](https://claude.com/docs/claude-science/core-concepts),
[Tools and environments](https://claude.com/docs/claude-science/tools-and-environments)),
read 2026-12-15, and from Claude support's reply of the same day. The app is in beta and changes often: if a step below no longer matches the
app, the app's documentation wins and this page needs a fix.

## 1. Add the skills

Claude Science lists skills under **Settings > Skills > Add skill**. Two ways work:

- **Upload a skill (recommended).** In a clone of this repository run

  ```bash
  python scripts/install_skills.py claude-science
  ```

  It writes one `.zip` per skill to `dist/claude-science/`, each with its knowledge base pages
  bundled in `kb/`, so every skill is self-contained. Upload each zip. Re-run and re-upload
  after you pull changes.
- **Import from GitHub.** Point it at `https://github.com/EinggrauMFW/swan-agent` (or your
  fork). Imported skills do not update on their own: use **Check for updates…** on the
  repository under **Settings > Skills > Imported**. An imported skill is the bare
  `.agents/skills/<name>/` folder, without the bundled `kb/` pages; the skills then read
  `docs/kb/` from your clone, so grant that folder (step 3).

## 2. Give the agent its Python packages

Claude Science runs code in its own conda environments under `~/.claude-science`, not in the
virtual environment you made for this repository. Ask Claude once to create a task
environment for the agent and install the repository into it, for example:

> Create an environment called swan-agent with Python 3.12 and run
> `pip install -e "<repo folder>[plot,spectra,era5,tide,extremes,validate,mesh]"` in it.

A permission card shows the environment and packages before anything is installed. The
environment is shared by every project on the machine. On Linux, a virtual environment
inside a granted folder can be read-only to Claude (see the app's
[Tools and environments](https://claude.com/docs/claude-science/tools-and-environments#environments-in-granted-folders));
the separate task environment avoids that.

## 3. Grant folders

The sandbox reads and writes only the session workspace and the folders you grant
(**Access `<folder>` on your computer?** cards). Grant **Read & write** to:

- your clone of this repository (code, `docs/kb/`, examples, run folders);
- the folder that holds SWAN. `python -m swanagent setup` installs it under
  `$SWANAGENT_HOME` (default `~/.local/share/swanagent`), which is outside your clone. Either
  grant that folder, or set `SWAN_EXE` to a `swan.exe` inside a granted folder, or set
  `SWANAGENT_HOME` to a folder in your clone before setup (`runs/` and `dist/` are
  gitignored; keep SWAN out of git as AGENTS.md says);
- `SWAN_REPO`, if you run the benchmarks against the SWAN test-case tarballs.

### Windows

Claude support (reply to Faris, 2026-12-15) added these points for Windows:

- Code runs in a Windows AppContainer on your own computer (no WSL or Hyper-V).
- Code can read places Windows opens to every sandboxed app, such as `C:\Windows` and
  `C:\Program Files`; every other folder must be granted (**Settings > Permissions**).
  `python -m swanagent setup` runs the SWAN installer per user (`/CURRENTUSER`), which puts
  `swan.exe` under `%LOCALAPPDATA%\Programs\swan`: grant that folder, or set `SWAN_EXE`.
- Python and R cells work by default. Command Prompt scripts and `git` need a one-time,
  optional administrator approval. The agent starts `swan.exe` from Python, so it needs no
  Command Prompt; run `git pull` in your own terminal.
- Whether a local Fortran executable such as `swan.exe` may start inside the AppContainer is
  not documented. Test it once with the checks at the end of this page.

`swan.exe` also needs the MinGW runtime DLLs next to it
(`python -m swanagent doctor --fix-dlls`, see [troubleshooting](troubleshooting.md)). If the
sandbox refuses to start `swan.exe`, run `python -m swanagent setup` once in a normal
terminal outside Claude Science, then retry.

## 4. Allow network hosts

Outbound connections are denied by default; package installs and the app's own science
databases are allowed. The first time a workflow reaches a new host, a **Connect to
`<target>`?** card asks. Allow only the hosts the workflow you asked for needs:

| Workflow step | Host |
|---|---|
| SWAN download (`setup`) | `swanmodel.sourceforge.io`, `downloads.sourceforge.net` |
| Windows runtime DLLs (`doctor --fix-dlls`) | `repo.msys2.org` |
| GMRT bathymetry (`fetch bathy`) | `www.gmrt.org` |
| ERA5 winds and waves from the public ARCO store | `storage.googleapis.com` |
| ERA5 2D spectra and GTSM surge (CDS) | `cds.climate.copernicus.eu` |
| STOFS tide and water level | the `noaa-gestofs-pds` S3 bucket (`*.amazonaws.com`) |
| IMOS altimetry validation | `imos-data.s3-ap-southeast-2.amazonaws.com` |
| Overture coastlines and breakwaters | the `overturemaps-us-west-2` S3 bucket (`*.amazonaws.com`) |
| OSM breakwaters and coast | `api.openstreetmap.org` |
| Reference checks (`refcheck`) | `api.crossref.org` |

The card names the exact host; approve that one. Grants persist until revoked under
**Settings > Permissions**. On a managed (Team or Enterprise) machine an admin may have to add
the hosts.

## 5. CDS key

The ERA5 spectra and surge workflows need a free CDS key. Outside the sandbox it lives in
`~/.cdsapirc`, which Claude Science cannot read unless that folder is granted. Two ways keep
it out of the chat:

- Store it under **Settings > Credentials**, if your version offers a custom credential there
  (the app documents a GitHub token; a **Credentials** card asks before Claude uses one), and
  let Claude pass it as the `CDSAPI_KEY` environment variable. The code reads `CDSAPI_KEY`
  first and the file only when it is unset.
- Or write the key file yourself, in a terminal outside the app, to a granted folder that is
  not in git, and point `CDSAPI_RC` at it.

Never paste the key into the chat; Claude must not print it.

## 6. Long runs

A Python or R kernel stops after about 30 minutes idle and when the session ends. Put long or
multi-case jobs through `python -m swanagent batch runs/requests.txt -o runs/out` (the
`swan-wave-model` skill, section 5): it skips finished requests, so rerunning the same
command resumes, and progress is in `runs/out/batch.log`. Whether a detached process outlives
the Claude Science session is not documented; if a batch stops when the session ends, start
the same command in a normal terminal outside the app and let Claude read the run folder
afterwards.

## 7. Analyse runs in a notebook

Every run folder has one tidy results file (`results.parquet` with pyarrow installed,
otherwise `results.csv`, plus `results_meta.json`): all points, transects and maps of every
grid, one row per location and time. Load a run in one line,
`from swanagent.results import load; df = load("runs/beach")`, instead of parsing SWAN
tables. For runs made before this existed, `python -m swanagent results RUNDIR` builds it.

## Checks

After setup, ask Claude in Claude Science to run `python -m swanagent setup --check` and the
sloping-beach demo (`python -m swanagent request examples/sloping_beach.yaml -o runs/beach`). Both should pass as
they do in a terminal. If one fails only inside Claude Science, the cause is almost always a
folder or host that was not granted: the error names the path or host.
