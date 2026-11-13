> **macOS installation-only override:** Use `kiss.macos.arm64.yaml` and `docs/install.macos.md`. Adapt the exact Windows manifest source pin, apply the native CLI patch, then build `KISSPATH_BINARIES/TOPMODEL/run_bmi`. Probe `--help` or `--version` in an empty directory; bare execution with case inputs runs a simulation. Do not count crashes or a source checkout as installation.

> **MANDATORY EXECUTION POLICY** — READ BEFORE PROCEEDING
>
> You MUST run the **actual model binary or package** described in this document.
> If the model fails to import, compile, or execute, you MUST:
> 1. Check `diagnostics/triplets.yaml` for a matching error pattern
> 2. Try the fix suggested in the triplet's `remedy` section
> 3. If still failing, report the error to the user with full details
>
> You MUST NOT substitute a simplified Python formula, regression equation,
> or hand-coded approximation in place of the real model.
>
>
> Before starting, run: `python preflight_check.py` (in this KI directory)
> to verify that the model binary/package and required data are available.
>
> **DEBUGGING PROTOCOL** — When something goes wrong, follow this order:
> 1. **Check triplets** — `diagnostics/triplets.yaml` may already cover this error
> 2. **Read official docs** — The model's own documentation for expected formats/units
> 3. **Find working examples** — Check `outputs/` or the model's shipped test data
> 4. **Fix the tool** — With knowledge of what "correct" looks like
>
> Do NOT write custom debug scripts. The answers are in the docs and examples.

<!-- KI-MAP:BEGIN (projected by generate_skill_map.py — edit the KI, not this table) -->
## KI map — what to read, and when

| when you need | read | why |
|---|---|---|
| FIRST, always | `preflight_check.py` | run it (`python preflight_check.py`): proves env/binary/data are usable and emits a machine-readable `PREFLIGHT_REPORT=` line. Do not debug a run that never had a healthy environment. |
| to run the pipeline stages | `tools/` (6 tools) | the executable pipeline. Read each tool's argparse (`--help`) before composing a command; SKILL.md's stage table says which tool serves which stage. |
| before running a stage | `docs/s*_*.md` (7 stage docs) | per-stage procedure, verification and traps — the how-to that SKILL.md's overview compresses. |
| on ANY error, before debugging | `diagnostics/triplets.yaml` (19 entries) | symptom → diagnosis → remedy for this model's known failure modes. Check here FIRST; the answer usually exists. Never renumber or rewrite entries. |
| to know what an output IS | `dag.yaml` | the model's identity: every output's medium, units, `validation_rank` (1 = the headline variable) and observability. Scoring and obs-binding read THIS — when asked 'what does this model predict', the dag is the answer, not a guess. |
| when building inputs / parsing outputs | `docs/format_spec.yaml` | exact I/O shapes + `known_issues`, projected from dag + triplets. Regenerate with `ki_tools_common/generate_format_spec.py` after changing either — never hand-edit. |
| to judge a run's skill | `docs/validation_convention.yaml` | how this model's field judges it validated: per-`dag_variable` metrics, directions and CITED pass-bands. A run is graded against these, not against intuition. |
| for claims and thresholds | `docs/gathered_papers.json` (22 papers) + `docs/papers_index.md` | the literature this KI is judged by; each entry's `text_path` is fetched full text in the central paper cache. `role: benchmark` marks the model's own skill paper. |
| for a machine-readable summary | `knowledge_infrastructure.yaml` | the manifest (package, pipeline, validation tier, counts) — projected by `ki_tools_common/generate_ki_manifest.py`; regenerate after structural changes, never hand-edit. |

*Projected 2026-08-17 from the KI's actual contents — 9 components present. Refresh: `python3 ki_tools_common/generate_skill_map.py --ki_dir <this KI>`.*
<!-- KI-MAP:END -->

<!-- KI-TOOL-INDEX:BEGIN (projected by generate_skill_map.py — the discoverability contract: every public tool, exact path; PURPOSE stays human-authored elsewhere) -->
### Executable tool index (projected — complete by construction)

Every public tool in this KI, by exact path. What each is FOR lives in the
human-written Tool Inventory above; `--help` on any of these prints its arguments.

