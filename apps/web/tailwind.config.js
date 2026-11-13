/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  // Light theme by default. We keep the `class` strategy in case we
  // re-introduce a dark toggle later, but no `dark` class is set on
  // <html>, so dark variants are inert today.
  darkMode: 'class',
  theme: {
    extend: {
      // Neutral grayscale, ascending. Modeled after Tailwind's `zinc`
      // scale — analytical, calm, plays well with one accent.
      //
      // Convention: low number = light surface, high number = dark text.
      colors: {
        // App background behind cards (matches index.css body).
        canvas: '#f7f7f8',
        ink: {
          50:  '#fafafa', // page background (off-white)
          100: '#f4f4f5', // sidebar / subtle surfaces / hover backgrounds
          200: '#e4e4e7', // borders, dividers
          300: '#d4d4d8', // stronger borders, disabled outlines
          400: '#a1a1aa', // placeholder, very muted text
          500: '#71717a', // muted body text, hint text
          600: '#52525b', // secondary text, icons
          700: '#3f3f46', // default body text
          800: '#27272a', // headings, strong text
          900: '#18181b', // sharpest text (rare; usually 800 is enough)
          950: '#09090b', // logo / max contrast brand surfaces
        },
        // Brand accent: Tailwind `blue` scale. accent-600 is the primary action colour.
        accent: {
          50:  '#eff6ff',
          100: '#dbeafe',
          200: '#bfdbfe',
          300: '#93c5fd',
          400: '#60a5fa',
          500: '#3b82f6',
          600: '#2563eb', // primary action
          700: '#1d4ed8',
          800: '#1e40af',
          900: '#1e3a8a',
          950: '#172554',
        },
        // Semantic scales: full Tailwind `emerald` / `red` / `amber` so every
        // shade (e.g. text-danger-700, dark:text-danger-300, ring-warn-200)
        // resolves. 50/500/600 are the original values.
        success: {
          50:  '#ecfdf5',
          100: '#d1fae5',
          200: '#a7f3d0',
          300: '#6ee7b7',
          400: '#34d399',
          500: '#10b981',
          600: '#059669',
          700: '#047857',
          800: '#065f46',
          900: '#064e3b',
          950: '#022c22',
        },
        danger: {
          50:  '#fef2f2',
          100: '#fee2e2',
          200: '#fecaca',
          300: '#fca5a5',
          400: '#f87171',
          500: '#ef4444',
          600: '#dc2626',
          700: '#b91c1c',
          800: '#991b1b',
          900: '#7f1d1d',
          950: '#450a0a',
        },
        warn: {
          50:  '#fffbeb',
          100: '#fef3c7',
          200: '#fde68a',
          300: '#fcd34d',
          400: '#fbbf24',
          500: '#f59e0b',
          600: '#d97706',
          700: '#b45309',
          800: '#92400e',
          900: '#78350f',
          950: '#451a03',
        },
      },
      fontFamily: {
        sans: ['"Geist Variable"', 'system-ui', 'sans-serif'],
        mono: ['"Geist Mono Variable"', 'ui-monospace', 'monospace'],
      },
      backgroundImage: {
        brand: 'linear-gradient(135deg, #2563eb, #06b6d4)',
      },
      maxWidth: {
        form: '32rem',
      },
      boxShadow: {
        // Subtle elevation for cards, popovers. No heavy shadows.
        'soft-1': '0 1px 2px 0 rgb(0 0 0 / 0.04)',
        'soft-2': '0 1px 3px 0 rgb(0 0 0 / 0.06), 0 1px 2px -1px rgb(0 0 0 / 0.06)',
        'soft-3': '0 4px 6px -1px rgb(0 0 0 / 0.06), 0 2px 4px -2px rgb(0 0 0 / 0.06)',
      },
    },
  },
  plugins: [],
};
