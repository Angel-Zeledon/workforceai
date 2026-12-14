import { describe, expect, it, vi } from 'vitest';
import { useState } from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ConnectionFields } from './ConnectionForm';

vi.mock('@/api/endpoints', () => ({
  secretsApi: { list: () => Promise.resolve([]) },
  connectionsApi: { kinds: () => Promise.resolve({ catalogue: [] }) },
}));

function Harness({ initial = {} }: { initial?: Record<string, string> }) {
  const [values, setValues] = useState<Record<string, string>>(initial);
  const [secretId, setSecretId] = useState('');
  const [pw, setPw] = useState('');
  return (
    <QueryClientProvider client={new QueryClient()}>
      <ConnectionFields
        wsId="ws-1"
        kind="google_sheets"
        values={values}
        onValuesChange={setValues}
        secretId={secretId}
        onSecretIdChange={setSecretId}
        newPassword={pw}
        onNewPasswordChange={setPw}
      />
    </QueryClientProvider>
  );
}

describe('Google Sheets connection fields', () => {
  it('link mode: no key field, a how-to hint', () => {
    render(<Harness />);
    expect(screen.getByLabelText(/Spreadsheet/)).toBeInTheDocument();
    expect(screen.getByLabelText(/Range/)).toBeInTheDocument();
    expect(screen.queryByLabelText(/key/i, { selector: 'input[type=password], textarea' })).toBeNull();
    expect(screen.getByTestId('store-key-hint')).toHaveTextContent(/Anyone with the link/);
  });

  it('API key mode asks for the key (required) and changes the hint', () => {
    render(<Harness initial={{ auth: 'api_key' }} />);
    expect(screen.getByLabelText('Google API key (restricted to the Sheets API)')).toBeInTheDocument();
    expect(screen.getByText('A key is required for this sign-in mode.')).toBeInTheDocument();
    expect(screen.getByTestId('store-key-hint')).toHaveTextContent(/Google Sheets API/);
  });

  it('service account mode shows who to share the sheet with once a key is pasted', async () => {
    const user = userEvent.setup();
    render(<Harness initial={{ auth: 'service_account' }} />);
    const box = screen.getByLabelText('Service account JSON key');
    expect(box.tagName).toBe('TEXTAREA');
    await user.click(box);
    await user.paste('{"client_email":"bot@proj.iam.gserviceaccount.com","private_key":"x"}');
    expect(screen.getByTestId('sheets-share-with')).toHaveTextContent(
      'Share the sheet with bot@proj.iam.gserviceaccount.com as Viewer',
    );
  });

  it('warns when the pasted key has no service account e-mail', async () => {
    const user = userEvent.setup();
    render(<Harness initial={{ auth: 'service_account' }} />);
    await user.click(screen.getByLabelText('Service account JSON key'));
    await user.paste('hello');
    expect(screen.getByTestId('sheets-share-with')).toHaveTextContent(/does not look like/);
  });
});
