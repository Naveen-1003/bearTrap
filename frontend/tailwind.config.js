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
        board: ['Barlow', 'system-ui', 'Segoe UI', 'sans-serif'],
        boardc: ['"Barlow Semi Condensed"', 'Barlow', 'system-ui', 'sans-serif'],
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
        deck: { 900: '#111925', 800: '#172131', 700: '#1f2b3e', 600: '#2c3b52', 500: '#3d4f6a' },
        cloud: { DEFAULT: '#eef3f9', 2: '#b4c1d1', 3: '#8b9bb0' },
        strip: { DEFAULT: '#e8edf3', 2: '#d5dde8', ink: '#101826', ink2: '#44546a' },
        sig: { amber: '#ffb938', bot: '#ff6a4d', human: '#5cb2ff', ok: '#4fd69c', ai: '#b9a2ff' },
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
