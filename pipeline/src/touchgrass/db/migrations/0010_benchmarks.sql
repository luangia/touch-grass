-- 0010: comparisons with external models (Stage 12, D-027).
--
-- Only derived figures and per-block yes/no answers live here: the external model's own
-- geometry (ParkServe parks and service areas) never enters the database (D-016 amendment 1).
-- Rows are tied to the analysis run they were computed against; they are replaced on reload.

CREATE TABLE touchgrass.benchmarks (
    region_id     text NOT NULL REFERENCES touchgrass.regions ON DELETE CASCADE,
    benchmark     text NOT NULL CHECK (benchmark ~ '^[a-z0-9_]+$'),
    run_id        text NOT NULL,
    generated_at  timestamptz NOT NULL,
    attribution   text NOT NULL CHECK (attribution <> ''),
    summary       jsonb NOT NULL,
    PRIMARY KEY (region_id, benchmark),
    FOREIGN KEY (region_id, run_id) REFERENCES touchgrass.analysis_runs ON DELETE CASCADE
);
COMMENT ON TABLE touchgrass.benchmarks IS
    'One external comparison per region: the committed results/<region>/<benchmark>_comparison.json.';

CREATE TABLE touchgrass.block_benchmark_flags (
    region_id     text NOT NULL,
    benchmark     text NOT NULL,
    geoid20       text NOT NULL CHECK (geoid20 ~ '^[0-9]{15}$'),
    ours_within   boolean NOT NULL,
    theirs_within boolean NOT NULL,
    PRIMARY KEY (region_id, benchmark, geoid20),
    FOREIGN KEY (region_id, benchmark) REFERENCES touchgrass.benchmarks ON DELETE CASCADE,
    FOREIGN KEY (region_id, geoid20) REFERENCES touchgrass.census_blocks ON DELETE CASCADE
);
COMMENT ON COLUMN touchgrass.block_benchmark_flags.theirs_within IS
    'Whether the block''s population point lies inside the external model''s service area.';
