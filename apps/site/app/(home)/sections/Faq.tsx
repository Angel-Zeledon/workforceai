import { ChevronDown } from 'lucide-react';

const FAQS = [
  {
    q: 'How much does it cost?',
    a: 'The platform license is $20,000 (USD). Contact our sales team at sales@mlflow.es to purchase it.',
  },
  {
    q: 'How do I get access?',
    a: 'Contact sales. Existing customers can sign in from the header.',
  },
  {
    q: 'Where is my data stored?',
    a: 'On your own server, database and object storage. Nothing is sent to us.',
  },
  {
    q: 'Do I need to know Python?',
    a: 'No. The code export is optional.',
  },
  {
    q: 'Which algorithms are available?',
    a: 'All the algorithms that the installed engine provides, for each task.',
  },
] as const;

export function Faq() {
  return (
    <section id="faq" className="scroll-mt-16 border-t border-ink-100 bg-canvas py-16 md:py-20">
      <div className="mx-auto max-w-3xl px-4 sm:px-6">
        <h2 className="text-center text-3xl font-semibold tracking-tight text-ink-900 md:text-4xl">
          Frequently asked questions
        </h2>
        <div className="mt-10 divide-y divide-ink-100 rounded-xl border border-line bg-surface">
          {FAQS.map((f) => (
            <details key={f.q} className="group px-5 py-4">
              <summary className="flex cursor-pointer list-none items-center justify-between gap-4 text-base font-medium text-ink-900 [&::-webkit-details-marker]:hidden">
                {f.q}
                <ChevronDown
                  className="h-4 w-4 shrink-0 text-ink-500 transition-transform group-open:rotate-180"
                  aria-hidden
                />
              </summary>
              <p className="mt-3 text-sm leading-relaxed text-ink-600">{f.a}</p>
            </details>
          ))}
        </div>
      </div>
    </section>
  );
}
