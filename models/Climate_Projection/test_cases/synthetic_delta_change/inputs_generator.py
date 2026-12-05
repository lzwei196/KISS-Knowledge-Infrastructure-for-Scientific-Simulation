#!/usr/bin/env python3
"""Write the synthetic inputs of the Climate_Projection case "synthetic_delta_change".

NOT run by the case: run_reference.py only reads the committed inputs/ (manifest.json records
their sha256). Run this to rebuild them, then refresh manifest.json:

    python inputs_generator.py            # writes ./inputs next to this script
    python inputs_generator.py OUT_DIR    # writes elsewhere

Needs numpy + xarray + scipy (the lock's closure). Every file is written as classic NetCDF
(64-bit offset, engine="scipy"), so the bytes do not depend on HDF5 and either backend of the
lock reads them. All values are closed-form (sines and cosines, no random numbers) and stored
as float32, so a rebuild gives the same values to float32 rounding.

What is written (all synthetic, nothing is real data):

grid/basin_grid_synbasin.nc
    A 3 x 4 grid at 0.25 deg (lat 30.125-30.625 N, lon 110.125-110.875 E, ascending) with an
    int32 'mask'(lat, lon): 1 in the three western columns (9 basin cells), 0 in the eastern
    column (bounding box outside the basin). s3 takes this path but does not read it; it is
    the grid that s1 would have used to choose the cells.

cmip6/historical/SYNTH-ESM_r1_{pr,tasmax,tasmin}_synbasin.nc   (2003-2014, 4380 days)
cmip6/ssp245/SYNTH-ESM_245_{pr,tasmax,tasmin}_synbasin.nc      (2039-2052, 5110 days)
    The layout s1 (extract_cmip6_basin.py) writes and s2 reads: one variable (time, cell),
    coordinates cell_lat/cell_lon (the 9 basin cells in np.argwhere(mask) order), daily,
    pr in mm/day, tasmax/tasmin in degC. Time is 'days since <first year>-01-01' on the
    'noleap' calendar, as many CMIP6 GCMs use (decoded by cftime).
    Designed signal, j = day of year (0-364), m = month, k = cell index:
      seas(j)      = -cos(2 pi (j - 15) / 365)        (coldest mid-January)
      tasmax       = 16 + 11 seas - 1.5 row + 0.4 col + weather(d, k)
      tasmin       = tasmax - (9 + 2 seas)
      weather      = 2.5 sin(2 pi d / 9.3 + 0.7 k) cos(2 pi d / 23.1 + 0.3 k)
      pr           = A(m, k) * 4 max(0, sin(2 pi d / 5.7 + k))^2   (wet/dry spells, mean 1)
      A_hist(m, k) = 0.6 + 5 exp(-(m - 7)^2 / 6) + 0.1 k  mm/day
    Future = same climate + designed change:
      dTmax(m, k)  = 2.0 + 0.6 cos(2 pi (m - 7) / 12) + 0.05 k   degC (largest in July)
      dTmin(m, k)  = 2.6 - 0.4 cos(2 pi (m - 7) / 12) + 0.05 k   degC (largest in January)
      ratio(m, k)  = 1 + 0.15 cos(2 pi (m - 1) / 12) + 0.02 (k - 4)
    Two edge cases of s2 are built in:
      cell 0, January: A_hist = 0.05 mm/day (below PR_FLOOR 0.1) and A_future = 0.3, so the
        ratio uses the floor (about 0.3 / 0.1 = 3, not 6);
      cell 8, July: A_hist = 0.8 and A_future = 6.4 (ratio about 8), clipped to 5.0.
    Years outside the case periods (reference 2005-2014, future 2041-2050) carry a trap:
      historical 2003-2004 are +5 degC and pr x3, future 2039-2040 and 2051-2052 are -5 degC
      and pr x3, so a wrong period slice changes the deltas visibly.

forcing_1d/{temp,prec,pres,srad,lrad,wind,shum}_SYNTH_03hr_025deg_2004MM_synbasin.nc
    The baseline layout s3 (apply_deltas_forcing.py) reads: one file per variable per month
    of the leap year 2004 (7 x 12 = 84 files), 3-hourly steps on the standard calendar
    ('hours since 2004-01-01'), one data variable named like the prefix with dims
    (time, lat, lon) on the full 3 x 4 grid (the eastern column is matched to its nearest
    basin cell by s3). Units are the forcing_1d (CMFD) NetCDF units that
    convert_projected_forcing.py requires: temp K, prec kg m-2 s-1, pres Pa, srad W m-2,
    lrad W m-2, wind m s-1, shum kg kg-1.
"""
import sys
from pathlib import Path

