"""Stage 12: the ParkServe comparison logic, on synthetic data only.

No real ParkServe data is ever used in tests (D-016 amendment 1: no redistribution); the
fixtures below are ParkServe-shaped files written by the tests themselves.
"""

from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path
from typing import Any, ClassVar

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import LineString, Point, box

from touchgrass.config.models import ParkServeBenchmark
from touchgrass.core import benchmark as bm
from touchgrass.core.access import BUFFER_CROSSING, COLUMNS, buffer_crossing_points
from touchgrass.paths import RegionPaths
from touchgrass.pipeline.benchmark import (
    ChecksumError,
    read_parkserve,
    verify_file,
)
from touchgrass.pipeline.process import MissingDataError

EPSG = 26910


def _edges(lines: list[LineString]) -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        {
            "edge_id": [f"e{i}" for i in range(len(lines))],
            "u": [i * 2 for i in range(len(lines))],
            "v": [i * 2 + 1 for i in range(len(lines))],
            "length_m": [ln.length for ln in lines],
        },
        geometry=lines,
        crs=EPSG,
    )


PARK = gpd.GeoDataFrame(
    {"park_id": ["p1"], "name": ["Square"]}, geometry=[box(0, 0, 100, 100)], crs=EPSG
)


class TestBufferCrossing:
    def test_street_inside_the_buffer_gets_two_points(self) -> None:
        # A street 30 m south of the park runs through the 61 m buffer: in and out.
        pts = buffer_crossing_points(PARK, _edges([LineString([(-300, -30), (400, -30)])]), 60.96)
        assert len(pts) == 2
        assert list(pts.columns) == COLUMNS
        assert (pts["method"] == BUFFER_CROSSING).all()
        # Offsets are walking costs from each end to the crossing point.
        assert np.allclose(pts["offset_u_m"] + pts["offset_v_m"], 700)

    def test_street_beyond_the_buffer_gets_none(self) -> None:
        pts = buffer_crossing_points(PARK, _edges([LineString([(-300, -90), (400, -90)])]), 60.96)
        assert pts.empty

    def test_ignores_barriers_unlike_our_rule(self) -> None:
        # A street 40 m away counts under the 200 ft rule even though it never touches the
        # park; our 15 m rule would give it no access (that difference is experiment E2).
        pts = buffer_crossing_points(PARK, _edges([LineString([(-300, 140), (400, 140)])]), 60.96)
        assert len(pts) == 2

    def test_dead_end_inside_the_buffer_crosses_once(self) -> None:
        pts = buffer_crossing_points(PARK, _edges([LineString([(50, -200), (50, -20)])]), 60.96)
        assert len(pts) == 1
        assert pts["offset_u_m"].iloc[0] == pytest.approx(200 - 60.96, abs=0.01)


class TestShares:
    def test_weighted_share(self) -> None:
        assert bm.weighted_share(np.array([10, 30]), np.array([True, False])) == 0.25
        assert bm.weighted_share(np.array([0, 0]), np.array([True, False])) == 0.0

    def test_points_within(self) -> None:
        pts = gpd.GeoSeries([Point(5, 5), Point(50, 50), Point(10, 0)], crs=EPSG)
        polys = gpd.GeoSeries([box(0, 0, 10, 10)], crs=EPSG)
        assert bm.points_within(pts, polys).tolist() == [True, False, True]  # edge counts

    def test_points_within_needs_same_crs(self) -> None:
        with pytest.raises(ValueError, match="CRS"):
            bm.points_within(
                gpd.GeoSeries([Point(0, 0)], crs=EPSG), gpd.GeoSeries([box(0, 0, 1, 1)], crs=4326)
            )


class TestDecompose:
    # Interacting knobs: b only matters once a is on.
    SHARE: ClassVar[dict[frozenset[str], float]] = {
        frozenset(): 0.80,
        frozenset({"a"}): 0.84,
        frozenset({"b"}): 0.80,
        frozenset({"a", "b"}): 0.90,
    }

    def test_every_order_telescopes_to_the_total(self) -> None:
        d = bm.decompose(["a", "b"], self.SHARE)
        assert d["total"] == pytest.approx(0.10)
        for order in d["orders"]:
            assert sum(s["delta"] for s in order["steps"]) == pytest.approx(0.10)

    def test_order_changes_steps_and_shapley_averages_them(self) -> None:
        d = bm.decompose(["a", "b"], self.SHARE)
        # a first: a +0.04, b +0.06. b first: b +0.00, a +0.10.
        assert d["spread"]["b"] == {"min": pytest.approx(0.0), "max": pytest.approx(0.06)}
        assert d["shapley"]["a"] == pytest.approx(0.07)
        assert d["shapley"]["b"] == pytest.approx(0.03)
        assert sum(d["shapley"].values()) == pytest.approx(d["total"])

    def test_needs_every_subset(self) -> None:
        with pytest.raises(ValueError, match="missing"):
            bm.decompose(["a", "b"], {frozenset(): 0.8, frozenset({"a", "b"}): 0.9})

    def test_subsets(self) -> None:
        assert len(bm.subsets(["a", "b", "c"])) == 8
        assert bm.subsets(["a"])[0] == frozenset()


