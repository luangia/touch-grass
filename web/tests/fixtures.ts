/** Synthetic API responses (no real places: see tests/guard.test.ts). */

import type {
  AreaMetrics,
  Methodology,
  ParkServeComparison,
  RegionDetail,
  RegionSummary,
} from "../src/api/client";
import type { AreaCollection, AreaFeature } from "../src/api/geojson";

export const SUMMARY: RegionSummary = {
  region_id: "testville-zz",
  name: "Testville",
  bbox: { west: -1, south: 1, east: 1, north: 2 },
  center: [0, 1.5],
  latest_run_id: "abc123",
};

export const REGION: RegionDetail = {
  ...SUMMARY,
  analysis_crs: 32631,
  walk_speed_kmh: 4.8,
  thresholds: [
    { minutes: 5, meters: 400 },
    { minutes: 10, meters: 800 },
    { minutes: 15, meters: 1200 },
  ],
  underserved_minutes: 10,
  area_types: [
    { area_type: "district", areas: 2 },
    { area_type: "neighborhood", areas: 3 },
  ],
  acs_vintage: "2020-2024",
  osm_snapshot: "000000",
  metrics_available: true,
};

const square = (x: number): AreaFeature["geometry"] => ({
  type: "Polygon",
  coordinates: [
    [
      [x, 1],
      [x + 0.5, 1],
      [x + 0.5, 1.5],
      [x, 1.5],
      [x, 1],
    ],
  ],
});

export function feature(id: string, name: string, pct: number, ranked = true): AreaFeature {
  return {
    type: "Feature",
    id,
    geometry: square(id.length % 3),
    properties: {
      area_id: id,
      area_type: "neighborhood",
      name,
      pop_total: ranked ? 2000 : 300,
      pop_within: Math.round((ranked ? 2000 : 300) * pct),
      pct_within: pct,
      pct_within_straight: Math.min(1, pct + 0.2),
      underserved_pop: 100,
      underserved_share: 1 - pct,
      median_walk_m: 500,
      priority_score: 50,
      ranked,
      reachable_park_ha_median: 3,
    },
  };
}

export const AREAS: AreaCollection = {
  type: "FeatureCollection",
  region_id: "testville-zz",
  run_id: "abc123",
  area_type: "neighborhood",
  threshold_min: 10,
  features: [
    feature("neighborhood:1", "OAK HOLLOW", 0.62),
    feature("neighborhood:2", "Riverbend", 0.97),
    feature("neighborhood:3", "TINY CORNER", 0.1, false),
  ],
};

export function metrics(overrides: Partial<AreaMetrics> = {}): AreaMetrics {
  return {
    area_id: "neighborhood:1",
    area_type: "neighborhood",
    name: "OAK HOLLOW",
    pop_total: 2000,
    blocks: 20,
    underserved_pop: 760,
    underserved_share: 0.38,
    unreachable_pop: 0,
    median_walk_m: 640,
    priority_score: 400,
    ranked: true,
    reachable_park_ha_median: 2.5,
    reachable_park_ha_mean: 4,
    park_m2_inside: 1000,
    park_m2_inside_per_resident: 0.5,
    block_share_within: 0.6,
    land_share_within: 0.5,
    thresholds: [
      {
        threshold_min: 5,
        threshold_m: 400,
        pop_within: 400,
        pct_within: 0.2,
        pop_within_straight: 1000,
        pct_within_straight: 0.5,
      },
      {
        threshold_min: 10,
        threshold_m: 800,
        pop_within: 1240,
        pct_within: 0.62,
        pop_within_straight: 1800,
        pct_within_straight: 0.9,
      },
      {
        threshold_min: 15,
        threshold_m: 1200,
        pop_within: 1900,
        pct_within: 0.95,
        pop_within_straight: 2000,
        pct_within_straight: 1,
      },
    ],
    context: [],
    ...overrides,
  };
}