| tool (exact path) | invocation |
|---|---|
| `tools/calibrate_topmodel.py` | `KISSPATH_PYTHON_ENV/bin/python {KI}/tools/calibrate_topmodel.py --help` |
| `tools/convert_forcing_to_topmodel.py` | `KISSPATH_PYTHON_ENV/bin/python {KI}/tools/convert_forcing_to_topmodel.py --help` |
| `tools/generate_twi_subcat.py` | `KISSPATH_PYTHON_ENV/bin/python {KI}/tools/generate_twi_subcat.py --help` |
| `tools/parse_topmodel_output.py` | `KISSPATH_PYTHON_ENV/bin/python {KI}/tools/parse_topmodel_output.py --help` |
| `tools/prepare_topmodel_build.py` | `KISSPATH_PYTHON_ENV/bin/python {KI}/tools/prepare_topmodel_build.py --help` |
| `tools/run_topmodel.py` | `KISSPATH_PYTHON_ENV/bin/python {KI}/tools/run_topmodel.py --help` |

*6 public tools; `_`-prefixed helpers and packaging files excluded.*
<!-- KI-TOOL-INDEX:END -->

# TOPMODEL BMI (NOAA-OWP) — Knowledge Infrastructure

**Package**: `hydrocraft-topmodel` v1.0.0
**Model**: TOPMODEL BMI (Beven & Kirkby 1979, NOAA-OWP C implementation)
**Created by**: Jianyun Zhang Research Group, Hohai University
**Last updated**: 2026-03-28
**Stats**: current tool, stage-doc and triplet counts: the KI map at the top of this file
**Validation status**: see `knowledge_infrastructure.yaml`

---

## Data Preparation

### Forcing data

**Data Sources**: The repaired forcing CLI reads original subdaily CMFD samples directly and validates every required sample before daily aggregation. Daily-mean-only files and legacy MSWX/NASA POWER adapters are rejected because their returned daily arrays do not establish source extrema/completeness. See [forcing preparation](docs/s1_forcing_preparation.md) for the supported route and units.

**Data sources & I/O (KDT 5.0 — `data_ki/<X>/tools/...` paths are STALE)**:
- **Forcing**: use native subdaily CMFD for the strict converter. Actual within-day samples provide the Hargreaves extrema; daily mean temperature is insufficient. Representative-point extraction is explicitly recorded, not called basin averaging.
- **Soil**: `ki_tools_common.soil_utils` (HWSD lookup, Rosetta van Genuchten).
- **Observed discharge**: read the gauge text file directly
  (`$ROOT/data/obs/<gauge dir>/<gauge file>.txt`). The
  `data_ki/ObservedQ/tools/` reader does NOT exist in KDT 5.0. **Obs trap**: a
  gauge record can use a `-99.9` missing-data sentinel. The converter marks missing days instead of failing: a declared sentinel (`--obs-missing-value`, repeatable, default `-99.9` and `-99`), an empty Q cell (the row still has every field) or a date with no row becomes Qobs `-9999` in `inputs.dat`, and the sidecar lists those rows (`observation_mode: provided_with_gaps`, `obs_missing_rows`). Any other negative, non-numeric or infinite Q, or a row cut short (a date with no Q field), is still refused. True Q=0 is kept. `calibrate_topmodel.py` scores only the observed rows; never score the `-9999` placeholder or an absent-observation placeholder.
  - **Alternate Huai obs source — "China Gauge Flux — 淮河"**
    (`KISSPATH_DATA/china_water_level/淮河txt/`): a TAB-separated multi-gauge set,
    header `stcd  dates  z  Q  name`, `dates` = `%Y-%-m-%-d` (no zero-pad, e.g.
    `1980-6-1`), `Q` = discharge in **m³/s**, missing sentinel is **`-99`** (exclude the sentinel; preserve valid `Q=0`). 8 gauges: `蚌埠`=Bengbu, `王家坝`=Wangjiaba, `息县`=Xixian,
    `淮滨`=Huaibin, `阜阳`=Fuyang, `鲁台子`=Lutaizi, `蒋家集`=Jiangjiaji,
    `周口`=Zhoukou; records span ~1950-2024. `蚌埠.txt` (stcd 50104200) is the
    SAME physical Bengbu station as `BB/51080_bengbu.txt`, so it is a drop-in
    cross-check obs. Q(m³/s) → daily per-step depth
    (m) = `Q * 86400 / area_m2`; equivalently convert sim m/step → m³/s via
    `Q_step * area_m2 / 86400` and score in m³/s (NSE/KGE/r/PBIAS identical either
    way).


