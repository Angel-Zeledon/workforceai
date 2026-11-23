import { describe, expect, it } from "vitest";
import en from "./locales/en/monitoring.json";
import es from "./locales/es/monitoring.json";

type Mon = { dashboard?: Record<string, unknown> } & Record<string, unknown>;

function aboutText(m: Mon): string {
  const found: string[] = [];
  const walk = (o: unknown): void => {
    if (o && typeof o === "object")
      for (const [k, v] of Object.entries(o)) {
        if (k === "about" && typeof v === "string" && v.includes("0.1"))
          found.push(v);
        else walk(v);
      }
  };
  walk(m);
  return found.join(" ");
}

describe("drift reports copy matches the engine", () => {
  it("mentions the pinned live reference and the 0.2 alert default", () => {
    for (const m of [en, es] as Mon[]) {
      const t = aboutText(m);
      expect(t).toContain("0.2");
      expect(t).toMatch(/first predictions|primeras predicciones/i);
      expect(t).not.toMatch(
        /compares recent predictions with the training data|compara las predicciones recientes con los datos de entrenamiento/i,
      );
    }
  });
});

describe("retrain and drift reason codes have en and es strings", () => {
  const placeholders = (s: string) => [...s.matchAll(/{{\s*(\w+)\s*}}/g)].map((m) => m[1]).sort();
  for (const group of ["retrain", "alerts"] as const) {
    it(`${group}.reasons keys match with the same params and are non-empty`, () => {
      const e = (en as Record<string, any>)[group].reasons as Record<string, string>;
      const s = (es as Record<string, any>)[group].reasons as Record<string, string>;
      expect(Object.keys(s).sort()).toEqual(Object.keys(e).sort());
      expect(Object.keys(e).length).toBeGreaterThan(0);
      for (const k of Object.keys(e)) {
        expect(e[k].trim(), `${group}.${k} en`).not.toBe("");
        expect(s[k].trim(), `${group}.${k} es`).not.toBe("");
        expect(placeholders(s[k]), `${group}.${k} params`).toEqual(placeholders(e[k]));
      }
    });
  }
  it("translates retrain run statuses", () => {
    for (const m of [en, es] as any[]) {
      expect(Object.keys(m.retrain.runStatus).sort()).toEqual(["cancelled", "failed"]);
    }
  });
});
