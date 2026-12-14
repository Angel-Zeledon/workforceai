import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { LineageSidePanel, type LineageSidePanelProps } from './LineageSidePanel';

/** A "Lineage" button for a detail page: the side panel loads only once it is opened. */
export function LineageToggle(props: Omit<LineageSidePanelProps, 'className'>) {
  const { t } = useTranslation('entities');
  const [open, setOpen] = useState(false);
  return (
    <div className="space-y-3">
      <button type="button" className="btn-secondary text-xs" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        {t('panel.title')}
      </button>
      {open && <LineageSidePanel {...props} />}
    </div>
  );
}