## Overview

This knowledge infrastructure enables autonomous simulation of rainfall-runoff
using TOPMODEL on any watershed, without manual data preparation. The tools
replace the standard manual workflow with a Python pipeline that integrates
with HydroCraft's forcing, observation, and soil databases.

**What TOPMODEL does**: A physically-based, semi-distributed watershed model
that predicts:
- Saturation-excess overland flow (variable contributing area)
- Subsurface (baseflow) drainage via exponential transmissivity profile
- Unsaturated zone percolation
- Evapotranspiration from root zone deficit
- Channel routing via time-delay histogram
- Optional infiltration excess (Green-Ampt) overland flow

**Key concept**: Uses the topographic wetness index (TWI = ln(a/tanB)) distribution
to represent spatial variability of soil moisture deficit across the catchment,
without requiring a full 2D grid. A single subcatchment is characterized by
its TWI histogram.

**Model lineage**: Beven & Kirkby (1979) FORTRAN → Keith Beven (1985/1995)
→ Fred Ogden C port (2009) → NOAA-OWP BMI adaptation (2021)
→ GitHub: https://github.com/NOAA-OWP/topmodel

---

## Installation

### Build from source

```bash
cd source/repo/src/
make clean && make
cd ..
# Binary: ./run_bmi
```

### Dependencies

- GCC (tested 8.3.1+)
- GNU Make
- libm (math library, standard)

### Test run (Taegu Pyungkwang River demo)

```bash
cd source/repo/
./run_bmi
# Produces: topmod.out, hyd.out
```

---

## TIMESTEP CONVENTION — daily runs use dt=1.0 (1 step = 1 day)

> **READ THIS before trusting the "m/hr" labels below.** The daily
> pipeline runs DAILY forcing with the `inputs.dat` header
> `dt = 1.0`, so **1 step = 1 day** and the rain/PE/Qobs columns are
> **per-DAY depths in metres**, not literally m/hr. The C binary indexes
> `rain[]`/`pe[]` by integer step and is only safe at `dt = 1.0` (see hazard
> `dt_not_one_index_drift`), so daily data MUST be fed as one-step-per-day with
> the header dt left at 1.0 — do NOT set dt=24. The "m/hr" naming in the model
> and the table below is then a per-step-depth misnomer.
> - **Dimensionless metrics (NSE/KGE/r) are unaffected** by this relabeling.
> - **Only the m³/s conversion cares**: use the TRUE seconds-per-step
>   (86400 for daily). `parse_topmodel_output` reads the step length from the
>   converter's `inputs.dat.provenance.json` (or needs `--dt-hours 24` without it).
>   Using 3600 makes reported m³/s 24× too high.
> - Forcing depths: divide CMFD mm/day by **1000** (mm→m), NOT by 24000, when
>   the step is a day. `convert_forcing_to_topmodel` handles this; verify with
>   the forcing preflight + water-balance closure.

## Critical Units — internal units are METRES and the MODEL STEP (upstream labels say hours; see timestep note above)

| Variable | Internal Unit | CMFD Unit | Conversion |
|----------|--------------|-----------|------------|
| rain | **m/step** | mm/day | ÷ 1000 ÷ steps_per_day (÷24000 only for hourly steps) |
| pe (PET) | **m/step** | computed mm/day | Hargreaves from actual Tmin/Tmax/Tmean and Ra; ÷1000 ÷ steps_per_day |
| Qobs | **m/step** | m³/s | Q × physical_seconds_per_step / basin_area_m² |
| dt (inputs.dat header) | **1.0** | — | Always 1.0 (the converter writes it; the code uses dt as an array index). The physical step is `--dt-hours` (24 on the daily route) |
| szm | **m** | — | Calibration parameter |
| t0 | **m/hr** | — | Ln(T0) often calibrated |
| td | **hr** | — | Time delay parameter |
| chv | **m/hr** | — | Channel velocity |
| rv | **m/hr** | — | Overland flow velocity |
| srmax | **m** | — | Max root zone deficit |
| Q0 | **m/step** | m³/s | Initial subsurface flow, same unit as Q: Q0 = Q_m3s × physical_seconds_per_step / basin_area_m² (m/day on the daily route) |
| sr0 | **m** | — | Initial root zone deficit |
| xk0 | **m/hr** | — | Surface hydraulic cond. |
| hf | **m** | — | Wetting front suction |
| dist_from_outlet | **m** | — | Channel distance |
| Qout | **m/step** | — | Output discharge (m/day on the daily route) |

