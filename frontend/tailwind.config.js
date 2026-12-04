import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

/**
 * Two design worlds share this config (see PRODUCT.md and .impeccable/surfaces).
 *  - Portal (the lure): FinCore console. Drenched pine sidebar, warm neutral workspace, one lime highlight. Public Sans.
 *  - Dashboard (defender): the board. Slate-blue ground, cool-white flight strips, signal amber. Barlow.
 */
/** @type {import('tailwindcss').Config} */
export default {
  content: [path.resolve(__dirname, 'src/**/*.{js,jsx,html}')],
  theme: {
    extend: {
      fontFamily: {
        sans: ['"Public Sans Variable"', 'system-ui', 'Segoe UI', 'sans-serif'],
        mono: ['"JetBrains Mono"', 'ui-monospace', 'SFMono-Regular', 'Menlo', 'Consolas', 'monospace'],
        // Dashboard: Bitcount Single everywhere. Headings use Modern Cyber Tech once its file is added
        // (frontend/src/fonts/); until then they fall through to Bitcount.
        board: ['"Bitcount Single Variable"', 'system-ui', 'Segoe UI', 'sans-serif'],
        boardc: ['"Modern Cyber Tech"', '"Bitcount Single Variable"', 'system-ui', 'sans-serif'],
      },
      colors: {
        // --- portal
        pine: { 950: '#072e25', 900: '#0b3d32', 800: '#0e4d3f', 700: '#14614f', 600: '#1b7a64' },
        mist: { DEFAULT: '#e3efe9', 2: '#a9c7bb' },
        lime: { DEFAULT: '#c8e86b', dark: '#a9cc45' },
        work: { DEFAULT: '#f4f5f2', 2: '#eceee9' },
        line: '#dfe3dc',
        ink: { DEFAULT: '#17231f', 2: '#4a5a53', 3: '#5f6e67' },
        state: { ok: '#1a7f4b', bad: '#b42318', warn: '#a15c07' },
        // --- dashboard
        // Theme-aware: the values live in src/dashboard/theme.css (light and dark). Names are kept from the first
        // dashboard: deck = surfaces, cloud = text, hi = strongest text, strip = cards, sig = signal text and lines,
        // fill = solid signal chips.
        deck: {
          900: 'rgb(var(--deck-900) / <alpha-value>)',
          800: 'rgb(var(--deck-800) / <alpha-value>)',
          700: 'rgb(var(--deck-700) / <alpha-value>)',
          600: 'rgb(var(--deck-600) / <alpha-value>)',
          500: 'rgb(var(--deck-500) / <alpha-value>)',
        },
        cloud: {
          DEFAULT: 'rgb(var(--cloud) / <alpha-value>)',
          2: 'rgb(var(--cloud-2) / <alpha-value>)',
          3: 'rgb(var(--cloud-3) / <alpha-value>)',
        },
        hi: 'rgb(var(--hi) / <alpha-value>)',
        strip: {
          DEFAULT: 'rgb(var(--strip) / <alpha-value>)',
          2: 'rgb(var(--strip-2) / <alpha-value>)',
          hover: 'rgb(var(--strip-hover) / <alpha-value>)',
          edge: 'rgb(var(--strip-edge) / <alpha-value>)',
          ink: '#101826',
          ink2: '#44546a',
        },
        sig: {
          amber: 'rgb(var(--sig-amber) / <alpha-value>)',
          bot: 'rgb(var(--sig-bot) / <alpha-value>)',
          human: 'rgb(var(--sig-human) / <alpha-value>)',
          ok: 'rgb(var(--sig-ok) / <alpha-value>)',
          ai: 'rgb(var(--sig-ai) / <alpha-value>)',
        },
        // Case file paper (warm; charcoal in dark). Always light when printed.
        paper: {
          DEFAULT: 'rgb(var(--paper) / <alpha-value>)',
          2: 'rgb(var(--paper-2) / <alpha-value>)',
          ink: 'rgb(var(--paper-ink) / <alpha-value>)',
          ink2: 'rgb(var(--paper-ink2) / <alpha-value>)',
          edge: 'rgb(var(--paper-edge) / <alpha-value>)',
        },
        stamp: 'rgb(var(--stamp) / <alpha-value>)',
        // Solid chips always carry dark ink text, so they keep the same bright value in both themes.
        fill: { amber: '#ffb938', bot: '#ff6a4d', human: '#5cb2ff', ok: '#4fd69c', ai: '#b9a2ff' },
      },
      keyframes: {
        sprung: {
          '0%': { backgroundColor: 'rgba(255,185,56,0.22)' },
          '100%': { backgroundColor: 'rgba(255,185,56,0)' },
        },
      },
      animation: { sprung: 'sprung 2.4s ease-out forwards' },
    },
  },
  plugins: [],
};
