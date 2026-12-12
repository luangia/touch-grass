"""Stage 12: compare TouchGrass with the Trust for Public Land's ParkServe (D-016, D-027).

Used under TPL's written consent (D-016 amendment 1): one city only, comparison statistics
and maps with attribution, no redistribution. So ParkServe data only ever lands in
``data/`` (git-ignored); the committed output, ``results/<region>/parkserve_comparison.json``,
holds derived statistics only, and the block flags loaded into the database are ours.

Steps (``touchgrass benchmark parkserve <region>``):

1. Verify the manually downloaded file against its pinned SHA-256.
2. Read the region's part of the national geodatabase (bounding-box read, so GDAL's spatial
   index skips the rest of the country): the place statistics row, open-access parks and
   their service areas, clipped to the analysis buffer.
3. Experiments: TouchGrass with each combination of ParkServe's park list, its 200 ft
   access-point rule and its half-mile distance switched on (8 shares from 4 routing
   runs), then counting our blocks inside ParkServe's own service areas (E4), then
   ParkServe's published figure from its own layer (E5).
4. Agreement between TouchGrass and ParkServe per block and per area; park inventory
   agreement; the blocks where they disagree most, for field checks.
"""

from __future__ import annotations

import itertools
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
import shapely

from touchgrass.config import RegionConfig
from touchgrass.config.models import ParkServeBenchmark
from touchgrass.core import benchmark as bm
from touchgrass.core.access import buffer_crossing_points, park_access_points
from touchgrass.core.compare import area_agreement, discrepancy_pieces, feature_coverage
from touchgrass.core.crs import STORAGE_EPSG
from touchgrass.core.routing import block_distances, build_routing_graph, nearest_access
from touchgrass.paths import RegionPaths
from touchgrass.pipeline import sources as src
from touchgrass.pipeline.analyze import code_version, latest_run_id
from touchgrass.pipeline.network import NETWORK_FILES, load_network_outputs, water_union
from touchgrass.pipeline.process import MissingDataError, _require
from touchgrass.sources import osm
from touchgrass.sources.http import Manifest, manifest_path, now_utc, sha256_file

SOURCE_ID = "parkserve"
OUT_DIR = "parkserve"  # under data/processed/<region>/
RESULTS_FILE = "parkserve_comparison.json"
KNOBS = ["parks", "access", "distance"]  # the swappable ParkServe ingredients, in order
REVIEW_LIMIT = 25


class ChecksumError(ValueError):
    """The ParkServe file on disk is not the one pinned in config."""


@dataclass
class ParkServeData:
    place: dict[str, Any]
    parks: gpd.GeoDataFrame  # open-access parks in the analysis buffer, analysis CRS
    service_areas: gpd.GeoDataFrame  # their service areas, analysis CRS


@dataclass
class BenchmarkResult:
    results: dict[str, Any]
    results_path: Path
    review_path: Path


def _config(cfg: RegionConfig) -> ParkServeBenchmark:
    ps = cfg.benchmarks.parkserve if cfg.benchmarks else None
    if ps is None:
        raise MissingDataError(f"{cfg.region_id}: no 'benchmarks.parkserve' section in config")
    return ps


# ----------------------------------------------------------------------------- source


def verify_file(ps: ParkServeBenchmark, paths: RegionPaths) -> tuple[Path, Manifest]:
    """The manual download, checked against the pinned checksum; writes a manifest once."""
    path = paths.raw_source(SOURCE_ID) / ps.file
    if not path.is_file():
        raise MissingDataError(
            f"ParkServe file not found: {path}\n"
            f"Download it in a browser from {ps.download_url} (TPL's page refuses scripts), "
            f"save it as {path.name} in {path.parent}, and run this again."
        )
    mpath = manifest_path(path)
    if mpath.is_file():
        manifest = Manifest.read(mpath)
        same = manifest.stored_sha256 == ps.sha256 and manifest.stored_bytes == path.stat().st_size
        if same and sha256_file(path) == ps.sha256:
            return path, manifest
    digest = sha256_file(path)
    if digest != ps.sha256:
        raise ChecksumError(
            f"{path.name}: SHA-256 {digest} is not the pinned {ps.sha256}. A different "
            "release? Check it, then update benchmarks.parkserve.sha256 deliberately."
        )
    manifest = Manifest(
        source_id=SOURCE_ID,
        url=ps.download_url,
        retrieved_at=now_utc(),
        stored_file=path.name,
        stored_bytes=path.stat().st_size,
        stored_sha256=digest,
        attribution=ps.attribution,
        extra={"manual_download": True, "license": ps.license.name},
    )
    manifest.write(mpath)
    return path, manifest