Rate parameters (t0, td, chv, rv, xk0) are per model step too. On the daily route read "hr" as "day": an hourly literature chv or rv in m/hr needs × 24, td in hours needs ÷ 24, ln(T0) needs + ln 24 (≈ 3.18). `calibrate_topmodel.py` already samples chv and rv in m/day.

### UNIT TRAP TABLE — Common silent errors

| Trap ID | What goes wrong | Symptom | Fix |
|---------|----------------|---------|-----|
| UT-01 | Precip left as mm/day | Discharge ~1,000× too high on the daily route (24,000× at `--dt-hours 1`) | Divide: `mm_day / 1000 / steps_per_day` (÷1,000 on the daily route) |
| UT-02 | Daily depth (m/day) fed to a sub-daily run (`--dt-hours` below 24) | Discharge steps_per_day× too high (24× at `--dt-hours 1`) | Divide by steps_per_day. On the daily route m/day is correct: do not divide |
| UT-03 | Precip in mm per step, not m per step | Discharge 1,000× too high | Divide by 1,000 |
| UT-04 | PE left as mm/day | ET massively too high, no runoff | Divide: `mm_day / 1000 / steps_per_day` (÷1,000 on the daily route) |
| UT-05 | Qobs in m³/s, not per-step depth | NSE meaningless | Q_step = Q_m3s × physical_seconds_per_step / area_m2 (86400 on the daily route) |
| UT-06 | Channel distance in km not m | Routing delay wrong | Multiply by 1,000 |
| UT-07 | inputs.dat header dt set to the step length (24, 3600, 86400) instead of 1.0 | Forcing rows skipped and rates mis-scaled; all fluxes wrong | Keep the header dt = 1.0 always. Set the physical step with `convert_forcing_to_topmodel.py --dt-hours` (24 on the daily route); `parse_topmodel_output.py` reads it from the converter's `inputs.dat.provenance.json` |
| UT-08 | TWI distribution doesn't sum to 1 | Water balance error | Normalize |

## Unit Table — source/model conversions

Exact I/O shapes live in `docs/format_spec.yaml`; this table is the reader-facing
unit table for the model workflow. The timestep convention above remains binding:
upstream docs label fluxes as `m/hr` (they assume 1-hour steps), while the validated daily pipeline uses
`dt = 1.0` as one step per day and converts reported discharge with the true
seconds per step during post-processing.

