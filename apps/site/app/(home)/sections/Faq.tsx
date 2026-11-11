import { ChevronDown } from 'lucide-react';

const FAQS = [
  {
    q: 'Is it free?',
    a: 'Yes. PyCaret Studio is open source, and you host it yourself.',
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
    <section className="border-t border-ink-100 bg-white py-16 md:py-24">
      <div className="mx-auto max-w-3xl px-6">
        <h2 className="text-center text-3xl font-semibold tracking-tight text-ink-900 md:text-4xl">
          Frequently asked questions
        </h2>
        <div className="mt-10 divide-y divide-ink-100 rounded-xl border border-[#ececef] bg-white">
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