def _gdb(path: Path, ps: ParkServeBenchmark) -> str:
    return f"/vsizip/{path}/{ps.layers.gdb}"


def read_parkserve(
    path: Path, ps: ParkServeBenchmark, analysis_buffer: shapely.Geometry, epsg: int
) -> ParkServeData:
    """The city's place row, open-access parks in the buffer, and their service areas."""
    gdb = _gdb(path, ps)
    lay = ps.layers
    places = pyogrio.read_dataframe(
        gdb, layer=lay.places, where=f"{lay.place_id_field} = '{ps.place_geoid}'"
    )
    if len(places) != 1:
        raise MissingDataError(f"ParkServe place {ps.place_geoid}: {len(places)} rows, expected 1")
    row = places.iloc[0]
    layer_crs = places.crs
    buffer_l = gpd.GeoSeries([analysis_buffer], crs=STORAGE_EPSG).to_crs(layer_crs).iloc[0]
    parks = pyogrio.read_dataframe(gdb, layer=lay.parks, bbox=buffer_l.bounds)
    total = len(parks)
    parks = parks[parks[lay.park_access_field] == lay.park_access_open]
    parks = parks[parks.intersects(buffer_l)]
    sa = pyogrio.read_dataframe(gdb, layer=lay.service_areas, bbox=buffer_l.bounds)
    sa = sa[sa[lay.service_area_park_id_field].isin(parks[lay.park_id_field])]

    def tidy(g: gpd.GeoDataFrame, id_field: str) -> gpd.GeoDataFrame:
        geom = shapely.make_valid(np.asarray(g.geometry.values))
        out = gpd.GeoDataFrame(
            {"park_id": "ps:" + g[id_field].astype(str).to_numpy()},
            geometry=geom,
            crs=g.crs,
        ).to_crs(epsg)
        return out.dissolve("park_id", as_index=False).sort_values("park_id", ignore_index=True)

    parks_out = tidy(parks, lay.park_id_field)
    names = dict(
        zip(
            "ps:" + parks[lay.park_id_field].astype(str),
            parks[lay.park_name_field].astype(str),
            strict=True,
        )
    )
    parks_out.insert(1, "name", parks_out["park_id"].map(names))
    place: dict[str, Any] = {
        "geoid": ps.place_geoid,
        "name": str(row.get("NAME", "")),
        "population": int(row[lay.place_population_field]),
        "served": float(row[lay.place_served_field]),
        "parks_read_in_bbox": total,
        "open_parks_in_buffer": len(parks_out),
        "service_areas": len(sa),
    }
    place["share"] = place["served"] / place["population"]
    return ParkServeData(place, parks_out, tidy(sa, lay.service_area_park_id_field))


def osm_entrances_and_water(
    cfg: RegionConfig, paths: RegionPaths, buffer: shapely.Geometry, cache: Path
) -> tuple[gpd.GeoDataFrame, shapely.Geometry | None]:
    """OSM entrances and water, needed to apply TouchGrass's own access rule to ParkServe's
    parks (experiment E1). The network stage doesn't keep them, so they are extracted once
    here and cached next to the benchmark outputs."""
    assert cfg.network is not None
    net = cfg.network
    ent_path, water_path = cache / "osm_entrances.parquet", cache / "osm_water.parquet"
    if not (ent_path.is_file() and water_path.is_file()):
        raw = src.osm_source(cfg, paths)
        assert raw is not None
        pbf = _require(raw)
        water_gdf, _ = osm.extract_areas(
            pbf, {k: set(v) for k, v in net.water_tags.items()}, buffer, keep="intersects"
        )
        xml = cache / "walk.tmp.osm"
        try:
            extract = osm.extract_walk_ways(
                pbf, buffer.bounds, net.walk_filter, net.entrance_tags, xml
            )
        finally:
            xml.unlink(missing_ok=True)
        assert extract.entrances is not None
        extract.entrances.to_parquet(ent_path)
        water_gdf[["geometry"]].to_parquet(water_path)
    entrances = gpd.read_parquet(ent_path)
    water = water_union(gpd.read_parquet(water_path), cfg.analysis_crs)
    return entrances, water


# ----------------------------------------------------------------------------- experiments