| Variable | Source unit | Model/storage unit | Conversion / convention | Applies in |
|----------|-------------|--------------------|-------------------------|------------|
| precipitation / `rain` | CMFD/MSWX mm/day | `m/day` (per-step depth; daily route) | `rain_step = mm_day / 1000 / steps_per_day`: ÷1000 on the daily route, ÷24000 only at `--dt-hours 1`; `convert_forcing_to_topmodel` does this | `inputs.dat` |
| potential evapotranspiration / `pe` | computed PE, commonly mm/day | `m/day` (per-step depth; daily route) | Compute PE externally, then `pe_step = mm_day / 1000 / steps_per_day` (÷1000 on the daily route); do not leave PE in mm/day; `convert_forcing_to_topmodel` does this | `inputs.dat` |
| observed discharge / `Qobs` | m^3/s | `m/day` (per-step depth; daily route) | `Q_step = Q_m3s * physical_seconds_per_step / basin_area_m2` (86400 on the daily route; 3600 only at `--dt-hours 1`); `convert_forcing_to_topmodel` does this | `inputs.dat`, scoring |
| `Q (simulated discharge)` | model routed outlet flow | `m/day` (per-step depth; daily route) | This is the dag rank-1 output unit string; `Q_m3s = Q * basin_area_m2 / physical_seconds_per_step`, so post-processing must use the true step (24 h on the daily route); `parse_topmodel_output.py` reads it from the converter's `inputs.dat.provenance.json` | `hyd.out`, parsed outputs |
| `qb (baseflow)` | model state/output | `m/day` (per-step depth) | Baseflow component contributing to routed discharge | `topmod.out` |
| `qof (saturation/Hortonian overland flow)` | model state/output | `m/day` (per-step depth) | Overland-flow component contributing to routed discharge | `topmod.out` |
| `sbar (mean saturation deficit)` | model state/output | m | Mean catchment saturation deficit | `topmod.out` |
| `contrib_area (saturated contributing-area fraction)` | model state/output | fraction | Saturated contributing-area fraction | parsed outputs / dag |
| `ea (actual evapotranspiration)` | model state/output | `m/day` (per-step depth) | Actual evapotranspiration reported by the model | `topmod.out` |
| `bal (water-balance residual)` | model diagnostic | model residual convention | Use for water-balance closure checks, not as the headline score | `topmod.out` |
| DEM channel distance | km or m depending source | m | Multiply km by `1000` before writing `subcat.dat` | `subcat.dat` |
| TWI distribution area | fraction | fraction | Histogram fractions must sum to approximately `1.0` | `subcat.dat` |

---

## Pipeline (7 stages)

| # | Stage | Tool(s) | Description |
|---|-------|---------|-------------|
| 0 | Configuration | (manual) | Select basin, period, forcing source |
| 1 | Forcing prep | `convert_forcing_to_topmodel` | Native subdaily CMFD → inputs.dat (rain, PE in m/step) |
| 2 | TWI generation | `generate_twi_subcat` | DEM + basin → subcat.dat (TWI histogram) |
| 3 | Parameter setup | `generate_params` | Soil/landcover → params.dat |
| 4 | Config assembly | (manual) | Write topmod.run |
| 5 | Execution | `run_topmodel` | Build and run binary |
| 6 | Output analysis | `parse_topmodel_output` | Parse hyd.out → CSV, compute metrics |
| 7 | Calibration (opt) | `calibrate_topmodel` | Seed-anchored bounded search over real run_bmi, cal-only objective, held-out val |

---

## Input Files

### topmod.run (configuration)

```
1                          <- stand_alone flag (1=TRUE)
Catchment Name             <- title string
data/inputs.dat            <- path to forcing file
data/subcat.dat            <- path to subcatchment topo data
data/params.dat            <- path to parameters
topmod.out                 <- output file path
hyd.out                    <- hydrograph output path
```

Line 1 must be `1` for standalone mode, `0` for BMI framework coupling.

### inputs.dat (forcing time series)

```
950  1.0                   <- nstep  dt (always 1.0; see below)
  0.0010000  0.0000619  0.0000328   <- rain  pe  Qobs (m per model step)
  0.0010000  0.0000647  0.0000325
  ...
```

- First line: number of time steps, then the header dt. The converter always writes 1.0, also on the daily route (the code uses dt as an array index); the physical step is `physical_dt_hours` in `inputs.dat.provenance.json`. Do not write 24 here.
- Each subsequent line: rain, PE, Qobs — all in **metres per model step** (m/day on the daily route `--dt-hours 24`, m/hr only for hourly steps; see TIMESTEP CONVENTION)
- Qobs is optional (used only for calibration/comparison in results())

### subcat.dat (topographic index distribution)

```
1  1  0                    <- num_sub_catchments  imap  yes_print_output
Basin Name                 <- subcatchment name
30  1                      <- num_topodex_values  area(fraction, usually 1.0)
0.000001 9.382756          <- dist_area_lnaotb  lnaotb (TWI value)
0.000005 9.076504
...                        <- 30 rows: area fraction and ln(a/tanB)
3                          <- num_channels
0.0  500.  0.5  1000.  1.0  1500.  <- cum_dist_area  dist_from_outlet(m) pairs
$mapfile.dat               <- map file (not used if imap=0)
```

- TWI values ordered from HIGH to LOW
- dist_area_lnaotb[1] should be ~0 (upper limit)
- All dist_area values should sum to ~1.0
- dist_from_outlet in METERS

### params.dat (model parameters)