export const METHODOLOGY: Methodology = {
  region_id: "testville-zz",
  run_id: "abc123",
  walk_speed_kmh: 4.8,
  thresholds: REGION.thresholds,
  underserved_minutes: 10,
  analysis: {},
  metrics: { metrics: { min_residents_for_ranking: 1000 } },
  sources: [
    {
      source_id: "x",
      url: "https://example.org",
      vintage: null,
      retrieved_at: "2026-01-01T00:00:00Z",
      attribution: "Example Agency",
      license_name: "Example Open Licence",
      license_url: "https://example.org/licence",
    },
  ],
  resident_comparison: {
    threshold_min: 10,
    assumption: "Spread evenly.",
    indicators: [
      {
        indicator: "poc",
        label: "People of color",
        within: { residents: 1500, estimate: 0.3, moe: 0.02, reliability: "high" },
        beyond: { residents: 500, estimate: 0.4, moe: 0.03, reliability: "medium" },
        difference: 0.1,
        difference_moe: 0.036,
        clear: true,
      },
      {
        indicator: "car_free",
        label: "Households with no vehicle",
        within: { residents: 1500, estimate: 0.1, moe: 0.02, reliability: "medium" },
        beyond: { residents: 500, estimate: 0.11, moe: 0.03, reliability: "low" },
        difference: 0.01,
        difference_moe: 0.036,
        clear: false,
      },
    ],
  },
  caveats: [
    { id: "walk_network", title: "Distances are walking routes.", text: "On mapped paths." },
  ],
};

/** A synthetic ParkServe comparison (Stage 12): invented figures, no real ParkServe data. */
export const PARKSERVE: ParkServeComparison = {
  region_id: "testville-zz",
  run_id: "abc123",
  current: true,
  generated_at: "2026-01-01T00:00:00Z",
  attribution: "Synthetic benchmark",
  citation: "Synthetic citation",
  license: "test",
  published: { share: 0.9, source: "Synthetic Index", url: "https://example.org" },
  touchgrass_share: 0.8,
  parkserve_share: 0.9,
  staircase: [
    { id: "E0", label: "TouchGrass", share: 0.8 },
    { id: "E1", label: "+ ParkServe parks", share: 0.83, delta: 0.03 },
    { id: "E2", label: "+ 200 ft access rule", share: 0.88, delta: 0.05 },
    { id: "E3", label: "+ half mile", share: 0.89, delta: 0.01 },
    { id: "E4", label: "ParkServe service areas", share: 0.87, delta: -0.02 },
    { id: "E5", label: "ParkServe", share: 0.9, delta: 0.03 },
  ],
  decomposition: {
    start: 0.8,
    end: 0.89,
    total: 0.09,
    shapley: { parks: 0.03, access: 0.05, distance: 0.01 },
    spread: {
      parks: { min: 0.02, max: 0.04 },
      access: { min: 0.04, max: 0.06 },
      distance: { min: 0.0, max: 0.02 },
    },
  },
  agreement: {
    population: { both: 700, ours_only: 100, theirs_only: 200, neither: 0 },
    agreement: 0.7,
    kappa: 0.45,
  },
  areas: [
    {
      area_id: "neighborhood:a",
      area_type: "neighborhood",
      name: "NORTH END",
      population: 1200,
      touchgrass: 0.5,
      parkserve: 0.9,
      touchgrass_only: 0,
      parkserve_only: 480,
    },
    {
      area_id: "neighborhood:b",
      area_type: "neighborhood",
      name: "South End",
      population: 800,
      touchgrass: 0.95,
      parkserve: 0.9,
      touchgrass_only: 40,
      parkserve_only: 0,
    },
  ],
  inventory: {
    precision: 0.9,
    recall: 0.85,
    largest_differences: [
      { direction: "parkserve_only", area_ha: 30, name: "Links Course" },
      { direction: "parkserve_only", area_ha: 20, name: "Links Course" },
      { direction: "touchgrass_only", area_ha: 25, name: "Wet Meadow" },
      { direction: "touchgrass_only", area_ha: 2, name: null },
    ],
  },
};
