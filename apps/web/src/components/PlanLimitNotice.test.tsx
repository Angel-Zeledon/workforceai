import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { AxiosError, AxiosHeaders } from 'axios';
import { PlanLimitNotice } from './PlanLimitNotice';
import { planLimitFromError } from '@/api/planLimit';

function axiosError(status: number, detail: unknown): AxiosError {
  const config = { headers: new AxiosHeaders() };
  return new AxiosError('Request failed', 'ERR_BAD_REQUEST', config, null, {
    status,
    statusText: '',
    headers: {},
    config,
    data: { detail },
  });
}

const LIMIT = {
  code: 'plan_limit',
  limit: 'members',
  current: 3,
  max: 3,
  plan: 'evaluation',
  message: 'Limit reached — Members: 3 of 3 on the Evaluation plan. Ask sales@mlflow.es for a license.',
};

describe('planLimitFromError', () => {
  it('recognises only 402 plan_limit details', () => {
    expect(planLimitFromError(axiosError(402, LIMIT))?.limit).toBe('members');
    expect(planLimitFromError(axiosError(403, LIMIT))).toBeNull();
    expect(planLimitFromError(axiosError(402, 'payment required'))).toBeNull();
    expect(planLimitFromError(new Error('boom'))).toBeNull();
  });
});

describe('<PlanLimitNotice>', () => {
  it('shows the limit message with the limits page and a way to buy a license', () => {
    render(
      <MemoryRouter>
        <PlanLimitNotice error={axiosError(402, LIMIT)} workspaceId="ws-1" />
      </MemoryRouter>,
    );
    expect(screen.getByRole('alert')).toHaveTextContent('Limit reached');
    expect(screen.getByRole('link', { name: /see your limits/i })).toHaveAttribute(
      'href',
      '/workspaces/ws-1/billing',
    );
    expect(screen.getByRole('link', { name: 'Buy a license' })).toHaveAttribute(
      'href',
      'mailto:sales@mlflow.es',
    );
    expect(screen.queryByText(/upgrade/i)).not.toBeInTheDocument();
  });

  it('falls back to the plain error text', () => {
    render(
      <MemoryRouter>
        <PlanLimitNotice error={axiosError(404, 'no user with that email')} workspaceId="ws-1" />
      </MemoryRouter>,
    );
    expect(screen.getByRole('alert')).toHaveTextContent('no user with that email');
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
  });
});