```
Basin Name
0.032  5.0  50.  3600.0  3600.0  0.05  0.0000328  0.002  0  1.0  0.02  0.1
```

This sample line is the Beven set for 1-hour steps. On the daily route chv = rv = 3600 means 3600 m/day (0.04 m/s, far too slow) and Q0 = 0.0000328 is a depth per day; use the `calibrate_topmodel.py` ranges instead.

Parameters in order:
szm(m), t0(m/hr), td(hr), chv(m/hr), rv(m/hr), srmax(m),
Q0(m/step, same unit as Q), sr0(m), infex(0/1), xk0(m/hr), hf(m), dth(-)

---

## Output Files

### topmod.out

Contains per-timestep: it, p, ep, Q[it], quz, qb, sbar, qof
Plus water balance summary at end.

### hyd.out

Three columns per timestep, `it Qobs Qsim` (`topmodel.c` results(): `"%d %lf %lf\n", it, Qobs[it], Q[it]`), observed BEFORE simulated, both per-step depths (m/step). Missing observed days show Qobs `-9999.000000`. `parse_hyd_out` requires every line to be exactly `int float float` and the file to end with a newline; a 2-field, non-numeric or cut-off line, or steps that are not exactly 1..n, raise an error (CLI exit 2); nothing is skipped or guessed. A well-formed `nan`/`inf` is passed on, and both scorers refuse it: `calibrate_topmodel.py` rejects the trial, and the `parse_topmodel_output.py` CLI exits 2 on any nonfinite Qsim or Qobs, and also when no observed row is left after spin-up.

---

## Output Description

This section restates the dag-facing outputs for agents reading only
`SKILL.md`. If this section and `dag.yaml` ever disagree, `dag.yaml` wins.

**Headline output**: `Q (simulated discharge)` is the dag's
`validation_rank: 1` variable and the model is judged by it.

> `Q (simulated discharge)` — Per-timestep routed discharge at the catchment
> outlet (qb + qof routed through the time-delay histogram).
> Unit: `m/day` (water depth per model step; one step is one day on the daily route).

| Dag output variable | Validation role | Unit / note | Description |
|---------------------|-----------------|-------------|-------------|
| `Q (simulated discharge)` | rank 1 headline output | `m/day` (per-step depth) | Per-timestep routed discharge at the catchment outlet (qb + qof routed through the time-delay histogram). |
| `qb (baseflow)` | other dag output | see `dag.yaml` | Baseflow output named by the dag. |
| `qof (saturation/Hortonian overland flow)` | other dag output | see `dag.yaml` | Saturation/Hortonian overland-flow output named by the dag. |
| `sbar (mean saturation deficit)` | other dag output | see `dag.yaml` | Mean saturation-deficit output named by the dag. |
| `contrib_area (saturated contributing-area fraction)` | other dag output | see `dag.yaml` | Saturated contributing-area fraction output named by the dag. |
| `ea (actual evapotranspiration)` | other dag output | see `dag.yaml` | Actual evapotranspiration output named by the dag. |
| `bal (water-balance residual)` | other dag output | see `dag.yaml` | Water-balance residual output named by the dag. |

---

## Key Equations

### Saturation deficit
```
deficit_local[i] = sbar + szm * (tl - lnaotb[i])
```
Where `tl` = areal integral of ln(a/tanB), `sbar` = mean catchment deficit.

### Baseflow
```
qb = szq * exp(-sbar / szm)
```
Where `szq = exp(t0 + ln(dt) - tl)` (set in init_water_balance, topmodel.c:837-840). t0 is ln(T0), and the header dt is always 1.0, so ln(dt) = 0 and szq = exp(t0 - tl).

### Unsaturated zone drainage
```
uz = stor_unsat_zone[i] / (deficit_local[i] * td * dt)
```

### Evapotranspiration
```
ea = ep * (1 - deficit_root_zone[i] / srmax)
```

### Total discharge
```
Qout = qb + qof    (then routed through time-delay histogram)
```

---

## Tools Reference

