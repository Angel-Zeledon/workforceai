import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { Markdown } from './Markdown';
import { parseBlocks } from './markdown.helpers';

describe('<Markdown>', () => {
  it('renders inline formatting without HTML injection', () => {
    const { container } = render(
      <Markdown source={'**bold** and *it* and `code` <img src=x onerror=alert(1)>'} />,
    );
    expect(container.querySelector('strong')?.textContent).toBe('bold');
    expect(container.querySelector('em')?.textContent).toBe('it');
    expect(container.querySelector('code')?.textContent).toBe('code');
    expect(container.querySelector('img')).toBeNull();
    expect(container.textContent).toContain('<img src=x onerror=alert(1)>');
  });

  it('links only safe URLs', () => {
    render(
      <Markdown source={'[docs](https://pycaret.org) [bad](javascript:alert(1)) https://x.dev/a.'} />,
    );
    expect(screen.getByRole('link', { name: 'docs' })).toHaveAttribute('href', 'https://pycaret.org');
    expect(screen.queryByRole('link', { name: 'bad' })).toBeNull();
    expect(screen.getByRole('link', { name: 'https://x.dev/a' })).toHaveAttribute(
      'rel',
      'noopener noreferrer',
    );
  });

  it('highlights only resolved mentions', () => {
    const { container } = render(
      <Markdown source="hi @alice and @bob, mail carol@example.com" mentions={new Set(['alice'])} />,
    );
    const marks = container.querySelectorAll('[data-mention]');
    expect(marks).toHaveLength(1);
    expect(marks[0]!.textContent).toBe('@alice');
    expect(container.textContent).toContain('@bob');
  });

  it('parses lists, quotes and code fences', () => {
    const blocks = parseBlocks('- a\n- b\n\n1. one\n\n> quoted\n\n```\nx = 1\n```\npara\nline');
    expect(blocks.map((b) => b.kind)).toEqual(['ul', 'ol', 'quote', 'code', 'p']);
    const { container } = render(<Markdown source={'- a\n- b'} />);
    expect(container.querySelectorAll('li')).toHaveLength(2);
  });
});
