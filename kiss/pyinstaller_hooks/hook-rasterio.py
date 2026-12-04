"""Include Rasterio's native reader and data in raw PyInstaller build routes."""

from PyInstaller.compat import is_win
from PyInstaller.utils.hooks import collect_all


def _runtime_module(name):
    # The application reads rasters; Rasterio's CLI and plotting extras are unused.
    return name not in {"rasterio.rio", "rasterio.plot"} and not name.startswith("rasterio.rio.")


datas, binaries, hiddenimports = collect_all(
    "rasterio", include_py_files=False, filter_submodules=_runtime_module
)

if is_win:
    # Windows wheels keep GDAL/PROJ and their dependent DLLs beside the package.
    from PyInstaller.utils.hooks import collect_delvewheel_libs_directory

    datas, binaries = collect_delvewheel_libs_directory(
        "rasterio", datas=datas, binaries=binaries
    )