class TestAgreement:
    def test_independent_answers_have_zero_kappa(self) -> None:
        a = bm.agreement(np.ones(4), np.array([1, 1, 0, 0], bool), np.array([1, 0, 1, 0], bool))
        assert a["agreement"] == 0.5
        assert a["kappa"] == pytest.approx(0.0)

    def test_identical_answers_have_kappa_one_and_weights_count(self) -> None:
        mask = np.array([True, False, True])
        a = bm.agreement(np.array([5, 1, 4]), mask, mask)
        assert a["agreement"] == 1.0 and a["kappa"] == pytest.approx(1.0)
        assert a["population"] == {
            "both": 9.0,
            "ours_only": 0.0,
            "theirs_only": 0.0,
            "neither": 1.0,
        }

    def test_hand_computed_kappa(self) -> None:
        # 60 both, 10 ours only, 20 theirs only, 10 neither (residents).
        pop = np.array([60, 10, 20, 10])
        a = bm.agreement(pop, np.array([1, 1, 0, 0], bool), np.array([1, 0, 1, 0], bool))
        p_o, p_e = 0.7, 0.7 * 0.8 + 0.3 * 0.2
        assert a["kappa"] == pytest.approx((p_o - p_e) / (1 - p_e))


# ----------------------------------------------------------------------------- source


def _cfg(file: str, sha: str, gdb: str = "fake.gpkg") -> ParkServeBenchmark:
    return ParkServeBenchmark.model_validate(
        {
            "file": file,
            "sha256": sha,
            "download_url": "https://example.org/download",
            "place_geoid": "9900001",
            "layers": {
                "gdb": gdb,
                "park_id_field": "ParkID",
                "park_name_field": "Park_Name",
                "service_area_park_id_field": "ParkID",
                "place_id_field": "ID",
                "place_population_field": "TOTAL_POP",
                "place_served_field": "SUM_TOTPOPSVCA",
            },
            "published": {"share": 0.5, "source": "test", "url": "https://example.org/p"},
            "attribution": "Synthetic",
            "citation": "Synthetic",
            "license": {"name": "test"},
        }
    )


def _write_fake_parkserve(tmp: Path) -> Path:
    """A zip holding a GeoPackage with ParkServe-shaped layers (all invented)."""
    gpkg = tmp / "fake.gpkg"
    crs = 26910
    gpd.GeoDataFrame(
        {
            "ParkID": ["9900001-1", "9900001-2", "9900001-3"],
            "Park_Name": ["Open", "Closed", "Far"],
            "Park_Access": [3, 4, 3],
        },
        geometry=[box(0, 0, 100, 100), box(200, 0, 300, 100), box(90_000, 0, 90_100, 100)],
        crs=crs,
    ).to_file(gpkg, layer="Parks", driver="GPKG")
    gpd.GeoDataFrame(
        {"ParkID": ["9900001-1", "9900001-2", "9900001-3"], "Park_Name": ["Open", "Closed", "Far"]},
        geometry=[box(-800, -800, 900, 900), box(0, 0, 1, 1), box(89_000, 0, 91_000, 100)],
        crs=crs,
    ).to_file(gpkg, layer="AllServiceAreas", driver="GPKG")
    gpd.GeoDataFrame(
        {
            "ID": ["9900001"],
            "NAME": ["Testville city"],
            "TOTAL_POP": [1000],
            "SUM_TOTPOPSVCA": [800.0],
        },
        geometry=[box(-1000, -1000, 1000, 1000)],
        crs=crs,
    ).to_file(gpkg, layer="Places_Statistics", driver="GPKG")
    z = tmp / "parkserve.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.write(gpkg, "fake.gpkg")
    return z


class TestManualSource:
    def test_missing_file_says_where_to_download(self, tmp_path: Path) -> None:
        paths = RegionPaths("testville-zz", tmp_path)
        with pytest.raises(MissingDataError, match=r"example\.org/download"):
            verify_file(_cfg("ps.zip", "0" * 64), paths)

    def test_wrong_checksum_is_refused(self, tmp_path: Path) -> None:
        paths = RegionPaths("testville-zz", tmp_path)
        f = paths.raw_source("parkserve") / "ps.zip"
        f.parent.mkdir(parents=True)
        f.write_bytes(b"not the pinned file")
        with pytest.raises(ChecksumError, match="pinned"):
            verify_file(_cfg("ps.zip", "0" * 64), paths)

    def test_pinned_file_gets_a_manifest(self, tmp_path: Path) -> None:
        paths = RegionPaths("testville-zz", tmp_path)
        f = paths.raw_source("parkserve") / "ps.zip"
        f.parent.mkdir(parents=True)
        f.write_bytes(b"pinned")
        sha = hashlib.sha256(b"pinned").hexdigest()
        _path, manifest = verify_file(_cfg("ps.zip", sha), paths)
        assert manifest.stored_sha256 == sha and manifest.extra["manual_download"] is True
        assert verify_file(_cfg("ps.zip", sha), paths)[1].retrieved_at == manifest.retrieved_at


