import type { ReactNode } from 'react';
import { HelpTip, type HelpId } from '@/components/ui/HelpTip';

interface BaseProps {
  help: HelpId;
  children: ReactNode;
}

/** A label that points at a control elsewhere by id (`htmlFor`); `children` is the label text. */
interface ForProps extends BaseProps {
  htmlFor: string;
  label?: undefined;
  className?: undefined;
}

/** A label that wraps its control: `label` is the text, `children` the control. */
interface WrapProps extends BaseProps {
  label: ReactNode;
  className?: string;
  htmlFor?: undefined;
}

export type HelpLabelProps = ForProps | WrapProps;

/**
 * A form label with its "?" beside it. The "?" is always a sibling of the
 * `<label>`, never inside it, so a label lookup (or a screen reader reading the
 * field's name) never picks up the tip button.
 *
 * - `htmlFor` form: `<HelpLabel htmlFor="x" help="...">Text</HelpLabel>`.
 * - wrapping form: `<HelpLabel label="Text" help="...">{control}</HelpLabel>`.
 *   The `<label>` uses `display: contents` so its text and control take part in
 *   the outer flex row and the "?" can be placed right after the text.
 */
export function HelpLabel(props: HelpLabelProps) {
  if (props.htmlFor !== undefined) {
    return (
      <div className="mb-1.5 flex items-center gap-1">
        <label className="field !mb-0" htmlFor={props.htmlFor}>
          {props.children}
        </label>
        <HelpTip id={props.help} />
      </div>
    );
  }
  return (
    <div className={`${props.className ?? ''} flex flex-wrap items-center gap-x-1`}>
      <label className="contents">
        <span className="order-1">{props.label}</span>
        <span className="order-3 block w-full">{props.children}</span>
      </label>
      <span className="order-2">
        <HelpTip id={props.help} />
      </span>
    </div>
  );
}
