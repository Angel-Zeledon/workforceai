// Unit tests of "Cancelar pedido" (what can be cancelled and what the confirmation counts). Run: npm run test:unit.
import assert from "node:assert/strict";
import { test } from "node:test";
import { canCancelRequest, cancelCounts, cancelSentence } from "./requestCancelLogic.ts";
import { pedidoStatus } from "./pedidosLogic.ts";

test("only a request that has not finished can be cancelled", () => {
  for (const s of ["planning", "running", "awaiting_approval", "awaiting_confirmation", "paused"]) assert.equal(canCancelRequest(s), true, s);
  for (const s of ["done", "failed", "cancelled", "", undefined]) assert.equal(canCancelRequest(s), false, String(s));
});

test("the counts are the open tasks and the pending approvals of that request only", () => {
  const tasks = [
    { id: "t1", request_id: "r1", status: "running" },
    { id: "t2", request_id: "r1", status: "pending" },
    { id: "t3", request_id: "r1", status: "awaiting_approval" },
    { id: "t4", request_id: "r1", status: "done" },
    { id: "t5", request_id: "r1", status: "failed" },
    { id: "x1", request_id: "r2", status: "running" },
  ];
  const approvals = [
    { task_id: "t3", status: "pending" },
    { task_id: "t3", status: "approved" },
    { task_id: "x1", status: "pending" },
  ];
  assert.deepEqual(cancelCounts("r1", tasks, approvals), { tasks: 3, approvals: 1 });
  assert.deepEqual(cancelCounts("zzz", tasks, approvals), { tasks: 0, approvals: 0 });
});

const W = {
  tasks: (n) => (n === 1 ? "Se detendrá 1 tarea" : `Se detendrán ${n} tareas`),
  approvals: (n) => (n === 1 ? "se cancelará 1 aprobación" : `se cancelarán ${n} aprobaciones`),
  and: " y ",
  confirm: (p) => `${p}; nada pendiente saldrá.`,
  nothing: "Se cancelará el pedido",
};

test("the confirmation says what will stop, singular and plural", () => {
  assert.equal(cancelSentence({ tasks: 3, approvals: 2 }, W), "Se detendrán 3 tareas y se cancelarán 2 aprobaciones; nada pendiente saldrá.");
  assert.equal(cancelSentence({ tasks: 1, approvals: 0 }, W), "Se detendrá 1 tarea; nada pendiente saldrá.");
  assert.equal(cancelSentence({ tasks: 0, approvals: 1 }, W), "se cancelará 1 aprobación; nada pendiente saldrá.");
  assert.equal(cancelSentence({ tasks: 0, approvals: 0 }, W), "Se cancelará el pedido; nada pendiente saldrá.");
});

test("a cancelled request reads as Cancelado, ahead of any open task", () => {
  assert.equal(pedidoStatus({ status: "cancelled" }, [{ status: "needs_input" }], 1, 1), "cancelled");
});
