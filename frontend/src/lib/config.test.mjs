import test from "node:test";
import assert from "node:assert/strict";
import { SITE_URL, SWITCH_APP_URL, docsUrl, learningUrl, landingUrl, LANDING_URL } from "./config.ts";

test("the public links point to mymlflow.com, learning.mymlflow.com and the app portal", () => {
  assert.equal(SITE_URL, "https://mymlflow.com");
  assert.equal(landingUrl("en"), "https://mymlflow.com/office");
  assert.equal(landingUrl("es"), "https://mymlflow.com/es/office");
  assert.equal(LANDING_URL, "https://mymlflow.com/es/office");
  assert.equal(docsUrl("en"), "https://mymlflow.com/docs/office");
  assert.equal(docsUrl("es"), "https://mymlflow.com/es/docs/office");
  assert.equal(docsUrl("pt", "guide/settings"), "https://mymlflow.com/docs/office/guide/settings");
  assert.equal(learningUrl("es"), "https://learning.mymlflow.com/es/office");
  assert.equal(learningUrl("en"), "https://learning.mymlflow.com/office");
  assert.equal(SWITCH_APP_URL, "https://app.mymlflow.com/?choose=1");
});
