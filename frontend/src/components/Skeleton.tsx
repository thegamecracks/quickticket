/**
 * Shared skeleton building blocks that mirror the daisyUI components they
 * stand in for — matching heights, radii, and container classes — so a
 * loading page holds the shape of the content that replaces it (the same
 * idea EventCardSkeleton and TicketDetailPage's TicketSkeleton follow).
 *
 * Page-level skeletons compose these with the loaded page's own layout
 * classes and live beside their page; these are only the recurring parts.
 */
import type { ReactNode } from 'react';

/** daisyUI `btn` heights at its three sizes (`--size-field` scale). */
const BUTTON_HEIGHTS = { xs: 'h-6', sm: 'h-8', md: 'h-10' } as const;

/** A `btn`-shaped placeholder; `width` mirrors the label it stands in for. */
export function SkeletonButton({
  size = 'md',
  width = 'w-24',
}: {
  size?: keyof typeof BUTTON_HEIGHTS;
  width?: string;
}) {
  return <div className={`skeleton ${BUTTON_HEIGHTS[size]} ${width} rounded-field`} aria-hidden="true" />;
}

/** A labeled form control: label bar plus an `input`/`select`- or `textarea`-shaped bar.
 * `counter` mirrors the character counters some textareas carry. */
export function SkeletonField({
  labelWidth = 'w-24',
  multiline = false,
  multilineHeight = 'h-28',
  counter = false,
}: {
  labelWidth?: string;
  multiline?: boolean;
  multilineHeight?: string;
  counter?: boolean;
}) {
  return (
    <div aria-hidden="true">
      <div className="mb-2 flex items-center justify-between gap-4">
        <div className={`skeleton h-5 ${labelWidth}`} />
        {counter && <div className="skeleton h-3 w-10" />}
      </div>
      <div className={`skeleton w-full ${multiline ? multilineHeight : 'h-10'} rounded-field`} />
    </div>
  );
}

/**
 * Placeholder for the `list-row` pattern shared by the venue, organization,
 * and event lists: an h-20 w-32 thumbnail, a title line, optional info
 * lines, and trailing action buttons — with the same `max-sm` overrides the
 * real rows carry.
 */
export function SkeletonListRow({
  infoLines = 0,
  actions = 'view-edit',
}: {
  infoLines?: number;
  actions?: 'view-edit' | 'view' | 'none';
}) {
  return (
    <li className="list-row max-sm:grid-cols-[auto_1fr]! max-sm:grid-flow-row!" aria-hidden="true">
      <figure className="h-20 w-32 shrink-0 max-sm:row-span-2 max-sm:self-center overflow-hidden rounded-lg bg-base-300">
        <div className="skeleton h-full w-full rounded-none" />
      </figure>
      <div className="max-sm:col-start-2 space-y-2">
        <div className="skeleton h-5 w-48" />
        {infoLines > 0 && <div className="skeleton h-4 w-36" />}
        {infoLines > 1 && <div className="skeleton h-4 w-24" />}
      </div>
      {actions !== 'none' && (
        <div className="max-sm:col-start-2! max-sm:row-start-2! flex flex-wrap items-center gap-2 self-start sm:self-center">
          <SkeletonButton width="w-16" />
          {actions === 'view-edit' && <SkeletonButton width="w-16" />}
        </div>
      )}
    </li>
  );
}

/**
 * Placeholder for the `rounded-xl border bg-base-100` section cards used by
 * the forms and settings pages: an optional title bar over a rule, then the
 * card's own skeleton children.
 */
export function SkeletonSectionCard({
  header = true,
  titleWidth = 'w-36',
  subtitleWidth = 'w-64',
  className = 'p-5',
  children,
}: {
  header?: boolean;
  titleWidth?: string;
  subtitleWidth?: string | null;
  className?: string;
  children?: ReactNode;
}) {
  return (
    <div className={`rounded-xl border border-base-300 bg-base-100 shadow-sm ${className}`} aria-hidden="true">
      {header && (
        <div className="mb-5 border-b border-base-300 pb-3">
          <div className={`skeleton h-6 ${titleWidth}`} />
          {subtitleWidth && <div className={`skeleton mt-1 h-5 ${subtitleWidth}`} />}
        </div>
      )}
      {children}
    </div>
  );
}