def _distances(edges: pd.DataFrame, origins: pd.DataFrame, access: gpd.GeoDataFrame) -> np.ndarray:
    acc = pd.DataFrame(access.drop(columns="geometry"))
    graph = build_routing_graph(edges, acc)
    node_dist, node_access = nearest_access(graph)
    d = block_distances(origins, acc, node_dist, node_access)
    return np.asarray(d["network_m"], dtype=float)


def run_benchmark(
    cfg: RegionConfig,
    paths: RegionPaths,
    repo: Path,
    *,
    progress: Callable[[str], None] = lambda _m: None,
) -> BenchmarkResult:
    ps = _config(cfg)
    assert cfg.network is not None and cfg.parks is not None
    epsg = cfg.analysis_crs
    proc = paths.processed
    cache = proc / OUT_DIR
    cache.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()

    progress("checking the ParkServe file against its pinned checksum")
    ps_path, manifest = verify_file(ps, paths)

    network = load_network_outputs(proc)
    run_id = latest_run_id(proc)
    if network is None or run_id is None:
        raise MissingDataError("run `touchgrass network` and `touchgrass analyze` first")
    sb = gpd.read_parquet(proc / "study_boundary.parquet").set_index("kind")
    buffer = sb.geometry["analysis_buffer"]
    boundary = sb.geometry["boundary"]

    progress("reading the region's part of the national ParkServe geodatabase")
    data = read_parkserve(ps_path, ps, buffer, epsg)
    data.parks.to_crs(STORAGE_EPSG).to_parquet(cache / "parks.parquet")  # data/ only
    data.service_areas.to_crs(STORAGE_EPSG).to_parquet(cache / "service_areas.parquet")

    progress("OSM entrances and water (cached after the first run)")
    entrances, water = osm_entrances_and_water(cfg, paths, buffer, cache)

    edges_g = network["network_edges"].to_crs(epsg)
    main_edges = edges_g[edges_g["component"] == 0].reset_index(drop=True)
    edges = pd.DataFrame(network["network_edges"].drop(columns="geometry"))
    origins = pd.DataFrame(network["block_origins"].drop(columns="geometry"))
    pop = origins["pop20"].to_numpy()
    blocks = gpd.read_parquet(proc / "blocks.parquet").set_index("geoid20")
    points = gpd.GeoSeries(
        gpd.points_from_xy(
            blocks.loc[origins["geoid20"], "rep_lon"], blocks.loc[origins["geoid20"], "rep_lat"]
        ),
        crs=STORAGE_EPSG,
    ).to_crs(epsg)
    our_parks = gpd.read_parquet(proc / "parks.parquet").to_crs(epsg)

    park_sets = {False: our_parks, True: data.parks}
    dist: dict[tuple[bool, bool], np.ndarray] = {}
    access_counts: dict[str, int] = {}
    for their_parks in (False, True):
        for their_rule in (False, True):
            label = f"{'parkserve' if their_parks else 'touchgrass'} parks, " + (
                "200 ft rule" if their_rule else "touchgrass rule"
            )
            progress(f"routing: {label}")
            parks = park_sets[their_parks]
            if their_rule:
                access = buffer_crossing_points(parks, main_edges, ps.access_buffer_m)
            elif not their_parks:
                access = network["park_access_points"].to_crs(epsg)  # exactly E0's points
            else:
                access = park_access_points(
                    parks,
                    main_edges,
                    entrances.to_crs(epsg),
                    tolerance=cfg.network.access_tolerance_m,
                    exclude_access=cfg.network.entrance_exclude_access,
                    water=water,
                    max_gap=cfg.network.max_park_gap_m,
                ).points
            access_counts[label] = len(access)
            d = _distances(edges, origins, access)
            if their_rule:  # "Service areas always include the area of the park itself"
                d = np.where(bm.points_within(points, parks.geometry), 0.0, d)
            dist[(their_parks, their_rule)] = np.nan_to_num(d, nan=np.inf)

    ours_m = cfg.analysis.threshold_distances_m[
        cfg.metrics.underserved_minutes if cfg.metrics else 10
    ]
    share: dict[frozenset[str], float] = {}
    within: dict[frozenset[str], np.ndarray] = {}
    for s in bm.subsets(KNOBS):
        limit = ps.half_mile_m if "distance" in s else ours_m
        mask = dist[("parks" in s, "access" in s)] <= limit
        within[s], share[s] = mask, bm.weighted_share(pop, mask)
    decomposition = bm.decompose(KNOBS, share)

    progress("counting our blocks inside ParkServe's service areas (E4)")
    in_sa = bm.points_within(points, data.service_areas.geometry)
    e4 = bm.weighted_share(pop, in_sa)
    e0_mask = within[frozenset()]
    e3 = share[frozenset(KNOBS)]
    e5 = data.place["share"]
    staircase = [
        {"id": "E0", "label": "TouchGrass", "share": share[frozenset()]},
        {"id": "E1", "label": "+ ParkServe parks", "share": share[frozenset({"parks"})]},
        {
            "id": "E2",
            "label": "+ 200 ft access rule",
            "share": share[frozenset({"parks", "access"})],
        },
        {"id": "E3", "label": "+ half mile (805 m)", "share": e3},
        {"id": "E4", "label": "ParkServe service areas, our 2020 populations", "share": e4},
        {"id": "E5", "label": "ParkServe (its own population and place boundary)", "share": e5},
    ]
    for prev, cur in itertools.pairwise(staircase):
        cur["delta"] = cur["share"] - prev["share"]

    progress("agreement by block and area; park inventory")
    agree = bm.agreement(pop, e0_mask, in_sa)
    areas = _area_agreement(proc, origins["geoid20"].to_numpy(), pop, e0_mask, in_sa)
    inventory = _inventory(our_parks, data.parks, boundary, epsg, cache)
    review = _review(origins, pop, e0_mask, in_sa, dist[(False, False)], points, data, epsg)
    review_path = cache / "parkserve_review.geojson"
    review.to_file(review_path, driver="GeoJSON")

    flags = pd.DataFrame(
        {
            "geoid20": origins["geoid20"].to_numpy(),
            "pop20": pop,
            "touchgrass_within": e0_mask,
            "parkserve_within": in_sa,
        }
    ).sort_values("geoid20", ignore_index=True)
    flags.to_parquet(cache / "block_agreement.parquet", index=False)

    results = {
        "region_id": cfg.region_id,
        "generated_at": now_utc(),
        "benchmark": {
            "name": "ParkServe",
            "attribution": ps.attribution,
            "citation": ps.citation,
            "license": ps.license.name,
            "published": ps.published.model_dump(),
        },
        "inputs": {
            "parkserve_file": {"name": manifest.stored_file, "sha256": manifest.stored_sha256},
            "touchgrass_run_id": run_id,
            **{
                n: sha256_file(proc / f)
                for n, f in {**NETWORK_FILES, "parks": "parks.parquet"}.items()
                if n != "network_nodes"
            },
        },
        "code": code_version(repo),
        "params": {
            "touchgrass_m": ours_m,
            "parkserve_m": ps.half_mile_m,
            "access_buffer_m": ps.access_buffer_m,
            "knobs": KNOBS,
        },
        "place": data.place,
        "staircase": staircase,
        "decomposition": _jsonable_decomposition(decomposition),
        "access_points": access_counts,
        "agreement": agree,
        "areas": areas,
        "inventory": inventory,
        "population": int(pop.sum()),
        "seconds": round(time.perf_counter() - t0, 1),
    }
    out = repo / "results" / cfg.region_id / RESULTS_FILE
    out.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(_round(results), indent=2, sort_keys=False) + "\n"
    out.write_text(text, "utf-8")
    (cache / RESULTS_FILE).write_text(text, "utf-8")  # the copy `touchgrass load` reads
    return BenchmarkResult(results, out, review_path)