import numpy as np
import xarray as xr

MODEL, SCEN, BASIN = "SYNTH-ESM", "245", "synbasin"
LAT = np.array([30.125, 30.375, 30.625])
LON = np.array([110.125, 110.375, 110.625, 110.875])
MASK = np.array([[1, 1, 1, 0]] * 3, dtype=np.int32)
HIST_YEARS = (2003, 2014)
FUT_YEARS = (2039, 2052)
REF, FUT = (2005, 2014), (2041, 2050)          # periods passed to s2 by run_reference.py
BASE_YEAR = 2004                               # leap year: s3 drops Feb 29 for non-leap targets
NOLEAP_MONTH_DAYS = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
NC = dict(engine="scipy", format="NETCDF3_64BIT")
UNITS = {"temp": "K", "prec": "kg m-2 s-1", "pres": "Pa", "srad": "W m-2",
         "lrad": "W m-2", "wind": "m s-1", "shum": "kg kg-1"}
LONG = {"temp": "near-surface air temperature", "prec": "precipitation rate",
        "pres": "surface air pressure", "srad": "surface downward shortwave radiation",
        "lrad": "surface downward longwave radiation", "wind": "near-surface wind speed",
        "shum": "near-surface specific humidity"}


def cells():
    rc = np.argwhere(MASK > 0)                    # the order s1 uses (np.argwhere on mask)
    return rc[:, 0], rc[:, 1], LAT[rc[:, 0]], LON[rc[:, 1]]


def noleap_axis(y0, y1):
    """Per day: year, month (1-12), day of year (0-364), running day index."""
    month_of_doy = np.repeat(np.arange(1, 13), NOLEAP_MONTH_DAYS)
    years = np.repeat(np.arange(y0, y1 + 1), 365)
    doy = np.tile(np.arange(365), y1 - y0 + 1)
    return years, month_of_doy[doy], doy, np.arange(len(years))


def cmip(kind):
    y0, y1 = HIST_YEARS if kind == "hist" else FUT_YEARS
    years, month, doy, d = noleap_axis(y0, y1)
    row, col, clat, clon = cells()
    k = np.arange(len(row))
    D, K, M = d[:, None], k[None, :], month[:, None]
    seas = -np.cos(2 * np.pi * (doy[:, None] - 15) / 365.0)
    weather = 2.5 * np.sin(2 * np.pi * D / 9.3 + 0.7 * K) * np.cos(2 * np.pi * D / 23.1 + 0.3 * K)
    tmax = 16 + 11 * seas - 1.5 * row[None, :] + 0.4 * col[None, :] + weather
    tmin = tmax - (9 + 2 * seas)
    a = 0.6 + 5.0 * np.exp(-((M - 7.0) ** 2) / 6.0) + 0.1 * K
    a = np.where((K == 0) & (M == 1), 0.05, a)
    a = np.where((K == 8) & (M == 7), 0.8, a)
    if kind == "fut":
        cm7 = np.cos(2 * np.pi * (M - 7) / 12.0)
        tmax = tmax + 2.0 + 0.6 * cm7 + 0.05 * K
        tmin = tmin + 2.6 - 0.4 * cm7 + 0.05 * K
        ratio = 1 + 0.15 * np.cos(2 * np.pi * (M - 1) / 12.0) + 0.02 * (K - 4)
        a = a * ratio
        a = np.where((K == 0) & (M == 1), 0.3, a)
        a = np.where((K == 8) & (M == 7), 6.4, a)
        trap = ((years < FUT[0]) | (years > FUT[1]))[:, None]
        sign = -1.0
    else:
        trap = ((years < REF[0]) | (years > REF[1]))[:, None]
        sign = 1.0
    spells = 4.0 * np.maximum(0.0, np.sin(2 * np.pi * D / 5.7 + K)) ** 2
    pr = a * spells
    tmax = np.where(trap, tmax + sign * 5.0, tmax)
    tmin = np.where(trap, tmin + sign * 5.0, tmin)
    pr = np.where(trap, pr * 3.0, pr)
    time = xr.Variable("time", d.astype(np.int32),
                       {"units": f"days since {y0}-01-01 00:00:00", "calendar": "noleap",
                        "standard_name": "time"})
    scen = "r1" if kind == "hist" else SCEN
    out = {}
    for var, vals, units, long_name in (("pr", pr, "mm/day", "precipitation"),
                                        ("tasmax", tmax, "degC", "tasmax"),
                                        ("tasmin", tmin, "degC", "tasmin")):
        ds = xr.Dataset(
            {var: xr.DataArray(vals.astype(np.float32), dims=["time", "cell"],
                               attrs={"long_name": long_name, "units": units,
                                      "cmip6_model": MODEL, "scenario": scen})},
            coords={"time": time, "cell_lat": ("cell", clat), "cell_lon": ("cell", clon)},
            attrs={"source": f"SYNTHETIC CMIP6-style daily series for the Climate_Projection "
                             f"reference case ({MODEL} {scen}); not real model output",
                   "basin": BASIN})
        out[f"{MODEL}_{scen}_{var}_{BASIN}.nc"] = ds
    return out


