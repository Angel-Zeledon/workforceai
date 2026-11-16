import '@testing-library/jest-dom/vitest';

// jsdom has no layout: its window.scrollTo only logs "Not implemented".
// Route changes scroll to the top (ScrollToTop), so stub it once here.
Object.defineProperty(globalThis, 'scrollTo', { value: () => {}, writable: true, configurable: true });