# ----------------------------------------------------------------------------- summaries


def _area_agreement(
    proc: Path, geoids: np.ndarray, pop: np.ndarray, ours: np.ndarray, theirs: np.ndarray
) -> list[dict[str, Any]]:
    member = pd.read_parquet(proc / "area_membership.parquet")
    names = gpd.read_parquet(proc / "analysis_areas.parquet").set_index("area_id")["name"]
    blocks = pd.DataFrame({"geoid20": geoids, "pop": pop, "ours": ours, "theirs": theirs})
    j = member.merge(blocks, on="geoid20", how="inner")
    rows = []
    for (area_id, area_type), g in j.groupby(["area_id", "area_type"], sort=True):
        p = g["pop"].to_numpy()
        if p.sum() == 0:
            continue
        o, t = g["ours"].to_numpy(), g["theirs"].to_numpy()
        rows.append(
            {
                "area_id": area_id,
                "area_type": area_type,
                "name": str(names.get(area_id, area_id)),
                "population": int(p.sum()),
                "touchgrass": bm.weighted_share(p, o),
                "parkserve": bm.weighted_share(p, t),
                "parkserve_only": int(p[t & ~o].sum()),
                "touchgrass_only": int(p[o & ~t].sum()),
            }
        )
    return rows


def _inventory(
    ours: gpd.GeoDataFrame,
    theirs: gpd.GeoDataFrame,
    boundary: shapely.Geometry,
    epsg: int,
    cache: Path,
) -> dict[str, Any]:
    """Park area agreement inside the city, ParkServe as A and TouchGrass as B (Stage 3 tools)."""
    ps = theirs.to_crs(STORAGE_EPSG)
    tg = ours.to_crs(STORAGE_EPSG)
    a = shapely.intersection(ps.union_all(), boundary)
    b = shapely.intersection(tg.union_all(), boundary)
    pieces = discrepancy_pieces(a, b, epsg)  # sorted by direction, then area (largest first)
    pieces.to_file(cache / "parkserve_inventory_pieces.geojson", driver="GeoJSON")
    largest = []
    for direction, frame in pieces.groupby("direction", sort=True):
        source = ps if direction == "a_only" else tg
        for geom, area in zip(frame.geometry[:8], frame["area_m2"][:8], strict=False):
            hit = source[source.intersects(geom.representative_point())]
            largest.append(
                {
                    "direction": "parkserve_only" if direction == "a_only" else "touchgrass_only",
                    "area_ha": area / 1e4,
                    "name": str(hit["name"].iloc[0]) if len(hit) else None,
                }
            )
    return {
        "area": area_agreement(a, b, epsg),
        "parkserve_parks_covered_by_touchgrass": feature_coverage(
            ps[ps.intersects(boundary)], b, epsg
        ),
        "touchgrass_parks_covered_by_parkserve": feature_coverage(
            tg[tg.intersects(boundary)], a, epsg
        ),
        "largest_differences": largest,
    }