def forcing():
    t = np.arange(0, 366 * 24, 3)                           # hours since 2004-01-01, 2928 steps
    hour = (t % 24)[:, None, None]
    doy = (t // 24)[:, None, None]
    tdays = t[:, None, None] / 24.0
    i = np.arange(3)[None, :, None]
    l = np.arange(4)[None, None, :]
    seas = -np.cos(2 * np.pi * (doy - 15) / 366.0)
    temp = 273.15 + 12 + 10 * seas - 1.2 * i + 0.3 * l + 4 * np.sin(2 * np.pi * (hour - 9) / 24.0)
    rate = 1.0 + 4.0 * np.exp(-(((doy - 196) / 50.0) ** 2))                 # mm/day
    prec = rate / 86400.0 * 4 * np.maximum(0.0, np.sin(2 * np.pi * tdays / 4.1 + 0.5 * i + 0.3 * l)) ** 2
    pres = 95000 - 300 * i + 100 * l + 400 * np.cos(2 * np.pi * doy / 366.0) + 0 * hour
    srad = np.maximum(0.0, np.sin(np.pi * (hour - 6) / 12.0)) * 900 * (0.75 + 0.25 * seas) + 0 * i + 0 * l
    lrad = 300 + 2.5 * (temp - 283.15)
    wind = 2.5 + 1.0 * np.sin(2 * np.pi * tdays / 2.7 + l) + 0 * i
    shum = 0.008 + 0.004 * seas + 0.0002 * i + 0 * l + 0 * hour
    fields = dict(temp=temp, prec=prec, pres=pres, srad=srad, lrad=lrad, wind=wind, shum=shum)
    times = np.datetime64(f"{BASE_YEAR}-01-01T00") + t.astype("timedelta64[h]")
    months = times.astype("datetime64[M]").astype(int) % 12 + 1
    out = {}
    for var, vals in fields.items():
        vals = np.broadcast_to(vals, (len(t), 3, 4)).astype(np.float32)
        for m in range(1, 13):
            sel = np.where(months == m)[0]
            time = xr.Variable("time", t[sel].astype(np.int32),
                               {"units": f"hours since {BASE_YEAR}-01-01 00:00:00",
                                "calendar": "standard", "standard_name": "time"})
            ds = xr.Dataset(
                {var: xr.DataArray(vals[sel], dims=["time", "lat", "lon"],
                                   attrs={"units": UNITS[var], "long_name": LONG[var]})},
                coords={"time": time,
                        "lat": ("lat", LAT, {"units": "degrees_north"}),
                        "lon": ("lon", LON, {"units": "degrees_east"})},
                attrs={"source": "SYNTHETIC forcing_1d-style baseline (CMFD layout and units) "
                                 "for the Climate_Projection reference case; not real data",
                       "basin": BASIN})
            out[f"{var}_SYNTH_03hr_025deg_{BASE_YEAR}{m:02d}_{BASIN}.nc"] = ds
    return out


def main():
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent / "inputs"
    grid = xr.Dataset(
        {"mask": xr.DataArray(MASK, dims=["lat", "lon"],
                              attrs={"long_name": "basin mask (1 = basin cell)", "units": "1"})},
        coords={"lat": ("lat", LAT, {"units": "degrees_north"}),
                "lon": ("lon", LON, {"units": "degrees_east"})},
        attrs={"source": "SYNTHETIC 0.25 deg basin grid for the Climate_Projection reference case",
               "basin": BASIN})
    jobs = [("grid", {f"basin_grid_{BASIN}.nc": grid}),
            ("cmip6/historical", cmip("hist")),
            ("cmip6/ssp245", cmip("fut")),
            ("forcing_1d", forcing())]
    n = 0
    for sub, files in jobs:
        d = root / sub
        d.mkdir(parents=True, exist_ok=True)
        for name, ds in files.items():
            ds.to_netcdf(d / name, **NC)
            n += 1
    print(f"wrote {n} files under {root}")


if __name__ == "__main__":
    main()
