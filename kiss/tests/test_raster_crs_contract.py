"""Raster delivery checks compare declared CRS with actual bytes before publishing."""
from pathlib import Path
import hashlib
import socket

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from kiss_cli import data_contract, obs_access, obs_subset
from .test_obs_subset import Response, client, json_response


REQUEST = {"dataset_id": "synthetic-static-raster", "bbox": [0, 0, 1, 1], "variables": []}
ESTIMATE = {"subsettable": True, "kind": "raster", "estimated_output_bytes": 1000,
            "over_output_cap": False, "coverage_complete": True, "selection_empty": False,
            "n_selected_cells": 1, "n_parts": 1, "variables": [], "transformations": [],
            "native_crs": "EPSG:4326", "snapped_output_bounds": [0, 0, 1, 1]}


@pytest.fixture(autouse=True)
def offline_authority(tmp_path, monkeypatch):
    # These directories are outside the synthetic project. Never use host keys
    # or a live service to exercise the production acquisition path.
    for name in ("GEOFORGE_APP_DATA_DIR", "GEOFORGE_FLOW_KEYS", "GEOFORGE_FLOW_REGISTRY",
                 "GEOFORGE_KI_GUARD_HOME", "GEOFORGE_KI_VERIFICATION_HOME",
                 "GEOFORGE_KI_ADAPTATION_HOME"):
        monkeypatch.setenv(name, str(tmp_path / "host-state" / name.lower()))
    for name in ("GDAL_DATA", "PROJ_DATA", "PROJ_LIB"):
        monkeypatch.delenv(name, raising=False)

    def forbidden(*args, **kwargs):
        raise AssertionError("CRS fixtures must not use network or real credential stores")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket.socket, "connect_ex", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(obs_access.secret_store, "get_secret", forbidden)


def _raster(tmp_path, crs):
    path = tmp_path / "one-cell.tif"
    with rasterio.open(path, "w", driver="GTiff", width=1, height=1, count=1,
                       dtype="uint8", crs=crs, transform=from_origin(0, 1, 1, 1)) as ds:
        ds.write(np.array([[7]], dtype="uint8"), 1)
    return path


