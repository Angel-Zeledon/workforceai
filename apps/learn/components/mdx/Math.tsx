/**
 * Math for lessons, rendered to HTML at build time with KaTeX (no client JS).
 *
 *   Inline:  the loss <M tex="\hat{y} - y" /> is ...
 *   Block:   <MathBlock tex="\text{MSE} = \frac{1}{n}\sum_i (y_i - \hat{y}_i)^2" />
 *
 * JSX attribute strings keep backslashes literally, so TeX is written as-is.
 * An invalid formula fails the build (throwOnError) instead of shipping red text.
 * Learn-only (apps/learn): the docs do not need math.
 */
import katex from 'katex';

function render(tex: string, displayMode: boolean): string {
  return katex.renderToString(tex, { displayMode, throwOnError: true, output: 'htmlAndMathml', strict: 'ignore' });
}

export function M({ tex }: { tex: string }) {
  return <span className="lesson-math-inline" dangerouslySetInnerHTML={{ __html: render(tex, false) }} />;
}

export function MathBlock({ tex }: { tex: string }) {
  return <div className="lesson-math-block" dangerouslySetInnerHTML={{ __html: render(tex, true) }} />;
}
