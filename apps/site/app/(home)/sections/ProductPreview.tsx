/**
 * HTML/CSS rendition of the Algorithms screen (step 3 of a pipeline) inside a
 * browser frame. Purely decorative: aria-hidden with a text alternative.
 */
import {
  Box,
  Check,
  ChevronDown,
  ChevronRight,
  Database,
  FlaskConical,
  Home,
  Play,
  Rocket,
  Search,
  SlidersHorizontal,
  Sparkles,
  Workflow,
  X,
} from 'lucide-react';

const ic = 'h-4 w-4 shrink-0';

function Alg({ name, on }: { name: string; on?: boolean }) {
  return (
    <div
      className={`flex items-center gap-2.5 rounded-lg px-2 py-1.5 text-[13px] ${
        on ? 'bg-accent-50 font-medium text-accent-900' : 'text-ink-700'
      }`}
    >
      <span
        className={`flex h-4 w-4 shrink-0 items-center justify-center rounded-[5px] border-[1.5px] ${
          on ? 'border-accent-600 bg-accent-600 text-white' : 'border-ink-300'
        }`}
      >
        {on && <Check className="h-2.5 w-2.5" strokeWidth={3} aria-hidden />}
      </span>
      {name}
    </div>
  );
}

function Group({ children }: { children: string }) {
  return (
    <div className="ml-1 mt-3 text-[11px] font-medium uppercase tracking-wider text-ink-400">
      {children}
    </div>
  );
}

function Toggle({ manual }: { manual?: boolean }) {
  const base = 'rounded-md px-2.5 py-0.5';
  const on = 'bg-surface text-ink-900 shadow-sm';
  return (
    <span className="inline-flex rounded-lg bg-ink-100 p-0.5 text-xs font-medium text-ink-500">
      <span className={`${base} ${manual ? '' : on}`}>Automatic</span>
      <span className={`${base} ${manual ? on : ''}`}>Manual</span>
    </span>
  );
}

function AutoCard({ name }: { name: string }) {
  return (
    <div className="mb-2.5 rounded-xl border border-line bg-surface">
      <div className="flex items-center gap-2.5 px-3.5 py-3 text-sm font-semibold">
        <ChevronRight className={`${ic} text-ink-500`} aria-hidden />
        {name}
        <Toggle />
        <X className={`${ic} ml-auto text-ink-400`} aria-hidden />
      </div>
      <div className="flex items-center gap-2 border-t border-ink-100 px-3.5 py-2.5 text-[13px] text-ink-500">
        <Sparkles className={ic} aria-hidden />
        The algorithm&rsquo;s default values will be used.
      </div>
    </div>
  );
}

function Slider({ pct, value }: { pct: number; value: string }) {
  return (
    <div className="flex items-center gap-3">
      <div className="relative h-1 flex-1 rounded bg-ink-200">
        <i
          className="absolute left-0 top-0 h-1 rounded bg-accent-600"
          style={{ width: `${pct}%` }}
        />
        <b
          className="absolute -top-1.5 -ml-2 h-4 w-4 rounded-full border-[1.5px] border-accent-600 bg-surface shadow"
          style={{ left: `${pct}%` }}
        />
      </div>
      <span className="min-w-[44px] rounded-[7px] border border-ink-200 p-1 text-center font-mono text-xs font-medium">
        {value}
      </span>
    </div>
  );
}

function Param({
  name,
  desc,
  children,
}: {
  name: string;
  desc: string;
  children: React.ReactNode;
}) {
  return (
    <div className="grid grid-cols-[110px_1fr] items-center gap-x-3.5 gap-y-1 py-2 sm:grid-cols-[150px_1fr]">
      <span className="font-mono text-xs font-medium text-ink-800">{name}</span>
      {children}
      <span className="col-start-2 text-xs text-ink-400">{desc}</span>
    </div>
  );
}

