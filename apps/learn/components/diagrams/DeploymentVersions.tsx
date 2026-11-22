/**
 * An endpoint is a stable address; the version behind it can change.
 * Requests go to one slug, the slug points at one version, and a rollback
 * is a re-pointing, not a retraining. Labels are props for translations.
 */
export default function DeploymentVersions({
  clientLabel = 'Your app',
  endpointLabel = 'Endpoint',
  slugLabel = 'churn-prod',
  activeLabel = 'active',
  rollbackLabel = 'Rollback: point back at v2',
  immutableLabel = 'Each version is a fixed file. It never changes after it is created.',
}: {
  clientLabel?: string;
  endpointLabel?: string;
  slugLabel?: string;
  activeLabel?: string;
  rollbackLabel?: string;
  immutableLabel?: string;
}) {
  const versions = [
    { x: 262, name: 'v1' },
    { x: 340, name: 'v2' },
    { x: 418, name: 'v3' },
  ];
  return (
    <svg viewBox="0 0 480 220" role="img" aria-label={`${clientLabel}, ${endpointLabel} ${slugLabel}, v1 v2 v3`} className="h-auto w-full">
      <defs>
        <marker id="dv-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0,0 L10,5 L0,10 z" className="fill-ink-500" />
        </marker>
        <marker id="dv-arrow-accent" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0,0 L10,5 L0,10 z" className="fill-accent-600" />
        </marker>
      </defs>
      <rect x={8} y={72} width={80} height={44} rx={8} className="fill-surface stroke-ink-300" />
      <text x={48} y={99} textAnchor="middle" className="fill-ink-700 text-[11px]">
        {clientLabel}
      </text>
      <line x1={88} y1={94} x2={116} y2={94} strokeWidth={1.5} markerEnd="url(#dv-arrow)" className="stroke-ink-500" />
      <rect x={118} y={62} width={92} height={64} rx={8} className="fill-accent-50 stroke-accent-600" />
      <text x={164} y={86} textAnchor="middle" className="fill-ink-500 text-[10px]">
        {endpointLabel}
      </text>
      <text x={164} y={108} textAnchor="middle" className="fill-accent-700 text-[12px] font-medium">
        {slugLabel}
      </text>
      {versions.map((v) => {
        const active = v.name === 'v3';
        return (
          <g key={v.name}>
            <rect
              x={v.x - 30}
              y={72}
              width={60}
              height={44}
              rx={8}
              className={active ? 'fill-accent-500 stroke-accent-600' : 'fill-ink-100 stroke-ink-300'}
            />
            <text x={v.x} y={99} textAnchor="middle" className={`${active ? 'fill-white' : 'fill-ink-700'} text-[12px] font-medium`}>
              {v.name}
            </text>
          </g>
        );
      })}
      <text x={418} y={64} textAnchor="middle" className="fill-accent-700 text-[10px] font-medium">
        {activeLabel}
      </text>
      <line x1={210} y1={94} x2={384} y2={94} strokeWidth={2} markerEnd="url(#dv-arrow-accent)" className="stroke-accent-600" />
      <path d="M418,120 C418,168 340,168 340,122" fill="none" strokeWidth={1.5} strokeDasharray="5 3" markerEnd="url(#dv-arrow)" className="stroke-ink-500" />
      <text x={379} y={184} textAnchor="middle" className="fill-ink-700 text-[10px]">
        {rollbackLabel}
      </text>
      <text x={240} y={212} textAnchor="middle" className="fill-ink-500 text-[10px]">
        {immutableLabel}
      </text>
    </svg>
  );
}
