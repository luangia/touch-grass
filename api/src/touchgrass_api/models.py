"""Response models: the API's contract with the map (validated on the way out).

GeoJSON and vector tiles are built in SQL and returned as raw bytes; everything else goes
through these models.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BBox(_Model):
    west: float
    south: float
    east: float
    north: float


class RegionSummary(_Model):
    region_id: str
    name: str
    bbox: BBox = Field(description="Study boundary extent, WGS 84 degrees")
    center: tuple[float, float] = Field(description="(longitude, latitude) of the bbox center")
    latest_run_id: str | None


class Threshold(_Model):
    minutes: int
    meters: float


class AreaType(_Model):
    area_type: str
    areas: int


class RegionDetail(RegionSummary):
    analysis_crs: int
    walk_speed_kmh: float
    thresholds: list[Threshold]
    underserved_minutes: int
    area_types: list[AreaType]
    acs_vintage: str | None
    osm_snapshot: str | None
    metrics_available: bool


class ThresholdShare(_Model):
    threshold_min: int
    threshold_m: float
    pop_within: int
    pct_within: float
    pop_within_straight: int | None = Field(description="As the crow flies (a floor on the walk)")
    pct_within_straight: float | None


class ContextValue(_Model):
    indicator: str
    kind: Literal["count", "share"]
    estimate: float | None = Field(description="A fraction in [0, 1] for kind = share")
    moe: float | None = Field(description="90% margin of error")
    cv: float | None
    reliability: Literal["high", "medium", "low"]
    numerator: float | None
    denominator: float | None
    acs_vintage: str


class AreaMetrics(_Model):
    area_id: str
    area_type: str
    name: str
    pop_total: int
    blocks: int
    underserved_pop: int
    underserved_share: float
    unreachable_pop: int
    median_walk_m: float | None = Field(description="Population-weighted median walk")
    priority_score: float | None = Field(
        description="Underserved residents per km² of populated-block land (D-011)"
    )
    ranked: bool = Field(description="Large enough for share and priority rankings (D-022)")
    reachable_park_ha_median: float
    reachable_park_ha_mean: float
    park_m2_inside: float
    park_m2_inside_per_resident: float
    block_share_within: float
    land_share_within: float | None
    thresholds: list[ThresholdShare]
    context: list[ContextValue]


class AreaMetricsResponse(_Model):
    region_id: str
    run_id: str
    area: AreaMetrics


class Comparison(_Model):
    region_id: str
    run_id: str
    threshold_min: int
    areas: list[AreaMetrics]


class RankingEntry(_Model):
    rank: int
    area_id: str
    name: str
    value: float
    pop_total: int
    underserved_pop: int
    pct_within: float


class Ranking(_Model):
    region_id: str
    run_id: str
    area_type: str
    metric: str
    threshold_min: int
    order: Literal["asc", "desc"]
    min_residents: int | None = Field(description="Floor applied to this ranking, if any")
    entries: list[RankingEntry]


class Source(_Model):
    source_id: str
    url: str
    vintage: str | None
    retrieved_at: str
    attribution: str
    license_name: str
    license_url: str | None


class SideValue(_Model):
    residents: int
    estimate: float
    moe: float
    reliability: Literal["high", "medium", "low"]


class ResidentComparisonItem(_Model):
    indicator: str
    label: str
    within: SideValue
    beyond: SideValue
    difference: float = Field(description="beyond - within, as a fraction")
    difference_moe: float
    clear: bool = Field(description="False when |difference| <= its margin of error")


class ResidentComparison(_Model):
    threshold_min: int
    assumption: str
    indicators: list[ResidentComparisonItem]


class Caveat(_Model):
    id: str
    title: str
    text: str


class Methodology(_Model):
    region_id: str
    run_id: str | None
    walk_speed_kmh: float
    thresholds: list[Threshold]
    underserved_minutes: int
    analysis: dict[str, object] = Field(description="Parameters of the latest analysis run")
    metrics: dict[str, object] | None = Field(description="Parameters of its area metrics")
    sources: list[Source]
    caveats: list[Caveat]
    resident_comparison: ResidentComparison | None = Field(
        description="Residents beyond vs within the underserved walk: who lives where, not why"
    )


class PublishedFigure(_Model):
    share: float
    source: str
    url: str


class BenchmarkStep(_Model):
    id: str
    label: str
    share: float = Field(ge=0, le=1)
    delta: float | None = None


class KnobRange(_Model):
    min: float
    max: float


class Decomposition(_Model):
    start: float
    end: float
    total: float
    shapley: dict[str, float] = Field(description="Average step over every order of the knobs")
    spread: dict[str, KnobRange] = Field(description="Smallest and largest step over the orders")


class AgreementCells(_Model):
    both: float
    ours_only: float
    theirs_only: float
    neither: float


class Agreement(_Model):
    population: AgreementCells
    agreement: float = Field(description="Share of residents both methods classify alike")
    kappa: float = Field(description="Cohen's kappa: agreement beyond chance")


class AreaAgreement(_Model):
    area_id: str
    area_type: str
    name: str
    population: int
    touchgrass: float
    parkserve: float
    touchgrass_only: int
    parkserve_only: int


class ParkDifference(_Model):
    direction: Literal["parkserve_only", "touchgrass_only"]
    area_ha: float
    name: str | None


class Inventory(_Model):
    precision: float = Field(description="Share of our park area that ParkServe also maps")
    recall: float = Field(description="Share of ParkServe's park area that we also map")
    largest_differences: list[ParkDifference]


class ParkServeComparison(_Model):
    """Derived statistics only: no ParkServe geometry is ever served (D-016 amendment 1)."""

    region_id: str
    run_id: str = Field(description="The TouchGrass analysis run it was computed against")
    current: bool = Field(description="Whether that run is the latest one")
    generated_at: str
    attribution: str
    citation: str
    license: str
    published: PublishedFigure
    touchgrass_share: float
    parkserve_share: float
    staircase: list[BenchmarkStep]
    decomposition: Decomposition
    agreement: Agreement
    areas: list[AreaAgreement]
    inventory: Inventory


class Health(_Model):
    status: Literal["ok", "unavailable"]
    database: str
    schema_version: int | None
    expected_schema_version: int