| Tool | Stage | Script Path | Purpose |
|------|-------|-------------|---------|
| `convert_forcing_to_topmodel` | s1 | `tools/convert_forcing_to_topmodel.py` | Native subdaily CMFD → inputs.dat |
| `generate_twi_subcat` | s2 | `tools/generate_twi_subcat.py` | DEM + basin shapefile → subcat.dat |
| `run_topmodel` | s5 | `tools/run_topmodel.py` | Build, configure, and execute TOPMODEL |
| `parse_topmodel_output` | s6 | `tools/parse_topmodel_output.py` | Parse hyd.out, compute NSE/KGE/PBIAS |
| `calibrate_topmodel` | s7 | `tools/calibrate_topmodel.py` | Calibrate szm/t0/td/srmax/Q0 etc. via the REAL run_bmi binary; scores cal window only, reports held-out val. `--seed-only` just evaluates the robust incumbent. |

### Calibration — usage and the overfitting trap

```bash
python3 tools/calibrate_topmodel.py --run-dir <run_dir> --basin <NAME> \
    --start 1980-01-01 --cal 1981-01-01:1985-12-31 --val 1986-01-01:1990-12-31 --n 800
# or just reproduce the robust incumbent without searching:
python3 tools/calibrate_topmodel.py --run-dir <run_dir> --seed-only
```

`<run_dir>` must already contain `run_bmi` and `data/{inputs.dat,subcat.dat}`.
Writes `calib_result.json` (best_params + cal/val/full metrics + which rows were scored).

**Which Qobs rows are scored.** Old converters wrote `0` for missing observed
days, so a zero in `inputs.dat` is not trusted by itself. The driver scores rows only when
(a) `data/inputs.dat.provenance.json` from the converter matches the file hash, says
`observation_mode: provided_complete` (every row observed, true zero flow kept) or
`provided_with_gaps` (every row except the listed `obs_missing_rows`), one row per day,
and the same `--start`; or (b) a legacy file with no sidecar plus
`--obs-mask FILE` with one `0/1` per `inputs.dat` row (1 = real observation).
If a sidecar exists it is always checked, even with a mask (hash, one row per
day, steps, `--start`, real Qobs column, listed rows hold exactly the `-9999`
placeholder and every other row a finite Qobs >= 0); a placeholder Qobs column is refused
even with a mask, and with a sidecar the mask may only DROP rows (marking a listed
missing row as observed stops the run). With no sidecar a mask is required and the file is taken as one
row per day (legacy convention; such files carry no timestep metadata).
Otherwise it stops with an error. A trial with any nonfinite simulated flow, a
`hyd.out` the strict parser refuses, or a `hyd.out` that does not hold exactly rows
1..nstep, is rejected (the reason is shown if nothing could be scored), never scored on
the part that is left. Metrics (NSE, KGE-2009, PBIAS, r) are
computed inside the tool; no server-only module is needed.

**DO NOT blindly maximize cal-NSE.** A calibration window can be volume-biased
relative to the validation window; when it is, one parameter set may not satisfy
both. Pushing cal-NSE or selecting on cal-KGE can COLLAPSE held-out val. The shipped
incumbent seed (`INCUMBENT` in `tools/calibrate_topmodel.py`) was calibrated on one
large basin; there it is a ROBUST sweet spot, not the cal-optimum. **On any basin,
if a search does not beat the seed's *validation* metrics on that basin, keep the
seed.** Note also `t0` is
**ln(T0)** and must be ≈8 to match the high TL of a coarse-resampled
large-basin DEM — a low seed t0 (the pre-DEM seed was 4.81) over-buffers baseflow.

---

## Validation Status

