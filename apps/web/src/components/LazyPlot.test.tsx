import { afterEach, describe, expect, it, vi } from "vitest";
import { render, waitFor } from "@testing-library/react";
import { i18n } from "@/i18n";
import { LazyPlot } from "./LazyPlot";

const seen = vi.hoisted(() => ({ config: undefined as unknown }));

vi.mock("react-plotly.js", () => ({
  default: (props: { config?: unknown }) => {
    seen.config = props.config;
    return <div data-testid="plot" />;
  },
}));

afterEach(async () => {
  await i18n.changeLanguage("en");
});

describe("LazyPlot locale", () => {
  it("keeps the English config in English", async () => {
    render(<LazyPlot data={[]} layout={{}} config={{ displaylogo: false }} />);
    await waitFor(() =>
      expect(seen.config).toMatchObject({ displaylogo: false, locale: "en" }),
    );
    expect((seen.config as { locales?: unknown }).locales).toBeUndefined();
  });

  it("passes the Spanish Plotly locale in Spanish", async () => {
    await i18n.changeLanguage("es");
    render(<LazyPlot data={[]} layout={{}} config={{ displaylogo: false }} />);
    await waitFor(() =>
      expect(
        (
          seen.config as {
            locales?: { es?: { dictionary: Record<string, string> } };
          }
        ).locales?.es?.dictionary["Zoom in"],
      ).toBe("Ampliar"),
    );
    expect(seen.config).toMatchObject({ locale: "es", displaylogo: false });
  });
});
