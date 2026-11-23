import { afterEach, describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { i18n } from '@/i18n';
import { FailureNote } from './FailureNote';

afterEach(async () => {
  await i18n.changeLanguage('en');
});

describe('FailureNote', () => {
  it('shows a Spanish headline and keeps the Python text under technical details', async () => {
    await i18n.changeLanguage('es');
    render(
      <FailureNote
        error="MemoryError: Unable to allocate 3.2 GiB"
        code="failure_out_of_memory"
        params={{}}
      />,
    );
    expect(screen.getByText('La máquina se quedó sin memoria.')).toBeInTheDocument();
    expect(screen.getByText('Detalles técnicos')).toBeInTheDocument();
    expect(screen.getByText(/MemoryError: Unable to allocate/)).toBeInTheDocument();
  });

  it('interpolates params and falls back to the raw text for unknown or missing codes', async () => {
    await i18n.changeLanguage('es');
    const { rerender } = render(
      <FailureNote error="2 of 5 trials failed" code="failure_trials_failed" params={{ failed: 2, total: 5 }} />,
    );
    expect(screen.getByText('Modelos con error: 2 de 5.')).toBeInTheDocument();
    rerender(<FailureNote error="Boom from a newer API" code="failure_from_the_future" />);
    expect(screen.getByText('Boom from a newer API')).toBeInTheDocument();
    rerender(<FailureNote error="ValueError: x" />);
    expect(screen.getByText('ValueError: x')).toBeInTheDocument();
    rerender(<FailureNote error={null} fallback="No hay mensaje" />);
    expect(screen.getByText('No hay mensaje')).toBeInTheDocument();
  });

  it('prefers an engine code (errors:codes) over the raw text and keeps the raw text as details', async () => {
    await i18n.changeLanguage('es');
    render(<FailureNote error="PyCaretError: metric 'xyz'" code="metric_unknown" params={{ metric: 'xyz' }} />);
    expect(screen.getByText('La métrica "xyz" no está disponible para esta tarea.')).toBeInTheDocument();
    expect(screen.getByText(/PyCaretError: metric 'xyz'/)).toBeInTheDocument();
  });
});
