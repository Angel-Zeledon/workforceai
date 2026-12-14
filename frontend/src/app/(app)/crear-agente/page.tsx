"use client";
import { AgentBuilder } from "@/components/agents/AgentBuilder";

/** `/crear-agente`: the guided builder for any member of a department (a leader creates, an employee proposes). */
export default function Page() {
  return (
    <div className="mx-auto w-full max-w-5xl px-4 py-5 sm:px-6">
      <AgentBuilder />
    </div>
  );
}
