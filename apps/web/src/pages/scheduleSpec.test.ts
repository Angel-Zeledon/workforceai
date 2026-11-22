import { describe, expect, it } from "vitest";
import { buildRetrainSpec } from "./scheduleSpec";

describe("buildRetrainSpec", () => {
  it("uses the experiment data source and never an iris sample", () => {
    const spec = buildRetrainSpec({ data_source_id: "ds-1" });
    expect(spec).toEqual({ plan: "compare", data_source_id: "ds-1" });
    expect(spec).not.toHaveProperty("sklearn_dataset");
  });
  it("omits the data source when the experiment has none", () => {
    expect(buildRetrainSpec({ data_source_id: null })).toEqual({
      plan: "compare",
    });
  });
});
