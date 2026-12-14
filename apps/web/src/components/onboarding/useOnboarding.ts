/** The guided start of one persona in one workspace: progress, the person's choices, the sample pack. */
import { useCallback } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { personaOnboardingApi, type PersonaProgress, type StatePatch } from '@/api/onboardingPersonas';
import type { Persona } from '@/nav/personas';
import { useAuthStore } from '@/state/auth';

export const onboardingKey = (wsId: string, persona: Persona) => ['onboarding-persona', wsId, persona] as const;

export function usePersonaOnboarding(wsId: string | undefined, persona: Persona | undefined, enabled = true) {
  const qc = useQueryClient();
  const { i18n } = useTranslation();
  const signedIn = useAuthStore((s) => !!s.user);
  const lang: 'en' | 'es' = i18n.language?.startsWith('es') ? 'es' : 'en';
  const key = onboardingKey(wsId ?? '', persona ?? 'ds');
  const query = useQuery({
    queryKey: key,
    queryFn: () => personaOnboardingApi.get(wsId!, persona!),
    enabled: !!wsId && !!persona && enabled && signedIn,
    staleTime: 30_000,
    retry: false,
  });
  const patch = useMutation({
    mutationFn: (body: StatePatch) => personaOnboardingApi.patch(wsId!, persona!, body),
    onSuccess: (data) => qc.setQueryData<PersonaProgress>(key, data),
  });
  const pack = useMutation({
    mutationFn: () => personaOnboardingApi.samplePack(wsId!, persona!, lang),
    onSuccess: async (res) => {
      qc.setQueryData<PersonaProgress>(key, res.progress);
      // The pack added data: every list that shows it is stale.
      await qc.invalidateQueries();
    },
  });
  const { mutate: patchNow } = patch;
  const markTour = useCallback((tour: string, status: 'done' | 'dismissed') => patchNow({ tours: { [tour]: status } }), [patchNow]);
  return { query, progress: query.data, patch, pack, markTour };
}
