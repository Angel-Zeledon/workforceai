import { AxiosError, type InternalAxiosRequestConfig } from 'axios';
import { afterEach, expect, it } from 'vitest';
import { i18n } from '@/i18n';
import { parseTrainError } from './AlgorithmsStep.helpers';

afterEach(() => void i18n.changeLanguage('en'));

it('never shows the raw text of a failed request when training cannot start', async () => {
  await i18n.changeLanguage('es');
  const config = { headers: {} } as InternalAxiosRequestConfig;
  const down = new AxiosError('Request failed with status code 502', 'ERR_BAD_RESPONSE', config, null, {
    data: '<html>Bad gateway</html>',
    status: 502,
    statusText: '',
    headers: {},
    config,
  });
  expect(parseTrainError(down)?.message).not.toContain('status code');
  expect(parseTrainError(new AxiosError('Network Error', 'ERR_NETWORK', config))?.message).toContain('conectar');
});
