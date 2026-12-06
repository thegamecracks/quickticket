import { defineConfig } from '@rsbuild/core';
import { pluginReact } from '@rsbuild/plugin-react';
import { pluginTailwindcss } from '@rsbuild/plugin-tailwindcss';

// https://rsbuild.rs/guide/configuration/rsbuild
export default defineConfig(({ env }) => ({
  html: {
    template: './index.html',
  },
  plugins: [pluginReact(), pluginTailwindcss()],
  server: {
    port: env === 'development' ? 5173 : 4173,
  },
  source: {
    entry: {
      index: './src/main.tsx',
    },
  },
}));
