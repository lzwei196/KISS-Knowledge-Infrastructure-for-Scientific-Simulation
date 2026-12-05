# CLASSIC - reference case "fi_hyy_2005_2006"

A two-year CLASSIC v1.0 site run at the FLUXNET tower **FI-Hyy (Hyytiala, Finland)**, a boreal
Scots pine forest, driven by CLASSIC's own site-level benchmarking inputs. It replaces the
server mini-case asked for in docs/SERVER-MINI-CASES-REQUEST-2026-12-03.md: the inputs are public.

| | |
|---|---|
| Engine | CLASSIC v1.0 (gitlab cccma/classic, tag CLASSICv1.0, commit c98fca77), `CLASSIC_serial` |
| Inputs | Zenodo record 10.5281/zenodo.3525336, "Benchmarking data and outputs for CLASSIC v. 1.0" (Meyer, Melton et al.), file `FLUXNET.tar.gz` (161585214 bytes, md5 0cc5c40796eb4a5d703eeab117b9503e), folder `FLUXNET/FLUXNETsites/FI-Hyy/` and `FLUXNET/TRENDY_CO2_1700_2018.nc` |
| Licence | inputs: CC-BY-4.0 (the Zenodo record; FLUXNET2015 data via the FLUXNET community, CO2 record by C. Le Quere for the Global Carbon Project, redistributed in that record with her permission). `run_parameters.txt`, `outputVariableDescriptors.xml` and the edited `job_options_file.txt` come from the CLASSIC v1.0 source tree: Open Government Licence - Canada / GPL-2.0 |
| Size | 4.2 MB in `inputs/` |
| KI | `CLASSIC` |

## What is in inputs/
- `metVar_{sw,lw,pr,ta,qa,wi,ap}.nc`: the site's half-hourly forcing files cut to 2005-01-01 .. 2006-12-31
  (35040 steps, CLASSIC's `day as YYYYMMDD.FFFF` time axis kept; values unchanged).
- `FI-Hyy_init.nc`, `siteinfo.yaml`, `TRENDY_CO2_1700_2018.nc`: unchanged from the record.
- `run_parameters.txt` = `configurationFiles/template_run_parameters.txt`, `outputVariableDescriptors.xml`
  = `configurationFiles/outputVariableDescriptors.xml` of CLASSIC v1.0, unchanged.
- `job_options_file.txt`: `configurationFiles/template_job_options_file.txt` edited the way
  `tools/siteLevelFLUXNET/prep_jobopts.sh` does it (fire, land use and PFT competition off,
  IDISP=1, IZREF=1, ZRFH=ZRFM=23.3 m from siteinfo.yaml), with file names relative to the run
  directory, years 2005-2006, metLoop 1, daily output for both years and monthly output from 2005.
  Options that stay off still named server paths in the template; they now say `not_used.nc`.

## Run
```
python run_reference.py --classic-bin <prefix>/source/repo/bin/CLASSIC_serial.exe
# or CLASSIC_BIN=... / CLASSIC_serial on PATH; 0 = reproduced, 2 = differs or engine failed, 3 = engine/ncdump missing
```
The script copies `inputs/` into a fresh temp dir, copies the init file to `rsfile.nc` (the
restart file CLASSIC overwrites), runs `CLASSIC_serial job_options_file.txt 24.2950/61.8475`
with stdin closed (about 45 s), then reads the netCDF outputs with `ncdump` (found beside the
engine, on PATH, or in the Windows lock's MSYS2 toolchain).

## Expected (recorded 2026-12-04 on Windows x86_64, two clean runs identical)
- 127 output files; 730 daily GPP records
- annual means 2005 / 2006: GPP 5.4313e-8 / 5.4159e-8 kg C m-2 s-1 (about 1713 / 1708 g C m-2 yr-1),
  NPP 2.9913e-8 / 2.9090e-8, NEP 2.49e-9 / -2.3e-11, latent heat 15.02 / 14.29 W m-2,
  sensible heat 35.53 / 42.36 W m-2, runoff 4.44e-6 / 2.47e-6 kg m-2 s-1,
  precipitation 1.0591e-5 / 7.9985e-6 kg m-2 s-1 (forcing pass-through)
- end of 2006: vegetation carbon 15.400 kg C m-2, soil carbon 20.141 kg C m-2, LAI 6.123
- relative tolerance 1e-5 with small absolute floors (see expected.json)

These values check that the engine reproduces itself, not that it matches the tower: there is
no spin-up, and the run is two years.

## Engine note (Windows lock)
The Windows lock compiles CLASSIC with the Makefile's serial flags, which include
`-ffpe-trap=invalid,zero,overflow`. With the MSYS2 netCDF 4.10 / HDF5 2.2 libraries that
binary stops with SIGFPE in the first `nf90_open` (netCDF/HDF5 library initialisation), before
reading any input, so the lock's `CLASSIC_serial.exe` exits non-zero on this case (exit 2 here).
The values above were recorded with the lock's own compile step replayed without
`-ffpe-trap=invalid,zero,overflow` (same sources, compiler, other flags and DLL closure);
trapping only sets FPU flags at start-up, it does not change the generated code. The lock
needs that flag dropped (and re-proving) before this case passes with an installed engine.