def _part(path, crs="EPSG:4326"):
    payload = path.read_bytes()
    return {"n": 0, "name": path.name, "bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(), "bounds": [0, 0, 1, 1], "crs": crs}


@pytest.mark.parametrize(("actual", "declared"), [
    ("EPSG:3857", "EPSG:4326"), ("EPSG:4326", "EPSG:3857"),
])
def test_same_numeric_bounds_do_not_hide_different_coordinate_frames(tmp_path, actual, declared):
    path = _raster(tmp_path, actual)
    part = _part(path, declared)
    before = path.read_bytes()
    # Public metadata is self-consistent; it is the file reader that can catch
    # the disagreement between metres and degrees.
    estimate = {**ESTIMATE, "native_crs": declared}
    assert data_contract.check_manifest_scope(REQUEST, estimate, [part])["status"] == "passed"
    with pytest.raises(ValueError, match="(?i)crs"):
        data_contract.inspect_native_files(tmp_path, REQUEST, [part])
    assert path.read_bytes() == before


@pytest.mark.parametrize(("actual", "encoding"), [
    ("EPSG:4326", "EPSG:4326"), ("EPSG:4326", "epsg:4326"),
    ("EPSG:4326", "OGC:CRS84"), ("EPSG:4326", "CRS84"),
    ("EPSG:4326", "urn:ogc:def:crs:EPSG::4326"),
    ("EPSG:4326", "+proj=longlat +datum=WGS84 +no_defs"),
    ("EPSG:4326", "wkt"), ("EPSG:3857", "wkt"),
    ("EPSG:4326", "wkt2"), ("EPSG:3857", "wkt2"),
    ("EPSG:4326", "wkt-quoted-metadata"),
    ("EPSG:32631", "+proj=utm +zone=31 +datum=WGS84 +units=m +no_defs"),
    ("EPSG:3857", "+proj=merc +a=6378137 +b=6378137 +lat_ts=0 +lon_0=0 "
                   "+x_0=0 +y_0=0 +k=1 +units=m +nadgrids=@null +wktext +no_defs"),
])
def test_equivalent_crs_encodings_preserve_valid_native_rasters(tmp_path, actual, encoding):
    path = _raster(tmp_path, actual)
    declared = encoding
    if encoding.startswith("wkt"):
        version = "WKT2_2019" if encoding == "wkt2" else "WKT1_GDAL"
        declared = rasterio.crs.CRS.from_string(actual).to_wkt(version=version)
        if encoding == "wkt-quoted-metadata":
            declared = declared.replace('"WGS 84"', '"Custom EXTENSION PARAMETERFILE"', 1)
    part = _part(path, declared)
    result = data_contract.inspect_native_files(tmp_path, REQUEST, [part])
    assert result["status"] == "passed" and result["pending"] == []
    assert result["files"][0]["crs"] == actual
    assert result["files"][0]["bounds"] == [0, 0, 1, 1]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == part["sha256"]


def test_missing_actual_crs_remains_pending(tmp_path):
    path = _raster(tmp_path, None)
    result = data_contract.inspect_native_files(tmp_path, REQUEST, [_part(path)])
    assert result["status"] == "pending" and "file_crs_unknown" in result["pending"]
    assert result["files"][0]["crs"] is None


@pytest.mark.parametrize("actual", ["EPSG:4326", "EPSG:3857"])
def test_absent_manifest_crs_retains_observation_without_inventing_scope(tmp_path, actual):
    path = _raster(tmp_path, actual)
    part = _part(path)
    del part["crs"]
    scope = data_contract.check_manifest_scope(REQUEST, ESTIMATE, [part])
    assert scope["status"] == "pending" and "output_bounds_or_crs_unknown" in scope["pending"]
    content = data_contract.inspect_native_files(tmp_path, REQUEST, [part])
    assert content["status"] == "passed" and content["pending"] == []
    assert content["files"][0]["crs"] == actual


@pytest.mark.parametrize("declared", ["not-a-crs-PRIVATE_CRS_VALUE", "EPSG:999999999"])
def test_invalid_declared_crs_rejected_without_reflecting_untrusted_value(tmp_path, declared):
    path = _raster(tmp_path, "EPSG:4326")
    with pytest.raises(ValueError, match="(?i)crs") as failure:
        data_contract.inspect_native_files(tmp_path, REQUEST, [_part(path, declared)])
    assert declared not in str(failure.value)


@pytest.mark.parametrize("declared", [
    "https://crs.example.invalid/definition",
    "http://crs.example.invalid/definition",
    "C:/synthetic/never-open.prj", "./never-open.prj",
    r"\\synthetic.invalid\share\never-open.prj",
    "/vsicurl/https://crs.example.invalid/definition",
    "DICT:never-open.wkt,1",
    "+init=synthetic:definition",
    "+proj=longlat +datum=WGS84 +init=synthetic:definition",
    "+proj=longlat +datum=WGS84 +nadgrids=synthetic.gsb",
    "+proj=longlat +datum=WGS84 +geoidgrids=synthetic.gtx",
    "+proj=pipeline +step +init=synthetic:definition",
    "+proj=hgridshift +grids=synthetic.gsb",
    "+proj=longlat +datum=NAD27 +no_defs",
    {"init": "synthetic:definition"}, '{"init":"synthetic:definition"}',
    "EPSG:4326\x00C:/synthetic/never-open.prj",
    "wkt-resource-init", "wkt-resource-grid", "wkt-grid-extension",
    "wkt-parameter-file", "wkt-proj-method",
])
def test_manifest_resource_references_rejected_before_gdal_parsing(tmp_path, monkeypatch, declared):
    path = _raster(tmp_path, "EPSG:4326")
    if declared in ("wkt-resource-init", "wkt-resource-grid"):
        # Start from a legitimate WKT containing a PROJ4 extension. Never pass
        # the resource-bearing variant to the native parser, even on red runs.
        wkt = rasterio.crs.CRS.from_epsg(3857).to_wkt()
        resource = ("+init=synthetic:definition" if declared == "wkt-resource-init"
                    else "+nadgrids=synthetic.gsb")
        declared = wkt.replace("+nadgrids=@null", resource)
    elif declared == "wkt-grid-extension":
        declared = ('GEOGCS["Synthetic",EXTENSION["PROJ4_GRIDS","synthetic.gsb"]]')
    elif declared == "wkt-parameter-file":
        declared = ('BOUNDCRS[PARAMETERFILE["Grid file","synthetic.gsb"]]')
    elif declared == "wkt-proj-method":
        declared = ('PROJCRS["Synthetic",CONVERSION["Synthetic",'
                    'METHOD["PROJ-based operation method: +proj=pipeline '
                    '+step +init=synthetic:definition"]]]')
    calls = []

    class GuardedCRS:
        @staticmethod
        def forbidden(*args, **kwargs):
            calls.append("native-parser")
            raise AssertionError("Untrusted resource reference reached the native CRS parser")

        from_user_input = from_string = from_epsg = from_proj4 = from_wkt = from_dict = forbidden

    monkeypatch.setattr(rasterio.crs, "CRS", GuardedCRS)
    with pytest.raises(ValueError, match="(?i)crs") as failure:
        data_contract.inspect_native_files(tmp_path, REQUEST, [_part(path, declared)])
    assert calls == []
    assert "synthetic" not in str(failure.value) and "example.invalid" not in str(failure.value)


def test_real_download_rejects_crs_mismatch_before_signing_or_publishing_then_retries(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    path = _raster(tmp_path, "EPSG:3857")
    payload = path.read_bytes()
    part = _part(path)

    def manifest(item):
        return {"job_id": "synthetic-job", "dataset_id": REQUEST["dataset_id"], "ready": True,
                "n_parts": 1, "total_bytes": item["bytes"], "parts": [item]}

    transport = client(json_response(ESTIMATE), json_response({"job_id": "synthetic-job"}),
                       json_response({"status": "ready"}), json_response(manifest(part)),
                       Response(payload, {"X-Content-SHA256": part["sha256"]}))
    estimated = obs_subset.estimate(project, REQUEST, client=transport)
    approved = obs_subset.approve(project, estimated["id"], client=transport)
    ident = approved["id"]
    receipt_module = obs_subset._receipts()
    original_sign = receipt_module.sign
    signed = []

    def record_sign(project, value):
        signed.append(value.get("kind"))
        return original_sign(project, value)

    monkeypatch.setattr(receipt_module, "sign", record_sign)
    failure = None
    try:
        obs_subset.download(project, ident, client=transport)
    except ValueError as error:
        failure = error
    saved = obs_subset.read(project, ident)
    assert failure is not None, f"CRS mismatch accepted: status={saved['status']}, signed={signed}"
    assert "crs" in str(failure).lower()
    assert saved["status"] == "download_failed" and saved.get("error")
    assert saved["authorization"] == approved["authorization"]
    assert not signed and not saved.get("acquisition_receipt") and not saved.get("bound_receipts")
    parent = project / "inputs/geoforge_subsets"
    assert not (parent / ident).exists() and list(parent.iterdir()) == []
    assert len(transport._provided_opener.requests) == 5

    # The server corrects the actual bytes, keeping the same approved job and
    # declared extent; the real retry path must remain usable.
    correct = _raster(tmp_path, "EPSG:4326")
    corrected_part = _part(correct)
    transport._provided_opener.responses.extend([
        json_response({"status": "ready"}), json_response(manifest(corrected_part)),
        Response(correct.read_bytes(), {"X-Content-SHA256": corrected_part["sha256"]})])
    retried = obs_subset.download(project, ident, client=transport)
    assert retried["status"] == "downloaded" and not retried.get("error")
    assert retried["authorization"] == approved["authorization"]
    assert signed == ["subset_acquisition"]
    assert retried["scope_validation"]["status"] == retried["content_validation"]["status"] == "passed"
    assert retried["scientific_validation"] == "pending"
    assert (Path(retried["path"]) / correct.name).read_bytes() == correct.read_bytes()
    assert obs_subset.verified_acquisition(project, retried)
