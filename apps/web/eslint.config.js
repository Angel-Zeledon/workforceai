import js from '@eslint/js';
import tseslint from '@typescript-eslint/eslint-plugin';
import tsparser from '@typescript-eslint/parser';
import reactHooks from 'eslint-plugin-react-hooks';
import reactRefresh from 'eslint-plugin-react-refresh';

/**
 * Flat ESLint config. Strict-ish but not annoying — matches pycaret-server's
 * ruff setup in spirit.
 */
export default [
  { ignores: ['dist', 'node_modules', 'src/api/schema.ts', 'src/integrations/fixtures'] },
  js.configs.recommended,
  {
    // Plain browser scripts (notebook bridge iframe code, pre-paint theme init).
    files: ['notebook-bridge/**/*.js', 'public/**/*.js'],
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: 'module',
      globals: {
        window: 'readonly',
        document: 'readonly',
        navigator: 'readonly',
        localStorage: 'readonly',
        matchMedia: 'readonly',
        setTimeout: 'readonly',
        setInterval: 'readonly',
        clearInterval: 'readonly',
        btoa: 'readonly',
        TextEncoder: 'readonly',
        clearTimeout: 'readonly',
        location: 'readonly',
        URL: 'readonly',
        fetch: 'readonly',
        Request: 'readonly',
        Response: 'readonly',
        // public/sw.js runs as a service worker.
        self: 'readonly',
        caches: 'readonly',
      },
    },
  },
  {
    files: ['**/*.{ts,tsx}'],
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: 'module',
      parser: tsparser,
      parserOptions: { ecmaFeatures: { jsx: true } },
      globals: {
        window: 'readonly',
        document: 'readonly',
        console: 'readonly',
        localStorage: 'readonly',
        fetch: 'readonly',
        WebSocket: 'readonly',
        setTimeout: 'readonly',
        clearTimeout: 'readonly',
        URL: 'readonly',
      },
    },
    plugins: {
      '@typescript-eslint': tseslint,
      'react-hooks': reactHooks,
      'react-refresh': reactRefresh,
    },
    rules: {
      ...tseslint.configs.recommended.rules,
      ...reactHooks.configs.recommended.rules,
      'react-refresh/only-export-components': ['warn', { allowConstantExport: true }],
      '@typescript-eslint/no-unused-vars': ['error', { argsIgnorePattern: '^_' }],
      '@typescript-eslint/no-explicit-any': 'off', // opinionated — escape hatches matter
      'no-undef': 'off', // TS catches this; ESLint's version is noisy with globals
      // `beforeEach(() => mock.mockReset())` returns the mock, which vitest then runs as a cleanup
      // hook, so a rejecting mock surfaces as a phantom failure. Use a block body instead.
      'no-restricted-syntax': [
        'error',
        {
          selector:
            "CallExpression[callee.name=/^(beforeEach|beforeAll)$/] > ArrowFunctionExpression[expression=true] > CallExpression[callee.property.name=/^mock/]",
          message: 'Use a block body: a returned value from beforeEach/beforeAll is run as a cleanup hook.',
        },
      ],
    },
  },
];
