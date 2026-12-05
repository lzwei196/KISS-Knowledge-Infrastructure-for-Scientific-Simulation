# HexWatershed — foundation test case: "dabie_hexagon"

Watershed delineation by the PNNL HexWatershed 1.5.0 engine on a real DEM: a 943-cell hexagon mesh
(600 m edge) over an SRTM clip of the northern Dabie Shan foothills in the upper Huaihe basin
(about 115.60-115.89 E, 31.32-31.64 N; a mountain catchment that drains north out of the domain).
The engine runs its whole chain: Priority-Flood depression filling, steepest-descent flow direction,
flow accumulation, stream grid, watershed boundary, confluences, stream segments and topology, stream
order, subbasins and the watershed characteristics.

| | |
|---|---|
| Engine | HexWatershed 1.5.0 (pnnl/hexwatershed e96ef94547b19d2a6d7949a6c735c7ed4750a6f2), C++, built by `kiss/locks/HexWatershed/windows-x86_64.yaml` |
| DEM | SRTM 1 Arc-Second Global (NASA/USGS, public domain), clipped, warped to UTM 50N |
| Mesh | hexagon tiling written for this case by `make_inputs.py` (no third-party content) |
| KI | `HexWatershed` |

## Inputs (`inputs/`, 4.5 MB)
* `hexwatershed.cfg` — the 1.5.0 engine's own configuration format: one `key value` pair per line
  (the KI docs describe a newer JSON configuration that 1.5.0 does not read). Paths are relative to the
  working directory: the DEM is `<sWorkspace_data>/raster/dem/<sFilename_elevation_raster>`, the mesh
  `<sWorkspace_data>/vector/<sFilename_hexagon_polygon_shapefile>`; `iFile_type_io 1` selects the
  shapefile mesh path (0, the netCDF path, is stubbed out in the lock build); `accumulation_threshold 15`
  is an absolute cell count; results go to `output/case1/`.
* `raster/dem/dem.tif` — 917 x 1167 px, 30 m, Float32, EPSG:32650, bilinear warp of the SRTM
  1-arc-second tile data. A one-pixel -9999 frame is deliberate: 1.5.0 takes the minimum value of the
  whole raster as its missing value, so the raster must hold a value below every real elevation.
* `vector/hexagon.shp/.shx/.dbf/.prj` — 943 flat-top hexagons, 600 m edge, EPSG:32650, all inside the
  frame. The engine samples the DEM at each cell centre (nearest pixel) and finds neighbours by shared
  vertices.

The mesh is plain geometry, so no pyflowline is needed (the lock's environment does not carry it).
`make_inputs.py` regenerates both inputs from an SRTM 1-arc-second GeoTIFF with GDAL; the case never
runs it. The DEM was cut from an SRTM 1-arc-second mosaic clipped to the Huaihe basin (EPSG:4326,
nodata -9999; 306,084,834 bytes, sha256 5c04ac6ee0367a4852f0d06c79afd5399de698906f3aaabd5f102c82f48a8862).
SRTM 1 Arc-Second Global is distributed by USGS EROS (doi:10.5066/F7PR7TFT) as a US Government work
without copyright restriction; please cite NASA/USGS SRTM when reusing it.

## Run
```
python run_reference.py    # finds hexwatershed (--hexwatershed-bin, $HEXWATERSHED_BIN, PATH, KI install); 0=PASS 2=differs 3=missing
# equivalently, in a copy of inputs/:  OMP_NUM_THREADS=1 hexwatershed hexwatershed.cfg
```
The runner copies `inputs/` to a fresh temp dir, runs the engine there with stdin closed and
`OMP_NUM_THREADS=1`, and reads the shapefile outputs with the standard library only. One thread is
required: `find_all_neighbors()` resets a per-cell flag of the whole mesh inside an OpenMP loop, so
several threads can hide neighbours from each other. The engine's process exit code is 1 on success
(`main` returns its status flag), so the runner judges by stdout and outputs, not the exit code.

## Expected (`expected.json`; two clean runs gave identical values)
943 active cells (823 interior), outlet at E 375300.00, N 3499774.99 (EPSG:32650) with 458 upstream
cells, 458 watershed cells = 4.28371e8 m2, 20 stream segments and 20 subbasins, 9 confluences,
maximum stream order 2, longest stream 38451.5 m, total stream length 143414 m, mean slope 0.0690734,
filled interior elevations 107.01-1125.76 m (mean 365.56 m), flow-accumulation sum 13146.
Integer counts are exact; elevations within 0.01 m; the characteristics within their printed precision.

## Engine limitations this case works around
* **Depression filling crashed in the lock as first proved**: `domain::find_lowest_cell` returns
  uninitialised indices when the boundary queue holds one cell (its guard reads `size() < 2`), so the
  final pop of every fill erased an arbitrary element (std::bad_alloc here). The lock now corrects the
  guard to `size() < 1` in a build step (see the lock's provenance); a binary built before 2026-12-04
  stops after "Finished initialization!" and the case reports exit 2.
* **The outlet must not be a confluence**: when two stream cells flow into the outlet, the segment
  count `nSegment` misses the outlet's branches and stream ordering indexes segment 0 (out_of_range).
  Here the outlet's inflows carry 444, 8 and 0 cells, so any threshold above 8 is safe; 15 is used.

Values recorded on 2026-12-04 with the Windows x86_64 lock build; the Linux server has not run this
case yet. A missing binary is reported (exit 3), never faked.