function Select({ value }: { value: string }) {
  return (
    <div className="flex items-center justify-between rounded-lg border border-ink-200 bg-surface px-2.5 py-1.5 text-[13px]">
      <span>
        {value} <span className="text-ink-400">· default</span>
      </span>
      <ChevronDown className={`${ic} text-ink-400`} aria-hidden />
    </div>
  );
}

function Step({
  n,
  label,
  done,
  on,
}: {
  n: number;
  label: string;
  done?: boolean;
  on?: boolean;
}) {
  const color = on ? 'font-medium text-ink-900' : done ? 'text-ink-600' : 'text-ink-400';
  const circle = done
    ? 'border-ink-900 bg-ink-900 text-white'
    : on
      ? 'border-accent-600 text-accent-600 shadow-[0_0_0_3px_#dbeafe]'
      : 'border-ink-300';
  return (
    <span className={`flex items-center gap-1.5 ${color}`}>
      <span
        className={`flex h-5 w-5 items-center justify-center rounded-full border text-[11px] ${circle}`}
      >
        {done ? <Check className="h-2.5 w-2.5" strokeWidth={3} aria-hidden /> : n}
      </span>
      {label}
    </span>
  );
}

function Screen() {
  const rail = [Home, Database, Workflow, FlaskConical, Box, Rocket];
  return (
    <div className="flex min-h-[540px] bg-canvas text-ink-900">
      <div className="flex w-14 shrink-0 flex-col items-center gap-1.5 border-r border-line bg-surface py-3.5">
        <div className="mb-3 h-[30px] w-[30px] rounded-[9px] bg-gradient-to-br from-accent-600 to-cyan-500" />
        {rail.map((Icon, i) => (
          <span
            key={i}
            className={`flex h-9 w-9 items-center justify-center rounded-[10px] ${
              i === 2 ? 'bg-accent-50 text-accent-600' : 'text-ink-500'
            }`}
          >
            <Icon className="h-[18px] w-[18px]" aria-hidden />
          </span>
        ))}
      </div>
      <div className="min-w-0 flex-1">
        <div className="px-6 pt-[18px]">
          <div className="text-[19px] font-semibold tracking-tight">Pipeline A</div>
          <div className="mt-0.5 text-[12.5px] text-ink-500">
            Sales 2026 · Classification · target <b>churn</b>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-x-2 gap-y-2 px-6 py-4 text-[13px]">
          <Step n={1} label="Data" done />
          <span className="h-px w-7 bg-ink-200" />
          <Step n={2} label="Transformations" done />
          <span className="h-px w-7 bg-ink-200" />
          <Step n={3} label="Algorithms" on />
          <span className="h-px w-7 bg-ink-200" />
          <Step n={4} label="Results" />
        </div>
        <div className="grid grid-cols-[250px_1fr] gap-4 px-6 pb-6">
          <div className="rounded-xl border border-line bg-surface p-3.5">
            <div className="mb-2.5 flex rounded-[9px] bg-ink-100 p-[3px] text-[12.5px] text-ink-500">
              <span className="flex-1 rounded-[7px] bg-surface py-1 text-center font-medium text-ink-900 shadow-sm">
                Classification
              </span>
              <span className="flex-1 py-1 text-center">Regression</span>
              <span className="flex-1 py-1 text-center">Clustering</span>
            </div>
            <div className="mb-1.5 flex items-center gap-2 rounded-[9px] border border-ink-200 px-2.5 py-1.5 text-[13px] text-ink-400">
              <Search className={ic} aria-hidden />
              Search algorithms
            </div>
            <Group>Trees and ensembles</Group>
            <Alg name="Random Forest" on />
            <Alg name="Gradient Boosting" on />
            <Alg name="Extra Trees" />
            <Alg name="Decision Tree" />
            <Group>Linear</Group>
            <Alg name="Logistic Regression" on />
            <Alg name="Ridge Classifier" />
            <Group>Other</Group>
            <Alg name="K Neighbors" />
            <Alg name="Naive Bayes" />
            <div className="ml-2 mt-2 flex items-center gap-1.5 text-[13px] text-accent-600">
              Show more
              <ChevronDown className={ic} aria-hidden />
            </div>
          </div>
          <div className="min-w-0">
            <div className="mb-2.5 text-[12.5px] text-ink-500">3 algorithms selected</div>
            <div className="mb-2.5 rounded-xl border border-line bg-surface">
              <div className="flex items-center gap-2.5 px-3.5 py-3 text-sm font-semibold">
                <ChevronDown className={`${ic} text-ink-500`} aria-hidden />
                Random Forest
                <Toggle manual />
                <X className={`${ic} ml-auto text-ink-400`} aria-hidden />
              </div>
              <div className="border-t border-ink-100 px-3.5 pb-3 pt-1.5">
                <Param name="n_estimators" desc="Number of trees · 10–300 · default 100">
                  <Slider pct={65} value="200" />
                </Param>
                <Param name="criterion" desc="How split quality is measured">
                  <Select value="gini" />
                </Param>
                <Param name="max_depth" desc="Maximum depth · 1–11 · default unlimited">
                  <Slider pct={70} value="8" />
                </Param>
                <div className="flex items-center gap-1.5 pt-1.5 text-[13px] text-accent-600">
                  <SlidersHorizontal className={ic} aria-hidden />
                  Advanced parameters
                </div>
              </div>
            </div>
            <AutoCard name="Gradient Boosting" />
            <AutoCard name="Logistic Regression" />
            <div className="flex justify-end gap-2 pt-1.5">
              <span className="inline-flex items-center rounded-[9px] border border-ink-200 bg-surface px-3 py-1.5 text-[13px] font-medium text-ink-800">
                Cancel
              </span>
              <span className="inline-flex items-center gap-1.5 rounded-[9px] bg-accent-600 px-3 py-1.5 text-[13px] font-medium text-white shadow-sm">
                <Play className="h-3.5 w-3.5" aria-hidden />
                Train 3 algorithms
              </span>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

export function ProductPreview() {
  return (
    <section id="product" className="scroll-mt-16 py-16 md:py-20">
      <div className="mx-auto max-w-6xl px-4 sm:px-6">
        <div className="mx-auto max-w-2xl text-center">
          <div className="text-xs font-semibold uppercase tracking-wider text-accent-600">
            The product
          </div>
          <h2 className="mt-2 text-3xl font-semibold tracking-tight text-ink-900 md:text-4xl">
            Every choice is on screen.
          </h2>
          <p className="mt-4 text-ink-600">
            Pick algorithms, then tune any hyperparameter by hand or let the defaults apply
            — per algorithm.
          </p>
        </div>

        <p className="sr-only">
          Preview of the Algorithms step in the mlflow app: a list of classification
          algorithms on the left with Random Forest, Gradient Boosting and Logistic
          Regression selected, and on the right one card per algorithm, where Random Forest
          is tuned manually with sliders and the others use automatic defaults.
        </p>

        {/* The mock screen has a fixed minimum width; narrow viewports scroll it
            horizontally inside the frame instead of breaking the page layout. */}
        <div
          aria-hidden
          className="mt-12 overflow-x-auto rounded-2xl border border-ink-200 bg-surface shadow-xl"
        >
          <div className="flex items-center gap-2 border-b border-ink-200 bg-ink-50 px-4 py-3">
            <span className="block h-3 w-3 rounded-full bg-ink-300" />
            <span className="block h-3 w-3 rounded-full bg-ink-300" />
            <span className="block h-3 w-3 rounded-full bg-ink-300" />
            <span className="ml-3 truncate rounded-md bg-surface px-3 py-1 font-mono text-xs text-ink-500">
              studio.your-domain.com/pipelines/a
            </span>
          </div>
          <div className="min-w-[760px]">
            <Screen />
          </div>
        </div>
      </div>
    </section>
  );
}
