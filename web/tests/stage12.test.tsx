/** Stage 12: the ParkServe comparison on About, the map's agreement view, and its helpers. */

import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AboutPage } from "../src/components/AboutPage";
import { ModeToggle } from "../src/components/Controls";
import {
  kappaLabel,
  largestGaps,
  mergeDifferences,
  points,
} from "../src/components/ParkServeSection";
import { agreementText } from "../src/components/SidePanel";
import {
  AGREEMENT_COLORS,
  agreementColorExpression,
  agreementLegend,
  NO_DATA_COLOR,
} from "../src/map/style";
import { METHODOLOGY, metrics, PARKSERVE, REGION } from "./fixtures";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("comparison helpers", () => {
  it("writes percentage points with a real minus sign", () => {
    expect(points(0.023)).toBe("+2.3 pts");
    expect(points(-0.018)).toBe("−1.8 pts");
  });

  it("names kappa bands", () => {
    expect(kappaLabel(0.52)).toBe("moderate");
    expect(kappaLabel(0.85)).toBe("almost perfect");
    expect(kappaLabel(-0.1)).toBe("less than chance");
  });

  it("merges pieces of one park and keeps unnamed ones apart", () => {
    const merged = mergeDifferences(PARKSERVE.inventory.largest_differences);
    expect(merged.map((p) => [p.name, p.area_ha])).toEqual([
      ["Links Course", 50],
      ["Wet Meadow", 25],
      [null, 2],
    ]);
  });

  it("ranks the largest gaps among areas big enough to rank", () => {
    expect(largestGaps(PARKSERVE.areas, "neighborhood", 0).map((a) => a.area_id)).toEqual([
      "neighborhood:a",
      "neighborhood:b",
    ]);
    expect(largestGaps(PARKSERVE.areas, "neighborhood", 1000)).toHaveLength(1);
  });
});

describe("agreement view", () => {
  it("colors every class, and blocks without a comparison as no data", () => {
    const expr = agreementColorExpression() as unknown[];
    for (const [k, c] of Object.entries(AGREEMENT_COLORS)) {
      expect(expr[expr.indexOf(k) + 1]).toBe(c);
    }
    expect(expr[expr.length - 1]).toBe(NO_DATA_COLOR);
    expect(agreementLegend()).toHaveLength(4);
  });

  it("explains a block's class in words", () => {
    expect(agreementText("parkserve_only", 10)).toMatch(/Only ParkServe/);
    expect(agreementText("touchgrass_only", 10)).toMatch(/10 minutes/);
  });

  it("offers the comparison only when asked", () => {
    render(<ModeToggle value="residents" onChange={vi.fn()} modes={["residents", "blocks"]} />);
    expect(screen.queryByText("Compared with ParkServe")).toBeNull();
    cleanup();
    render(<ModeToggle value="residents" onChange={vi.fn()} />);
    expect(screen.getByText("Compared with ParkServe")).toBeTruthy();
  });
});

describe("About: compared with ParkServe", () => {
  const city = metrics({ area_id: "city", area_type: "city", name: "Testville" });

  it("shows both figures, the staircase, the decomposition and the attribution", () => {
    render(
      <AboutPage
        region={REGION}
        methodology={METHODOLOGY}
        city={city}
        parkserve={PARKSERVE}
        areaType="neighborhood"
        onOpenMap={vi.fn()}
      />,
    );
    const section = screen.getByRole("region", { name: "Compared with ParkServe" });
    const s = within(section);
    const lead = s.getByText(/most widely cited/);
    expect(lead.textContent).toMatch(/90\.0% of Testville residents within a half-mile/);
    expect(lead.textContent).toMatch(/TouchGrass finds 80\.0% within a 10-minute walk/);
    expect(s.getAllByRole("listitem").length).toBeGreaterThanOrEqual(6);
    expect(s.getByText("How a park is entered")).toBeTruthy();
    expect(s.getByText("+5.0 pts")).toBeTruthy(); // the access step's average
    expect(s.getByText("North End")).toBeTruthy(); // largest gap, display-cased
    expect(s.getByText(/Synthetic benchmark, used with/)).toBeTruthy();
  });

  it("is absent when the region has no comparison", () => {
    render(<AboutPage region={REGION} methodology={METHODOLOGY} city={city} onOpenMap={vi.fn()} />);
    expect(screen.queryByText("Compared with ParkServe")).toBeNull();
  });
});
