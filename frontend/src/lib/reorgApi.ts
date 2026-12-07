import { call } from "./api";
import { moveBody, mergeBody, type MergeForm, type MergePlan, type MoveForm, type MovePlan } from "./reorgLogic";

/** Contract: backend/internal/api/reorg.go. The demo has no reorganisations: nothing is offered there. */
export const reorgApi = {
  movePreview: (agent: string, f: MoveForm): Promise<MovePlan> => call<MovePlan>("POST", `/agents/${encodeURIComponent(agent)}/move`, moveBody(f, true)),
  move: (agent: string, f: MoveForm): Promise<MovePlan> => call<MovePlan>("POST", `/agents/${encodeURIComponent(agent)}/move`, moveBody(f, false)),
  mergePreview: (from: string, f: MergeForm): Promise<MergePlan> => call<MergePlan>("POST", `/offices/${encodeURIComponent(from)}/merge`, mergeBody(f, true)),
  merge: (from: string, f: MergeForm): Promise<MergePlan> => call<MergePlan>("POST", `/offices/${encodeURIComponent(from)}/merge`, mergeBody(f, false)),
};
