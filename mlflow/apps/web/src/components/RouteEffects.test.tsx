import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { Link, MemoryRouter, useNavigate } from 'react-router-dom';
import { DocumentTitle, ScrollToTop } from './RouteEffects';
import { titleKeyFor } from '@/routeTitles';
import { APP_NAME, SITE_URL, TITLE_BRAND, documentTitle } from '@/config';
import { setLanguage } from '@/i18n';

function Back() {
  const nav = useNavigate();
  return (
    <button type="button" onClick={() => nav(-1)}>
      back
    </button>
  );
}

function harness(path = '/a') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <ScrollToTop />
      <DocumentTitle />
      <Link to="/account">go</Link>
      <Back />
    </MemoryRouter>,
  );
}

describe('config', () => {
  it('defaults the brand and the marketing site', () => {
    expect(APP_NAME).toBe('mymlflow');
    expect(SITE_URL).toBe('https://mymlflow.com');
    expect(documentTitle('Runs')).toBe('Runs · Mymlflow');
    expect(documentTitle()).toBe('Mymlflow');
  });
});

describe('titleKeyFor', () => {
  it.each([
    ['/', 'app.pageTitles.workspaces'],
    ['/login', 'app.pageTitles.signIn'],
    ['/workspaces/w1', 'app.pageTitles.home'],
    ['/workspaces/w1/projects', 'app.pageTitles.projects'],
    ['/workspaces/w1/settings', 'app.pageTitles.settings'],
    ['/workspaces/w1/settings/integrations', 'app.pageTitles.settings'],
    ['/workspaces/w1/projects/p1/experiments/new', 'app.pageTitles.newExperiment'],
    ['/workspaces/w1/projects/p1/experiments/e1', 'app.pageTitles.experiment'],
    ['/workspaces/w1/datasets/d1/profile', 'app.pageTitles.dataProfile'],
    ['/runs/r1', 'app.pageTitles.run'],
    ['/runs/r1/trials/t1', 'app.pageTitles.trial'],
    ['/nope', 'app.pageTitles.notFound'],
  ])('%s -> %s', (path, key) => {
    expect(titleKeyFor(path)).toBe(key);
  });
});

describe('<DocumentTitle>', () => {
  afterEach(async () => {
    await act(() => setLanguage('en'));
  });

  it('updates on navigation and on language change', async () => {
    harness('/login');
    expect(document.title).toBe(`Sign in · ${TITLE_BRAND}`);
    fireEvent.click(screen.getByRole('link', { name: 'go' }));
    expect(document.title).toBe(`Account · ${TITLE_BRAND}`);
    await act(() => setLanguage('es'));
    expect(document.title).toBe(`Cuenta · ${TITLE_BRAND}`);
  });
});

describe('<ScrollToTop>', () => {
  it('scrolls to the top on a new page, not on the first load or on Back', () => {
    const spy = vi.spyOn(window, 'scrollTo');
    harness('/a');
    expect(spy).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('link', { name: 'go' }));
    expect(spy).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: 'back' }));
    expect(spy).toHaveBeenCalledTimes(1);
    spy.mockRestore();
  });
});
