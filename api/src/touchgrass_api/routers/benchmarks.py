"""Comparisons with external models (Stage 12): figures only, never their geometry."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response

from touchgrass_api.db import SCHEMA
from touchgrass_api.deps import Db, Region, cache_headers, is_fresh, not_modified
from touchgrass_api.models import ParkServeComparison

router = APIRouter(prefix="/api/v1/regions/{region_id}/benchmarks", tags=["benchmarks"])


@router.get("/parkserve", response_model=ParkServeComparison)
def parkserve(
    region: Region, conn: Db, request: Request, response: Response
) -> ParkServeComparison | Response:
    """How our share compares with the Trust for Public Land's ParkServe®, and why."""
    max_age = request.app.state.settings.cache_max_age_s
    if is_fresh(request, region):
        return not_modified(region, max_age)
    row = conn.execute(
        f"""SELECT run_id, summary FROM {SCHEMA}.benchmarks
            WHERE region_id = %s AND benchmark = 'parkserve'""",
        (region.region_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(404, f"no ParkServe comparison for {region.region_id!r}")
    s = row["summary"]
    steps = {step["id"]: step for step in s["staircase"]}
    inv = s["inventory"]
    cache_headers(response, region, max_age)
    return ParkServeComparison(
        region_id=region.region_id,
        run_id=row["run_id"],
        current=row["run_id"] == region.run_id,
        generated_at=s["generated_at"],
        attribution=s["benchmark"]["attribution"],
        citation=s["benchmark"]["citation"],
        license=s["benchmark"]["license"],
        published=s["benchmark"]["published"],
        touchgrass_share=steps["E0"]["share"],
        parkserve_share=s["place"]["share"],
        staircase=s["staircase"],
        decomposition={
            k: s["decomposition"][k] for k in ("start", "end", "total", "shapley", "spread")
        },
        agreement={k: s["agreement"][k] for k in ("population", "agreement", "kappa")},
        areas=s["areas"],
        inventory={
            "precision": inv["area"]["precision"],
            "recall": inv["area"]["recall"],
            "largest_differences": inv["largest_differences"],
        },
    )
