import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { llmApi } from '@/api/endpoints';
import type { LLMProviderSettingRead } from '@/api/types';

/** The one query key for a workspace's LLM settings (every screen shares it). */
export const llmSettingsKey = (workspaceId: string | null | undefined) =>
  ['workspaces', workspaceId ?? '', 'llm', 'settings'] as const;

/** A provider is usable when it is enabled and has a key on file. */
export function llmUsable(s: LLMProviderSettingRead | null | undefined): boolean {
  return !!s && s.enabled && s.has_api_key;
}

/** The workspace's LLM settings row (`null` when none was ever saved). */
export function useLlmSettings(
  workspaceId: string | null | undefined,
  options: { staleTime?: number } = {},
) {
  return useQuery({
    queryKey: llmSettingsKey(workspaceId),
    queryFn: () => llmApi.getSettings(workspaceId ?? ''),
    enabled: !!workspaceId,
    ...options,
  });
}

const PROVIDER_LABELS = {
  anthropic: 'llmSettings.providers.anthropic',
  openai: 'llmSettings.providers.openai',
  google: 'llmSettings.providers.google',
  azure_openai: 'llmSettings.providers.azureOpenai',
  ollama: 'llmSettings.providers.ollama',
  custom_openai_compatible: 'llmSettings.providers.customOpenaiCompatible',
} as const;

/** Human name of a provider id ("anthropic" -> "Anthropic (Claude)"), localised. */
export function useProviderLabel(): (provider: string) => string {
  const { t } = useTranslation('settings');
  return (provider) =>
    Object.hasOwn(PROVIDER_LABELS, provider)
      ? t(PROVIDER_LABELS[provider as keyof typeof PROVIDER_LABELS])
      : provider;
}
