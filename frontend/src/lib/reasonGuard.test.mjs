// Guard: a component must not print the error/reason field of an event or record as is. Those fields hold text a server
// wrote (maybe an exception): they go through reasonText / describeError / errorText, or a code map built with trOrKey.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";

// a field printed right where it is read: {x.error}, {a || x.error}, ` · ${x.reason}`
const PRINTS = [
  /\{[^{}"'`]*?\b\w+\??\.(error|last_error|reason|detail|deny_reason|message)\s*\}/,
  /\$\{[^}]*\.(error|last_error|reason|detail|deny_reason|message)\}/,
];
const SAFE = /reasonText|errorText|describeError|trOrKey|activityText/;

// Not errors, or already translated upstream. Key = "file :: trimmed fragment of the line", value = why it is fine.
const ALLOW = {
  "shop/ShopView.tsx :: shop.reason.": "builds the i18n key of a ledger reason; rendered with trOrKey on the next line",
  "chat/ChatThread.tsx :: x.reason": "why a colleague was chosen to answer (routing note), not a failure",
  "projects/PlanChangesPanel.tsx :: c.reason": "why a plan change was proposed, written by the proposer; not a failure",
  "files/FilesScreen.tsx :: up.error": "built by errorText in useDriveUpload / the screen's own errorText calls",
  "direction/ChargebackPanel.tsx :: e.reason": "the reason a person typed to re-open a closed month, not a failure",
  "drive/DriveView.tsx :: v.message": "a version's commit-style note typed by a person",
  "skills/SkillReview.tsx :: w.detail": "a skill review warning's parameter (a file or tool name), not an error",
  "teams/OfficeTemplatePreviewPanel.tsx :: i.detail": "a schedule description in a template preview",
  "chat/attachments.tsx :: a.error": "screen-reader copy of the code already mapped with trOrKey on the same card",
  "chat/commands/useSlashComposer.tsx :: pending.message": "the confirmation text of a command, localized by the registry",
  "direction/OfficeStopControl.tsx :: hit.stop.reason": "the reason a person typed when stopping the department, not a failure",
  "direction/RolloutPanel.tsx :: d.reason": "the reason a person typed for a go/no-go decision of a wave, not a failure",
  "security/WriteAllowances.tsx :: a.reason": "the reason compliance typed for a write allowance, not a failure",
  "department-home/sales/CasesPanel.tsx :: value={f.message}": "the message a person is typing in the form of a case, not a failure",
  "department-home/sales/KnowledgeMatrixPanels.tsx :: value={r.d.reason}": "the reason a person is typing for a row of the compensation matrix, not a failure",
  "hrlegal/HrLegalPanel.tsx :: value={f.reason}": "the reason a person is typing for opening a case, not a failure",
};

const root = path.resolve("src/components");
const files = [];
(function walk(d) { for (const n of fs.readdirSync(d, { withFileTypes: true })) { const p = path.join(d, n.name); if (n.isDirectory()) walk(p); else if (/\.tsx$/.test(n.name)) files.push(p); } })(root);

test("no component prints an error/reason field without the translator", () => {
  const bad = [];
  const used = new Set();
  for (const f of files) {
    const rel = path.relative(root, f).split(path.sep).join("/");
    fs.readFileSync(f, "utf8").split(/\r?\n/).forEach((line, i) => {
      if (!PRINTS.some((r) => r.test(line)) || SAFE.test(line)) return;
      const hit = Object.keys(ALLOW).find((k) => { const [file, frag] = k.split(" :: "); return file === rel && line.includes(frag); });
      if (hit) { used.add(hit); return; }
      bad.push(`${rel}:${i + 1}: ${line.trim().slice(0, 140)}`);
    });
  }
  assert.deepEqual(bad, []);
  assert.deepEqual(Object.keys(ALLOW).filter((k) => !used.has(k)), [], "stale allowlist entries");
});