Run results (site, period, scores) are not kept here. They live in the run records
(`test_runs` in hydrocraft.db and each run's own result files).

Validated scoring is tied to the dag headline variable, not to a guessed
hydrologic preference. The rank-1 output is `Q (simulated discharge)`, with unit
`m/day` (water depth per model step on the daily route).

### Convention bars from `docs/validation_convention.yaml`

Every stated threshold below carries the citation key supplied by the convention.
When the convention stores a null band, this section writes `no cited threshold`
rather than substituting an uncited value.

| Dag variable | Metric | Direction | Very good | Good | Satisfactory |
|--------------|--------|-----------|-----------|------|--------------|
| `Q (simulated discharge)` | NSE | maximize | `>= 0.75` (`kouchi2017`, `das2020`) | `>= 0.65` (`kouchi2017`, `das2020`) | `>= 0.5` (`kouchi2017`, `das2020`) |
| `Q (simulated discharge)` | PBIAS | zero_centered | `abs(PBIAS) <= 10.0` (`kouchi2017`, `das2020`) | `abs(PBIAS) <= 15.0` (`kouchi2017`, `das2020`) | `abs(PBIAS) <= 25.0` (`kouchi2017`, `das2020`) |
| `Q (simulated discharge)` | CSI | maximize | no cited threshold (`thiemig2015`) | no cited threshold (`thiemig2015`) | `>= 0.5` (`thiemig2015`) |
| `qb (baseflow)` | NSE | maximize | no cited threshold | no cited threshold | no cited threshold |

---

## Calibration Parameters

The following parameters are typically calibrated (in order of sensitivity):

1. **szm** (m): Controls baseflow recession shape. Range: 0.001–0.1
2. **t0** (m/hr): Saturated transmissivity. Range: 0.1–100. Often use ln(t0).
3. **srmax** (m): Root zone capacity. Range: 0.001–0.5
4. **td** (hr): Unsaturated zone delay. Range: 1–100
5. **Q0** (m per model step, m/day on the daily route; same unit as Q): Initial flow. Estimate from observed baseflow: Q0 = Q_m3s × physical_seconds_per_step / basin_area_m² (86400 on the daily route; using 3600 there makes Q0 24× too low).
6. **sr0** (m): Initial root zone deficit. Usually 0–srmax.

### Default parameter set (after Beven; for 1-hour steps)

These values assume 1-hour steps. On the daily route chv = rv = 3600 means 3600 m/day (0.04 m/s), far too slow; use the `calibrate_topmodel.py` ranges instead.

```
szm=0.032, t0=5.0, td=50.0, chv=3600, rv=3600,
srmax=0.05, Q0=0.0000328, sr0=0.002, infex=0
```

---

## Converting model output to m³/s

TOPMODEL writes discharge as a water depth over the catchment per model step
(m per step). On the daily route one step is one day (`m/day`); at
`--dt-hours 1` one step is one hour. To convert to volumetric discharge (m³/s),
use the physical seconds per step (`physical_dt_hours` × 3600, from
`inputs.dat.provenance.json`):

```
Q_m3s = Q_step * basin_area_m2 / physical_seconds_per_step   # 86400 on the daily route
```

`parse_topmodel_output.py --basin-area-km2 <area>` does this, with the step length
from `data/inputs.dat.provenance.json` (`--dt-hours <hours>` only when that file is missing).

---

## Potential Evapotranspiration (PE)

TOPMODEL requires PE as input. Since CMFD does not provide PE directly,
compute using Hargreaves or Penman-Monteith:

### Hargreaves (simplified, for daily PE):
```
PE_mm_day = 0.0023 * (T_mean + 17.8) * (T_max - T_min)^0.5 * Ra
```
Where Ra = extraterrestrial radiation as equivalent evaporation in mm/day (Ra_MJ × 0.408, with Ra_MJ in MJ/m²/day), T in °C. `convert_forcing_to_topmodel.py` does this.

Then convert to metres per model step: `PE_step = PE_mm_day / 1000 / steps_per_day` (÷1000 on the daily route; ÷24000 only at `--dt-hours 1`).

### From CMFD variables available:
- temp (K) → T_celsius = temp - 273.15
- srad (W/m²) → shortwave radiation
- wind (m/s), pres (Pa), shum (kg/kg) → for Penman-Monteith

---

## TWI Computation

The topographic wetness index ln(a/tanB) requires:
1. DEM (filled, pit-removed)
2. Flow direction grid
3. Contributing area (a) per unit contour length
4. Local slope (tanB)

For each cell: TWI = ln(a / tan(slope))

The distribution is then binned into a histogram (typically 10–30 classes)
with the fraction of catchment area in each TWI class.

---

## Limitations

- **Lumped model**: Single subcatchment, no spatial gridding
- **Shallow soils**: Assumes shallow, highly permeable soils
- **Humid climates**: Not suited for long dry periods
- **Moderate topography**: TWI concept breaks down in very flat or steep terrain
- **No snow**: No snowmelt module in standard TOPMODEL
- **PE must be provided**: Model does not compute PET internally
