import Link from 'next/link';
import { ArrowRight } from 'lucide-react';

import { CodeBlock } from '@/components/CodeBlock';

const CODE = `from pycaret.classification import ClassificationExperiment
from pycaret.datasets import get_data

# Sample dataset.
data = get_data("juice")

# Set up an experiment + compare 12 models.
exp = ClassificationExperiment(target="Purchase").fit(data)
top = exp.compare_models(n_select=3)

# Tune the winner. Pipeline-in / Pipeline-out.
tuned = exp.tune_model(top.best, n_iter=20)

# Deploy.
pipeline = exp.finalize_model(tuned.pipeline).pipeline
exp.save_model(pipeline, "production-juice-model")`;

export function ForDevelopers() {
  return (
    <section className="py-16 md:py-24">
      <div className="mx-auto max-w-6xl px-6">
        <div className="grid items-center gap-12 md:grid-cols-2 md:gap-16">
          <div className="min-w-0">
            <div className="text-xs font-semibold uppercase tracking-wider text-accent-600">
              For developers
            </div>
            <h2 className="mt-2 text-3xl font-semibold tracking-tight text-ink-900 md:text-4xl">
              Prefer code? The same engine is a Python library.
            </h2>
            <p className="mt-4 text-ink-600">
              PyCaret Studio is built on the open-source PyCaret engine. Use it directly
              from a notebook or a script with the same algorithms and pipelines.
            </p>
            <Link
              href="/docs/getting-started/installation"
              className="mt-6 inline-flex items-center gap-2 text-sm font-medium text-accent-600 hover:text-accent-700"
            >
              Read the docs
              <ArrowRight className="h-4 w-4" aria-hidden />
            </Link>
          </div>
          <div className="min-w-0">
            <CodeBlock language="python" code={CODE} />
          </div>
        </div>
      </div>
    </section>
  );
}
