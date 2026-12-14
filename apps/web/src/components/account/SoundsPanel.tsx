/**
 * Account → Sounds: notification sounds. Master switch, volume, one switch and
 * a "Play sample" button per cue, optional quiet hours. Saved per person.
 */
import { useTranslation } from 'react-i18next';
import { Play } from 'lucide-react';
import { HelpTip } from '@/components/ui/HelpTip';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Switch } from '@/components/ui/Switch';
import { useSoundSettings } from '@/state/sounds';
import { playCue, type SoundCue, type SoundSettings } from '@/lib/sounds';

const timeClass =
  'rounded-[9px] border border-ink-200 bg-white px-2 py-1 text-sm text-ink-900 dark:border-ink-700 dark:bg-ink-950 dark:text-ink-50';

function CueHelp({ cue }: { cue: SoundCue }) {
  switch (cue) {
    case 'success':
      return <HelpTip id="account.soundSuccess" />;
    case 'failure':
      return <HelpTip id="account.soundFailure" />;
    case 'alert':
      return <HelpTip id="account.soundAlert" />;
    case 'approval':
      return <HelpTip id="account.soundApproval" />;
    case 'mention':
      return <HelpTip id="account.soundMention" />;
    case 'message':
      return <HelpTip id="account.soundMessage" />;
    case 'click':
      return <HelpTip id="account.soundClick" />;
  }
}

const CUES: readonly SoundCue[] = ['success', 'failure', 'alert', 'approval', 'mention', 'message', 'click'];

export function SoundsPanel() {
  const { t } = useTranslation('account');
  const { settings, save } = useSoundSettings();
  const patch = (p: Partial<SoundSettings>) => save({ ...settings, ...p });
  const off = !settings.enabled;
  return (
    <div className="space-y-5">
      <Card header={t('sounds.header')}>
        <p className="mb-4 max-w-xl text-xs text-ink-500">{t('sounds.intro')}</p>
        <div className="max-w-xl space-y-4">
          <div className="flex items-center justify-between gap-3">
            <span className="flex items-center gap-1 text-sm text-ink-800 dark:text-ink-100">
              {t('sounds.master')}
              <HelpTip id="account.soundsMaster" />
            </span>
            <Switch checked={settings.enabled} onChange={(v) => patch({ enabled: v })} aria-label={t('sounds.master')} />
          </div>
          <div className="flex items-center gap-3">
            <span className="flex items-center gap-1 text-sm text-ink-800 dark:text-ink-100">
              <label htmlFor="sound-volume">{t('sounds.volume')}</label>
              <HelpTip id="account.soundsVolume" />
            </span>
            <input
              id="sound-volume"
              type="range"
              min={0}
              max={100}
              step={5}
              value={Math.round(settings.volume * 100)}
              disabled={off}
              onChange={(e) => patch({ volume: Number(e.target.value) / 100 })}
              className="flex-1"
            />
            <span className="w-10 text-right text-xs tabular-nums text-ink-500">{Math.round(settings.volume * 100)}%</span>
          </div>
        </div>
      </Card>

      <Card header={t('sounds.cuesHeader')}>
        <ul className="max-w-xl divide-y divide-ink-100 dark:divide-ink-800">
          {CUES.map((cue) => (
            <li key={cue} className="flex items-center gap-3 py-2.5">
              <div className="min-w-0 flex-1">
                <span className="flex items-center gap-1 text-sm text-ink-800 dark:text-ink-100">
                  {t(`sounds.cue.${cue}.label`)}
                  <CueHelp cue={cue} />
                </span>
                <p className="text-xs text-ink-500">{t(`sounds.cue.${cue}.hint`)}</p>
              </div>
              <Button
                type="button"
                variant="secondary"
                aria-label={t('sounds.sampleFor', { cue: t(`sounds.cue.${cue}.label`) })}
                onClick={() => playCue(cue, { preview: true })}
              >
                <Play className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                {t('sounds.sample')}
              </Button>
              <Switch
                checked={settings.cues[cue]}
                disabled={off}
                onChange={(v) => patch({ cues: { ...settings.cues, [cue]: v } })}
                aria-label={t('sounds.cueSwitch', { cue: t(`sounds.cue.${cue}.label`) })}
              />
            </li>
          ))}
        </ul>
      </Card>

      <Card header={t('sounds.quietHeader')}>
        <div className="max-w-xl space-y-3">
          <div className="flex items-center justify-between gap-3">
            <span className="flex items-center gap-1 text-sm text-ink-800 dark:text-ink-100">
              {t('sounds.quiet')}
              <HelpTip id="account.soundsQuiet" />
            </span>
            <Switch
              checked={settings.quiet.enabled}
              disabled={off}
              onChange={(v) => patch({ quiet: { ...settings.quiet, enabled: v } })}
              aria-label={t('sounds.quiet')}
            />
          </div>
          <div className="flex items-center gap-2 text-sm text-ink-700 dark:text-ink-200">
            <label htmlFor="sound-quiet-start">{t('sounds.from')}</label>
            <input
              id="sound-quiet-start"
              type="time"
              className={timeClass}
              value={settings.quiet.start}
              disabled={off || !settings.quiet.enabled}
              onChange={(e) => e.target.value && patch({ quiet: { ...settings.quiet, start: e.target.value } })}
            />
            <label htmlFor="sound-quiet-end">{t('sounds.to')}</label>
            <input
              id="sound-quiet-end"
              type="time"
              className={timeClass}
              value={settings.quiet.end}
              disabled={off || !settings.quiet.enabled}
              onChange={(e) => e.target.value && patch({ quiet: { ...settings.quiet, end: e.target.value } })}
            />
          </div>
          <p className="text-xs text-ink-500">{t('sounds.rules')}</p>
        </div>
      </Card>
    </div>
  );
}
