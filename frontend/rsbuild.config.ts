import { defineConfig } from '@rsbuild/core';
import { pluginReact } from '@rsbuild/plugin-react';
import { pluginTailwindcss } from '@rsbuild/plugin-tailwindcss';

// https://rsbuild.rs/guide/configuration/rsbuild
export default defineConfig({
  html: {
    template: './index.html',
  },
  plugins: [pluginReact(), pluginTailwindcss()],
  server: {
    port: 5173,
  },
  source: {
    entry: {
      index: './src/main.tsx',
    },
  },
});
