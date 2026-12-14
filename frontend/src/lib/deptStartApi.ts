import { call } from "./api";
import { getLocale } from "./i18n-core";
import type { FirstWeekDept, TeamProgress, SuccessView, ChampionPeople, ChampionBoard, PracticeState, SuccessDefaults } from "./deptStartLogic";

/** Department start. Contract: backend/internal/api/dept_start.go. */
const enc = encodeURIComponent;
/** The texts of the first week, the practice and the success criteria come in the language of the screen. */
const lq = () => `locale=${enc(getLocale())}`;

export const deptStartApi = {
  mine: async (): Promise<FirstWeekDept[]> => (await call<{ departments: FirstWeekDept[] }>("GET", `/first-week?${lq()}`)).departments ?? [],
  mark: (office: string, win: string, done: boolean): Promise<FirstWeekDept> => call("POST", `/first-week/${enc(office)}/${enc(win)}?${lq()}`, { done }),
  team: (office: string): Promise<TeamProgress> => call("GET", `/offices/${enc(office)}/first-week?${lq()}`),
  profile: (office: string): Promise<{ office_id: string; profession: string; options: string[] }> => call("GET", `/offices/${enc(office)}/profile`),
  setProfile: (office: string, profession: string): Promise<{ profession: string }> => call("PUT", `/offices/${enc(office)}/profile`, { profession }),
  practice: (office: string): Promise<PracticeState> => call("GET", `/offices/${enc(office)}/practice?${lq()}`),
  practiceOn: (office: string): Promise<PracticeState> => call("POST", `/offices/${enc(office)}/practice?${lq()}`),
  practiceOff: (office: string): Promise<PracticeState> => call("DELETE", `/offices/${enc(office)}/practice?${lq()}`),
  success: (office: string): Promise<SuccessView> => call("GET", `/offices/${enc(office)}/success?${lq()}`),
  setSuccess: (office: string, cid: string, b: { target?: number; enabled?: boolean; manual_value?: number }): Promise<SuccessView> =>
    call("PUT", `/offices/${enc(office)}/success/${enc(cid)}?${lq()}`, b),
  defaults: (offices: string[]): Promise<SuccessDefaults> => call("GET", `/success-defaults?offices=${enc(offices.join(","))}&${lq()}`),
  champions: (office: string): Promise<ChampionPeople> => call("GET", `/offices/${enc(office)}/champions`),
  setChampion: (office: string, user: string, champion: boolean): Promise<ChampionPeople> => call("PUT", `/offices/${enc(office)}/champions/${enc(user)}`, { champion }),
  board: (office: string): Promise<ChampionBoard> => call("GET", `/offices/${enc(office)}/champion-board`),
  /** The departments the person is champion of (their own screen of «Mi departamento»). */
  myChampion: async (): Promise<{ office_id: string; name: string }[]> => (await call<{ offices: { office_id: string; name: string }[] }>("GET", "/champion-offices")).offices ?? [],
  /** «Retirar» a request of the library of the department (reversible with restore; audited by the server). */
  retire: (id: string): Promise<unknown> => call("DELETE", `/request-library/${enc(id)}`),
  restore: (id: string): Promise<unknown> => call("POST", `/request-library/${enc(id)}/restore`),
};