def _review(
    origins: pd.DataFrame,
    pop: np.ndarray,
    ours: np.ndarray,
    theirs: np.ndarray,
    our_m: np.ndarray,
    points: gpd.GeoSeries,
    data: ParkServeData,
    epsg: int,
) -> gpd.GeoDataFrame:
    """The most-populated disagreeing blocks, with what each side says (local file only)."""
    kind = np.where(
        theirs & ~ours, "parkserve_only", np.where(ours & ~theirs, "touchgrass_only", "")
    )
    idx = np.flatnonzero(kind != "")
    idx = idx[np.argsort(-pop[idx], kind="stable")]
    sa = data.service_areas
    rows = []
    for direction in ("parkserve_only", "touchgrass_only"):
        for i in [j for j in idx if kind[j] == direction][:REVIEW_LIMIT]:
            pt = points.iloc[i]
            hits = sa[sa.intersects(pt)]["park_id"].tolist()
            rows.append(
                {
                    "geoid20": origins["geoid20"].iat[i],
                    "pop20": int(pop[i]),
                    "direction": direction,
                    "touchgrass_m": None
                    if not np.isfinite(our_m[i])
                    else round(float(our_m[i]), 1),
                    "parkserve_parks": ";".join(
                        data.parks.set_index("park_id").loc[hits, "name"].astype(str)
                    )
                    if hits
                    else None,
                    "geometry": pt,
                }
            )
    cols = ["geoid20", "pop20", "direction", "touchgrass_m", "parkserve_parks", "geometry"]
    frame = pd.DataFrame(rows, columns=cols)
    return gpd.GeoDataFrame(frame, geometry="geometry", crs=epsg).to_crs(STORAGE_EPSG)


def _jsonable_decomposition(d: dict[str, Any]) -> dict[str, Any]:
    return {
        "start": d["start"],
        "end": d["end"],
        "total": d["total"],
        "shapley": d["shapley"],
        "spread": d["spread"],
        "orders": d["orders"],
    }


def _round(obj: Any) -> Any:
    if isinstance(obj, float):
        return round(obj, 5)
    if isinstance(obj, np.floating):
        return round(float(obj), 5)
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, dict):
        return {str(k): _round(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_round(v) for v in obj]
    return obj


def load_outputs(processed: Path) -> tuple[dict[str, Any], pd.DataFrame] | None:
    """The last benchmark's summary and per-block flags, or None if it was never run."""
    cache = processed / OUT_DIR
    summary, flags = cache / RESULTS_FILE, cache / "block_agreement.parquet"
    if not (summary.is_file() and flags.is_file()):
        return None
    return json.loads(summary.read_text("utf-8")), pd.read_parquet(flags)
