import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
// i18n first: it initialises synchronously before any component renders.
import '@/i18n';
// Before the router starts listening: pages with unsaved work ask on Back.
import '@/hooks/popGuard';
import App from './App';
import '@fontsource-variable/geist';
import '@fontsource-variable/geist-mono';
import './index.css';
import { initTheme } from '@/state/uiPrefs';
import { registerServiceWorker } from '@/pwa/register';

// Apply the persisted theme (light | dark | system) before the first render,
// and keep following the OS and the theme picker.
initTheme();
// Installable app: service worker (production only) + install events.
registerServiceWorker();

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      // Don't refetch on every focus — this is a tool, not a social feed.
      refetchOnWindowFocus: false,
      retry: 1,
      staleTime: 30_000,
    },
  },
});

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
