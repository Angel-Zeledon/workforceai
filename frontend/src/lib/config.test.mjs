import test from "node:test";
import assert from "node:assert/strict";
import { SITE_URL, SWITCH_APP_URL, docsUrl, learningUrl, landingUrl, LANDING_URL, guideUrl, trustUrl, GUIDE_STEP } from "./config.ts";

test("the public links point to mymlflow.com, learning.mymlflow.com and the app portal", () => {
  assert.equal(SITE_URL, "https://mymlflow.com");
  assert.equal(landingUrl("en"), "https://mymlflow.com/office");
  assert.equal(landingUrl("es"), "https://mymlflow.com/es/office");
  assert.equal(LANDING_URL, "https://mymlflow.com/es/office");
  assert.equal(docsUrl("en"), "https://mymlflow.com/docs/office");
  assert.equal(docsUrl("es"), "https://mymlflow.com/es/docs/office");
  assert.equal(docsUrl("pt", "mcp-server"), "https://mymlflow.com/docs/office/mcp-server");
  assert.equal(trustUrl("es"), "https://mymlflow.com/es/docs/office/trust/security-overview");
  assert.equal(guideUrl("es", "settings"), "https://learning.mymlflow.com/es/courses/office-management/company/settings/");
  assert.equal(guideUrl("pt", "your-chat"), "https://learning.mymlflow.com/courses/office-getting-started/daily-work/your-chat/");
  assert.equal(guideUrl("es", "nope"), "");
  assert.equal(learningUrl("es"), "https://learning.mymlflow.com/es/office");
  assert.equal(learningUrl("en"), "https://learning.mymlflow.com/office");
  assert.equal(SWITCH_APP_URL, "https://app.mymlflow.com/?choose=1");
});

test("every guide page the concepts point to has a learning step", async () => {
  const { CONCEPT_GUIDE, GUIDE_EN } = await import("./conceptRegistry.ts");
  for (const [id, slug] of Object.entries(CONCEPT_GUIDE)) {
    if (!slug) continue;
    assert.ok(GUIDE_EN[slug] && GUIDE_STEP[GUIDE_EN[slug]], `${id}: guide page ${slug} has no learning step`);
  }
});
