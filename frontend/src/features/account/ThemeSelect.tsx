import { CheckIcon, ChevronDownIcon } from '@heroicons/react/24/solid';
import { useEffect, useRef, useState } from 'react';
import { themeChange } from 'theme-change';
import { THEME_STORAGE_KEY, THEMES } from './themes';

const savedTheme = () => localStorage.getItem(THEME_STORAGE_KEY) ?? '';

/**
 * Theme picker.
 *
 * Each row is a `data-set-theme` button, so theme-change applies the theme and
 * persists it — the React state here only drives the trigger label, the active
 * row and the open/closed panel.
 *
 * The rows stay mounted while the panel is hidden so theme-change can find them
 * when `themeChange(false)` scans the DOM on mount.
 *
 * Every row carries its own `data-theme`, so daisyUI defines that theme's
 * variables on the row itself: the row paints in the theme it offers, and the
 * swatches show that theme's palette.
 */
export default function ThemeSelect() {
  const [open, setOpen] = useState(false);
  const [filter, setFilter] = useState('');
  const [current, setCurrent] = useState(savedTheme);
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    // `false` = the controls are already mounted, scan the DOM now.
    themeChange(false);
  }, []);

  // Close on outside click / Escape.
  useEffect(() => {
    if (!open) return;

    const onPointerDown = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false);
    };

    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);

    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [open]);

  const query = filter.trim().toLowerCase();
  const matches = THEMES.filter((theme) => theme.label.toLowerCase().includes(query));
  const selectedLabel = THEMES.find((theme) => theme.id === current)?.label ?? 'System default';

  const close = () => {
    setOpen(false);
    setFilter('');
  };

  return (
    <div ref={rootRef} className="relative">
      <button
        id="theme"
        type="button"
        className="flex w-full items-center justify-between gap-3 rounded-lg border border-base-300 bg-base-100 px-3 py-2.5 text-left text-sm transition-colors hover:border-base-content/30 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
        aria-haspopup="true"
        aria-expanded={open}
        aria-controls="theme-menu"
        onClick={() => setOpen((previous) => !previous)}
      >
        <span className="flex min-w-0 items-center gap-2">
          <span className="font-medium text-base-content">{selectedLabel}</span>
        </span>

        <ChevronDownIcon className={`size-4 shrink-0 transition-transform ${open ? 'rotate-180' : ''}`} aria-hidden />
      </button>

      <div
        id="theme-menu"
        className={`absolute z-50 mt-2 w-full overflow-hidden rounded-xl border border-base-300 bg-base-200 shadow-lg ${
          open ? '' : 'hidden'
        }`}
      >
        <div className="border-b border-base-300 p-2">
          <input
            type="text"
            className="input input-bordered input-sm w-full"
            placeholder="Find a theme..."
            aria-label="Find a theme"
            value={filter}
            onChange={(event) => setFilter(event.target.value)}
          />
        </div>

        <div className="max-h-72 space-y-1.5 overflow-y-auto p-2">
          <button
            type="button"
            data-set-theme=""
            className={`flex w-full items-center gap-3 rounded-lg border bg-base-100 px-3 py-2 text-left transition-colors hover:bg-base-300 ${
              current ? 'border-base-300' : 'border-primary ring-1 ring-primary'
            }`}
            onClick={() => {
              setCurrent('');
              close();
            }}
          >
            <span className="flex gap-1" aria-hidden>
              <span className="size-2.5 rounded-full bg-base-300" />
              <span className="size-2.5 rounded-full bg-base-content/40" />
              <span className="size-2.5 rounded-full bg-base-content/70" />
              <span className="size-2.5 rounded-full bg-base-content" />
            </span>

            <span className="min-w-0 flex-1 truncate text-sm font-medium">System default</span>

            {!current && <CheckIcon className="size-4 shrink-0 text-primary" aria-hidden />}
          </button>

          {matches.map((theme) => (
            <button
              key={theme.id}
              type="button"
              data-theme={theme.id}
              data-set-theme={theme.id}
              className={`flex w-full items-center gap-3 rounded-lg border bg-base-100 px-3 py-2 text-left transition-colors hover:bg-base-300 ${
                current === theme.id ? 'border-primary ring-1 ring-primary' : 'border-base-300'
              }`}
              onClick={() => {
                setCurrent(theme.id);
                close();
              }}
            >
              <span className="flex gap-1" aria-hidden>
                <span className="size-2.5 rounded-full bg-base-300" />
                <span className="size-2.5 rounded-full bg-primary" />
                <span className="size-2.5 rounded-full bg-secondary" />
                <span className="size-2.5 rounded-full bg-accent" />
              </span>

              <span className="min-w-0 flex-1 truncate text-sm font-medium">{theme.label}</span>

              {current === theme.id && <CheckIcon className="size-4 shrink-0 text-primary" aria-hidden />}
            </button>
          ))}

          {matches.length === 0 && (
            <p className="px-3 py-6 text-center text-sm text-muted">No themes match "{filter.trim()}".</p>
          )}
        </div>
      </div>
    </div>
  );
}
