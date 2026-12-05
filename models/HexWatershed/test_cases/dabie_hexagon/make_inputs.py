#!/usr/bin/env python3
"""Regenerate inputs/ for the HexWatershed dabie_hexagon case (NOT run by run_reference.py).

Writes the two inputs the HexWatershed 1.5.0 engine reads through its shapefile path:
  inputs/raster/dem/dem.tif        SRTM 1-arc-second DEM clip warped to UTM 50N (EPSG:32650), 30 m,
                                   bilinear, Float32, nodata -9999, with a one-pixel -9999 frame
  inputs/vector/hexagon.shp/.shx/.dbf/.prj
                                   flat-top hexagon mesh, 600 m edge, EPSG:32650, one polygon per cell

The engine (domain::read_digital_elevation_model) takes the MINIMUM value of the whole raster as its
missing value, so the raster must hold at least one value below every real elevation: the -9999 frame
guarantees that. Cells are kept only if all six vertices fall at least two pixels inside the frame.
No pyflowline is needed: the mesh is a plain hexagon tiling written with GDAL/OGR.

Usage (any Python with the GDAL bindings, e.g. the HexWatershed lock's env/python.exe):
  python make_inputs.py --srtm <SRTM 1-arcsec GeoTIFF covering 115.58-115.91 E, 31.30-31.66 N> --out inputs
"""
import argparse, math
from pathlib import Path
from osgeo import gdal, ogr, osr

gdal.UseExceptions(); ogr.UseExceptions(); osr.UseExceptions()
EPSG = 32650                                    # WGS 84 / UTM zone 50N
BOUNDS = (367500.0, 3466000.0, 395000.0, 3501000.0)   # xmin, ymin, xmax, ymax (m); about 115.60-115.89 E, 31.32-31.64 N
RES = 30.0                                      # DEM cell size (m)
EDGE = 600.0                                    # hexagon edge length (m)
NODATA = -9999.0


def write_dem(srtm, out):
    out.parent.mkdir(parents=True, exist_ok=True)
    ds = gdal.Warp(str(out), str(srtm), format="GTiff", dstSRS=f"EPSG:{EPSG}", outputBounds=BOUNDS,
                   xRes=RES, yRes=RES, resampleAlg="bilinear", srcNodata=NODATA, dstNodata=NODATA,
                   outputType=gdal.GDT_Float32, creationOptions=["COMPRESS=NONE", "TILED=NO"])
    band = ds.GetRasterBand(1)
    a = band.ReadAsArray()
    a[0, :] = a[-1, :] = NODATA                 # the frame: the engine's missing value is min(raster)
    a[:, 0] = a[:, -1] = NODATA
    band.WriteArray(a)
    ds.FlushCache()
    valid = a[a > NODATA]
    print(f"dem: {a.shape[1]} x {a.shape[0]} px, {valid.size} valid, {valid.min():.1f} .. {valid.max():.1f} m")
    ds = None


def write_mesh(out):
    out.parent.mkdir(parents=True, exist_ok=True)
    xmin, ymin, xmax, ymax = BOUNDS
    lo_x, hi_x, lo_y, hi_y = xmin + 2 * RES, xmax - 2 * RES, ymin + 2 * RES, ymax - 2 * RES
    h = math.sqrt(3.0) * EDGE
    srs = osr.SpatialReference(); srs.ImportFromEPSG(EPSG)
    drv = ogr.GetDriverByName("ESRI Shapefile")
    if out.exists():
        drv.DeleteDataSource(str(out))
    ds = drv.CreateDataSource(str(out))
    lyr = ds.CreateLayer("hexagon", srs, ogr.wkbPolygon)
    lyr.CreateField(ogr.FieldDefn("id", ogr.OFTInteger))
    n = 0
    ncol = int((xmax - xmin) / (1.5 * EDGE)) + 2
    nrow = int((ymax - ymin) / h) + 2
    for j in range(nrow):                       # south to north, then west to east: a fixed cell order
        for i in range(ncol):
            cx = xmin + EDGE + 1.5 * EDGE * i
            cy = ymin + h / 2 + h * j + (h / 2 if i % 2 else 0.0)
            pts = [(round(cx + EDGE * math.cos(math.radians(60 * k)), 3),
                    round(cy + EDGE * math.sin(math.radians(60 * k)), 3)) for k in range(6)]
            if not all(lo_x <= x <= hi_x and lo_y <= y <= hi_y for x, y in pts):
                continue
            ring = ogr.Geometry(ogr.wkbLinearRing)
            for x, y in pts + [pts[0]]:
                ring.AddPoint_2D(x, y)
            poly = ogr.Geometry(ogr.wkbPolygon); poly.AddGeometry(ring)
            f = ogr.Feature(lyr.GetLayerDefn()); f.SetField("id", n + 1); f.SetGeometry(poly)
            lyr.CreateFeature(f); n += 1
    ds = None
    print(f"mesh: {n} hexagons, edge {EDGE:.0f} m")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--srtm", required=True)
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent / "inputs"))
    a = ap.parse_args()
    out = Path(a.out)
    write_dem(a.srtm, out / "raster" / "dem" / "dem.tif")
    write_mesh(out / "vector" / "hexagon.shp")


if __name__ == "__main__":
    main()