class TestReadParkServe:
    def test_reads_open_parks_in_the_buffer_and_their_service_areas(self, tmp_path: Path) -> None:
        z = _write_fake_parkserve(tmp_path)
        buffer = gpd.GeoSeries([box(-1500, -1500, 1500, 1500)], crs=EPSG).to_crs(4326).iloc[0]
        data = read_parkserve(z, _cfg(z.name, "0" * 64), buffer, EPSG)
        assert data.parks["park_id"].tolist() == ["ps:9900001-1"]  # closed and far dropped
        assert data.parks["name"].tolist() == ["Open"]
        assert data.service_areas["park_id"].tolist() == ["ps:9900001-1"]
        assert data.place["share"] == pytest.approx(0.8)
        assert data.parks.crs.to_epsg() == EPSG


# ----------------------------------------------------------------------------- end to end


def benchmarked_region(tmp_path: Path) -> tuple[Any, RegionPaths, Any]:
    """The synthetic network region, analysed, with a ParkServe-shaped file pinned."""
    from touchgrass.config.models import BenchmarksConfig
    from touchgrass.pipeline.analyze import run_analysis
    from touchgrass.pipeline.network import run_network

    from .test_network import build_network_region

    cfg, paths = build_network_region(tmp_path)
    run_network(cfg, paths)
    analysis = run_analysis(cfg, paths, repo=tmp_path)
    # ParkServe-shaped file: West Woods as the only park, one service area over everything.
    gpkg = tmp_path / "fake.gpkg"
    woods = box(-123.02, 45.00, -123.00, 45.01)
    gpd.GeoDataFrame(
        {"ParkID": ["9900001-1"], "Park_Name": ["West Woods"], "Park_Access": [3]},
        geometry=[woods],
        crs=4326,
    ).to_file(gpkg, layer="Parks", driver="GPKG")
    gpd.GeoDataFrame(
        {"ParkID": ["9900001-1"], "Park_Name": ["West Woods"]},
        geometry=[box(-123.05, 44.99, -122.95, 45.02)],
        crs=4326,
    ).to_file(gpkg, layer="AllServiceAreas", driver="GPKG")
    gpd.GeoDataFrame(
        {"ID": ["9900001"], "NAME": ["Testville"], "TOTAL_POP": [100], "SUM_TOTPOPSVCA": [90.0]},
        geometry=[box(-123.05, 44.99, -122.95, 45.02)],
        crs=4326,
    ).to_file(gpkg, layer="Places_Statistics", driver="GPKG")
    raw = paths.raw_source("parkserve") / "ps.zip"
    raw.parent.mkdir(parents=True)
    with zipfile.ZipFile(raw, "w") as zf:
        zf.write(gpkg, "fake.gpkg")
    sha = hashlib.sha256(raw.read_bytes()).hexdigest()
    cfg = cfg.model_copy(update={"benchmarks": BenchmarksConfig(parkserve=_cfg("ps.zip", sha))})

    return cfg, paths, analysis


def test_benchmark_end_to_end_on_the_synthetic_region(tmp_path: Path) -> None:
    from touchgrass.pipeline.benchmark import RESULTS_FILE, run_benchmark

    cfg, paths, analysis = benchmarked_region(tmp_path)
    result = run_benchmark(cfg, paths, tmp_path)
    r = result.results
    steps = {s["id"]: s for s in r["staircase"]}
    tg_share = analysis.record["summary"]["share_within_minutes"]["10"]["network"]
    assert steps["E0"]["share"] == pytest.approx(tg_share, abs=1e-4)  # same engine, same answer
    assert steps["E4"]["share"] == 1.0  # every block point is inside the service area
    assert steps["E5"]["share"] == pytest.approx(0.9)
    d = r["decomposition"]
    assert d["total"] == pytest.approx(steps["E3"]["share"] - steps["E0"]["share"])
    assert sum(d["shapley"].values()) == pytest.approx(d["total"])
    assert len(d["orders"]) == 6
    # The committed results file holds statistics only: no coordinates anywhere.
    text = (tmp_path / "results" / cfg.region_id / RESULTS_FILE).read_text()
    assert "coordinates" not in text and "geometry" not in text
    flags = pd.read_parquet(paths.processed / "parkserve" / "block_agreement.parquet")
    assert list(flags.columns) == ["geoid20", "pop20", "touchgrass_within", "parkserve_within"]
