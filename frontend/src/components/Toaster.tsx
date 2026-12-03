import type { CSSProperties } from 'react';
import { useEffect, useState } from 'react';
import { Toaster as SonnerToaster, type ToasterProps } from 'sonner';

/**
 * Sonner's palette as CSS variables, repointed at daisyUI theme colors so
 * toasts follow the active `data-theme`. Inline styles beat sonner's
 * stylesheet defaults, and the daisyUI variables resolve on the portal's
 * <body> because `data-theme` lives on <html>.
 */
const daisyThemeVars = {
  '--normal-bg': 'var(--color-base-100)',
  '--normal-border': 'var(--color-base-200)',
  '--normal-text': 'var(--color-base-content)',
  '--border-radius': 'var(--radius-box)',
  '--error-bg': 'var(--color-error)',
  '--error-border': 'var(--color-error)',
  '--error-text': 'var(--color-error-content)',
  '--success-bg': 'var(--color-success)',
  '--success-border': 'var(--color-success)',
  '--success-text': 'var(--color-success-content)',
  '--warning-bg': 'var(--color-warning)',
  '--warning-border': 'var(--color-warning)',
  '--warning-text': 'var(--color-warning-content)',
  '--info-bg': 'var(--color-info)',
  '--info-border': 'var(--color-info)',
  '--info-text': 'var(--color-info-content)',
} as CSSProperties;

/** daisyUI publishes each theme's scheme as `color-scheme` on the root element. */
function readScheme(): 'light' | 'dark' {
  return getComputedStyle(document.documentElement).colorScheme === 'dark' ? 'dark' : 'light';
}

/**
 * Sonner hardcodes a few light/dark values (description color, close-button
 * hover) behind its `theme` prop instead of reading CSS variables, so track
 * the active daisyUI scheme instead of hardcoding which themes are dark.
 */
function useColorScheme(): 'light' | 'dark' {
  const [scheme, setScheme] = useState(readScheme);

  useEffect(() => {
    const observer = new MutationObserver(() => setScheme(readScheme()));
    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['data-theme'],
    });
    return () => observer.disconnect();
  }, []);

  return scheme;
}

/** App-wide toast notifications; fire from anywhere with `toast()` from `sonner`. */
export function Toaster(props: ToasterProps) {
  return (
    <SonnerToaster richColors position="bottom-right" theme={useColorScheme()} style={daisyThemeVars} {...props} />
  );
}
