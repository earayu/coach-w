import { describe, expect, it } from "vitest";
import { decodePolyline, encodePolyline } from "../src/lib/polyline";

describe("decodePolyline", () => {
  it("decodes Google's reference example", () => {
    expect(decodePolyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@")).toEqual([
      [38.5, -120.2],
      [40.7, -120.95],
      [43.252, -126.453],
    ]);
  });

  it("returns nothing for empty or missing input", () => {
    expect(decodePolyline("")).toEqual([]);
    expect(decodePolyline(null)).toEqual([]);
    expect(decodePolyline(undefined)).toEqual([]);
  });

  it("stops at truncated or invalid input instead of throwing", () => {
    expect(decodePolyline("_p~iF~ps|U_ulL")).toEqual([[38.5, -120.2]]);
    expect(decodePolyline("_p~iF~ps|U\u0001\u0001")).toEqual([[38.5, -120.2]]);
  });

  it("round-trips with the encoder at precision 5", () => {
    const pts: [number, number][] = [
      [22.33012, 114.17055],
      [22.33101, 114.16999],
      [-33.8688, 151.2093],
      [0, 0],
    ];
    expect(decodePolyline(encodePolyline(pts))).toEqual(pts);
  });
});
