import { useRef, useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Dialog } from './Dialog';

function Harness({
  onClose,
  body,
  description,
  withFocusRef = false,
}: {
  onClose?: () => void;
  body?: React.ReactNode;
  description?: string;
  withFocusRef?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const focusRef = useRef<HTMLButtonElement>(null);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>
        Open
      </button>
      <Dialog
        open={open}
        onClose={() => {
          onClose?.();
          setOpen(false);
        }}
        title="Edit thing"
        description={description}
        initialFocusRef={withFocusRef ? focusRef : undefined}
        footer={
          <>
            <button type="button">Cancel</button>
            <button type="button" ref={focusRef}>
              Save
            </button>
          </>
        }
      >
        {body ?? (
          <>
            <input aria-label="Name" />
            <input aria-label="Email" />
          </>
        )}
      </Dialog>
    </>
  );
}

describe('Dialog accessibility', () => {
  it('is named by its title and described by its description', async () => {
    const user = userEvent.setup();
    render(<Harness description="Change the name." />);
    await user.click(screen.getByRole('button', { name: 'Open' }));
    const dialog = screen.getByRole('dialog', { name: 'Edit thing' });
    expect(dialog).toHaveAttribute('aria-modal', 'true');
    expect(dialog).toHaveAccessibleDescription('Change the name.');
  });

  it('moves focus to the first field on open', async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(screen.getByRole('button', { name: 'Open' }));
    expect(screen.getByLabelText('Name')).toHaveFocus();
  });

  it('honours initialFocusRef', async () => {
    const user = userEvent.setup();
    render(<Harness withFocusRef />);
    await user.click(screen.getByRole('button', { name: 'Open' }));
    expect(screen.getByRole('button', { name: 'Save' })).toHaveFocus();
  });

  it('focuses the panel when the body has nothing focusable', async () => {
    const user = userEvent.setup();
    function Bare() {
      const [open, setOpen] = useState(true);
      return (
        <Dialog open={open} onClose={() => setOpen(false)} title="Info">
          <p>Read only.</p>
        </Dialog>
      );
    }
    render(<Bare />);
    expect(screen.getByRole('dialog', { name: 'Info' })).toHaveFocus();
    // Tab from the panel lands on the only tabbable control (close).
    await user.tab();
    expect(screen.getByRole('button', { name: 'Close dialog' })).toHaveFocus();
  });

  it('traps Tab and Shift+Tab inside the dialog', async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(screen.getByRole('button', { name: 'Open' }));
    const dialog = within(screen.getByRole('dialog'));
    expect(screen.getByLabelText('Name')).toHaveFocus();
    await user.tab();
    expect(screen.getByLabelText('Email')).toHaveFocus();
    await user.tab();
    expect(dialog.getByRole('button', { name: 'Cancel' })).toHaveFocus();
    await user.tab();
    expect(dialog.getByRole('button', { name: 'Save' })).toHaveFocus();
    // Wraps from the last control to the first (the close button).
    await user.tab();
    expect(dialog.getByRole('button', { name: 'Close dialog' })).toHaveFocus();
    // And back.
    await user.tab({ shift: true });
    expect(dialog.getByRole('button', { name: 'Save' })).toHaveFocus();
    // The opener behind the overlay is never reached.
    expect(screen.getByRole('button', { name: 'Open', hidden: true })).not.toHaveFocus();
  });

  it('closes on Escape and returns focus to the opener', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(<Harness onClose={onClose} />);
    const opener = screen.getByRole('button', { name: 'Open' });
    await user.click(opener);
    await user.keyboard('{Escape}');
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(opener).toHaveFocus();
  });

  it('returns focus to the opener after the close button', async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const opener = screen.getByRole('button', { name: 'Open' });
    await user.click(opener);
    await user.click(screen.getByRole('button', { name: 'Close dialog' }));
    expect(opener).toHaveFocus();
  });

  it('closes only the topmost of two stacked dialogs on Escape', async () => {
    const user = userEvent.setup();
    const outerClose = vi.fn();
    function Stacked() {
      const [outer, setOuter] = useState(true);
      const [inner, setInner] = useState(false);
      return (
        <Dialog
          open={outer}
          onClose={() => {
            outerClose();
            setOuter(false);
          }}
          title="Outer"
        >
          <button type="button" onClick={() => setInner(true)}>
            Open inner
          </button>
          <Dialog open={inner} onClose={() => setInner(false)} title="Inner">
            <input aria-label="Inner field" />
          </Dialog>
        </Dialog>
      );
    }
    render(<Stacked />);
    const openInner = screen.getByRole('button', { name: 'Open inner' });
    await user.click(openInner);
    expect(screen.getByLabelText('Inner field')).toHaveFocus();
    // Distinct ids for the two titles.
    const outer = screen.getByRole('dialog', { name: 'Outer', hidden: true });
    const inner = screen.getByRole('dialog', { name: 'Inner' });
    expect(outer.getAttribute('aria-labelledby')).not.toBe(inner.getAttribute('aria-labelledby'));

    await user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog', { name: 'Inner' })).not.toBeInTheDocument();
    expect(screen.getByRole('dialog', { name: 'Outer' })).toBeInTheDocument();
    expect(outerClose).not.toHaveBeenCalled();
    expect(openInner).toHaveFocus();

    await user.keyboard('{Escape}');
    expect(outerClose).toHaveBeenCalledTimes(1);
  });

  it('does not steal focus back to the first field when the parent re-renders', async () => {
    const user = userEvent.setup();
    function Typing() {
      const [value, setValue] = useState('');
      return (
        // Inline onClose: a new identity on every render.
        <Dialog open onClose={() => undefined} title="Typing">
          <input aria-label="First" />
          <input aria-label="Second" value={value} onChange={(e) => setValue(e.target.value)} />
        </Dialog>
      );
    }
    render(<Typing />);
    await user.click(screen.getByLabelText('Second'));
    await user.keyboard('abc');
    expect(screen.getByLabelText('Second')).toHaveFocus();
    expect(screen.getByLabelText('Second')).toHaveValue('abc');
  });
});
