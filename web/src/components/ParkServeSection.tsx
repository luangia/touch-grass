/**
 * "Compared with ParkServe" (Stage 12, D-027): our share beside the Trust for Public Land's,
 * the steps from one to the other, where the two disagree, and how their park lists differ.
 * Figures only: ParkServe's own shapes are never shown or served (D-016 amendment 1).
 */

import type { ParkServeComparison } from "../api/client";
import { displayName, pct } from "../format";
import { barWidth } from "./charts";

const KNOB_LABELS: Record<string, string> = {
  parks: "Which parks count",
  access: "How a park is entered",
  distance: "The distance line",
};

/** "+2.3 pts" / "−1.8 pts": percentage points, with a real minus sign. */
export function points(delta: number): string {
  const v = (delta * 100).toFixed(1);
  return `${delta < 0 ? "−" : "+"}${v.replace("-", "")} pts`;
}

/** Landis and Koch's (1977) words for a kappa value. */
export function kappaLabel(k: number): string {
  if (k < 0) return "less than chance";
  if (k < 0.2) return "slight";
  if (k < 0.4) return "fair";
  if (k < 0.6) return "moderate";
  if (k < 0.8) return "substantial";
  return "almost perfect";
}

/** Park pieces merged by name and side (one park is often several pieces), largest first. */
export function mergeDifferences(
  pieces: ParkServeComparison["inventory"]["largest_differences"],
): ParkServeComparison["inventory"]["largest_differences"] {
  const out = new Map<string, (typeof pieces)[number]>();
  pieces.forEach((p, i) => {
    const key = p.name ? `${p.direction}|${p.name}` : `unnamed|${i}`;
    const prev = out.get(key);
    out.set(key, prev ? { ...prev, area_ha: prev.area_ha + p.area_ha } : { ...p });
  });
  return [...out.values()].sort((x, y) => y.area_ha - x.area_ha);
}

/** The areas where the two methods differ most, among areas big enough to rank. */
export function largestGaps(
  areas: ParkServeComparison["areas"],
  areaType: string,
  minResidents: number,
  n = 6,
): ParkServeComparison["areas"] {
  return areas
    .filter((a) => a.area_type === areaType && a.population >= minResidents)
    .sort((a, b) => Math.abs(b.parkserve - b.touchgrass) - Math.abs(a.parkserve - a.touchgrass))
    .slice(0, n);
}

export function ParkServeSection(props: {
  comparison: ParkServeComparison;
  regionName: string;
  minutes: number;
  areaType: string;
  minResidents: number;
}) {
  const c = props.comparison;
  const d = c.decomposition;
  const steps = c.staircase;
  const gaps = largestGaps(c.areas, props.areaType, props.minResidents);
  const knobs = Object.keys(d.shapley);
  const e4 = steps.find((s) => s.id === "E4");
  const e5 = steps.find((s) => s.id === "E5");
  return (
    <section aria-labelledby="parkserve-heading">
      <h2 id="parkserve-heading">Compared with ParkServe</h2>
      <p>
        The Trust for Public Land's ParkServe® is the most widely cited measure of park access in
        the US. Its {c.published.source} reports <strong>{pct(c.published.share, 1)}</strong> of{" "}
        {props.regionName} residents within a half-mile walk of a park; TouchGrass finds{" "}
        <strong>{pct(c.touchgrass_share, 1)}</strong> within a {props.minutes}-minute walk. Both are
        reasonable answers to slightly different questions. Swapping in ParkServe's choices one at a
        time shows where the gap comes from.
      </p>
      {!c.current ? (
        <p className="note">
          This comparison was made against an earlier analysis run ({c.run_id}); the figures may
          differ a little from the map.
        </p>
      ) : null}

      <figure className="staircase">
        <ol aria-label="From the TouchGrass share to ParkServe's, one change at a time">
          {steps.map((s) => (
            <li key={s.id}>
              <span className="label">{s.label}</span>
              <span className="track" aria-hidden="true">
                <span className="walking" style={{ width: `${barWidth(s.share)}%` }} />
              </span>
              <span className="value">
                {pct(s.share, 1)}
                {s.delta !== null && s.delta !== undefined ? (
                  <span className="muted"> · {points(s.delta)}</span>
                ) : null}
              </span>
            </li>
          ))}
        </ol>
        <figcaption className="note">
          The first three changes keep our residents and walking network and change one thing each;
          the last two rows switch to ParkServe's own outputs.
        </figcaption>
      </figure>

      <p>
        Together, ParkServe's parks, access rule and distance line move the share by{" "}
        {points(d.total)}. The step each one makes depends on the order they're swapped in, so the
        table gives the average over every order (and the smallest and largest step):
      </p>
      <div className="table-scroll">
        <table className="mini-table">
          <thead>
            <tr>
              <th scope="col">Change</th>
              <th scope="col">Average step</th>
              <th scope="col">Range over orders</th>
            </tr>
          </thead>
          <tbody>
            {knobs.map((k) => (
              <tr key={k}>
                <th scope="row">{KNOB_LABELS[k] ?? k}</th>
                <td>{points(d.shapley[k] ?? 0)}</td>
                <td>
                  {points(d.spread[k]?.min ?? 0)} to {points(d.spread[k]?.max ?? 0)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {typeof e4?.delta === "number" && typeof e5?.delta === "number" ? (
        <p className="note">
          The last two rows use ParkServe's own service areas instead of our routing (
          {points(e4.delta)}: their street network and ours differ, so this step mixes the two),
          then its own population estimates and city boundary ({points(e5.delta)}).
        </p>
      ) : null}

      <h3>Where they disagree</h3>
      <p>
        Block by block, the two methods agree on <strong>{pct(c.agreement.agreement)}</strong> of
        residents (Cohen's κ {c.agreement.kappa.toFixed(2)}: {kappaLabel(c.agreement.kappa)}{" "}
        agreement beyond chance). Choose <em>Compared with ParkServe</em> on the map to see which
        blocks.
      </p>
      {gaps.length ? (
        <div className="table-scroll">
          <table className="mini-table">
            <thead>
              <tr>
                <th scope="col">Largest differences</th>
                <th scope="col">TouchGrass</th>
                <th scope="col">ParkServe</th>
              </tr>
            </thead>
            <tbody>
              {gaps.map((a) => (
                <tr key={a.area_id}>
                  <th scope="row">{displayName(a.name, a.area_type)}</th>
                  <td>{pct(a.touchgrass)}</td>
                  <td>{pct(a.parkserve)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      <p>
        The park lists overlap closely: {pct(c.inventory.recall)} of ParkServe's park area is also a
        TouchGrass park, and {pct(c.inventory.precision)} of ours is also in ParkServe. The largest
        differences:
      </p>
      <ul className="park-differences">
        {mergeDifferences(c.inventory.largest_differences)
          .slice(0, 8)
          .map((p, i) => (
            <li key={`${p.direction}-${i}`}>
              {p.name ?? "Unnamed park"}{" "}
              <span className="muted">
                ({Math.round(p.area_ha)} ha,{" "}
                {p.direction === "parkserve_only" ? "only in ParkServe" : "only in TouchGrass"})
              </span>
            </li>
          ))}
      </ul>
      <p className="note">
        Data: {c.attribution}, used with the Trust for Public Land's permission. {c.citation}.
        ParkServe's own maps are not reproduced here: the map colors our census blocks.
      </p>
    </section>
  );
}
