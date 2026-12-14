'use client';

/**
 * Tabbed panels for MDX, e.g. the same call in curl / HTTP (Python) / MCP.
 *
 *   <Tabs group="client">
 *   <Tab label="HTTP (Python)">...</Tab>
 *   <Tab label="curl">...</Tab>
 *   </Tabs>
 *
 * Tabs sharing a `group` remember the reader's choice (localStorage, best
 * effort) and switch together on the page. Shared file (site + learn).
 */
import {
  Children,
  isValidElement,
  useEffect,
  useId,
  useState,
  type ReactElement,
  type ReactNode,
} from 'react';

const EVENT = 'mlflow-tabs-sync';

function readGroup(group: string): string | null {
  try {
    return window.localStorage.getItem(`mlflow-tabs:${group}`);
  } catch {
    return null;
  }
}

function writeGroup(group: string, label: string) {
  try {
    window.localStorage.setItem(`mlflow-tabs:${group}`, label);
  } catch {
    // storage blocked: the choice is simply not remembered
  }
}

export function Tab({ children }: { label: string; children?: ReactNode }) {
  return <>{children}</>;
}

type TabElement = ReactElement<{ label?: string; children?: ReactNode }>;

export function Tabs({ group, children }: { group?: string; children?: ReactNode }) {
  const tabs = Children.toArray(children).filter((c): c is TabElement => isValidElement(c));
  const labels = tabs.map((t, i) => t.props.label ?? `Tab ${i + 1}`);
  const key = labels.join('|');
  const [active, setActive] = useState(0);
  const baseId = useId();

  useEffect(() => {
    if (!group) return;
    const list = key.split('|');
    const saved = readGroup(group);
    const i = saved ? list.indexOf(saved) : -1;
    if (i >= 0) setActive(i);
    const onSync = (e: Event) => {
      const d = (e as CustomEvent<{ group: string; label: string }>).detail;
      if (d.group !== group) return;
      const j = list.indexOf(d.label);
      if (j >= 0) setActive(j);
    };
    window.addEventListener(EVENT, onSync);
    return () => window.removeEventListener(EVENT, onSync);
  }, [group, key]);

  const choose = (i: number) => {
    setActive(i);
    if (group) {
      writeGroup(group, labels[i]);
      window.dispatchEvent(new CustomEvent(EVENT, { detail: { group, label: labels[i] } }));
    }
  };

  return (
    <div className="docs-tabs my-5">
      <div role="tablist" className="flex gap-1 overflow-x-auto border-b border-line">
        {labels.map((label, i) => (
          <button
            key={label}
            type="button"
            role="tab"
            id={`${baseId}-t${i}`}
            aria-selected={i === active}
            aria-controls={`${baseId}-p${i}`}
            onClick={() => choose(i)}
            className={
              i === active
                ? '-mb-px whitespace-nowrap border-b-2 border-accent-600 px-3 py-2 text-sm font-medium text-ink-900'
                : '-mb-px whitespace-nowrap border-b-2 border-transparent px-3 py-2 text-sm text-ink-500 hover:text-ink-900'
            }
          >
            {label}
          </button>
        ))}
      </div>
      {tabs.map((t, i) => (
        <div
          key={labels[i]}
          role="tabpanel"
          id={`${baseId}-p${i}`}
          aria-labelledby={`${baseId}-t${i}`}
          hidden={i !== active}
          className="docs-tabpanel"
        >
          {t.props.children}
        </div>
      ))}
    </div>
  );
}
