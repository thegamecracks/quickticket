import { CheckIcon } from '@heroicons/react/24/solid';
import type { ReactNode } from 'react';

export type CreateEventStage = 'organization' | 'venue' | 'event';

/** The stages are fixed, so the rail always numbers the flow 1–3. */
const STAGES: { stage: CreateEventStage; label: string }[] = [
  { stage: 'organization', label: 'Organization' },
  { stage: 'venue', label: 'Venue' },
  { stage: 'event', label: 'Event' },
];

/**
 * Where the host is in the create-event flow. Left-aligned with the content so
 * step 1 lines up with the page; completed steps are checked rather than
 * renumbered, so an existing organization still reads as step 1.
 */
export function StepRail({ current }: { current: CreateEventStage }) {
  const currentIndex = STAGES.findIndex((step) => step.stage === current);

  return (
    <ol className="mb-8 flex items-center gap-x-2">
      {STAGES.map((step, index) => {
        const done = index < currentIndex;
        const active = index === currentIndex;

        return (
          <li key={step.stage} className="flex items-center gap-2" aria-current={active ? 'step' : undefined}>
            <span
              className={`flex size-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${
                done || active ? 'bg-primary text-primary-content' : 'bg-base-300 text-base-content/60'
              }`}
            >
              {done ? <CheckIcon className="size-3.5" aria-hidden /> : index + 1}
            </span>

            {/* Narrow screens keep only the current step's label, so the rail never wraps. */}
            <span
              className={`text-sm whitespace-nowrap ${active ? '' : 'hidden sm:inline'} ${
                active ? 'font-semibold text-base-content' : done ? 'text-base-content/80' : 'text-base-content/50'
              }`}
            >
              {step.label}
            </span>

            {index < STAGES.length - 1 && (
              <span aria-hidden className={`mr-2 ml-1 h-px w-5 sm:w-10 ${done ? 'bg-primary' : 'bg-base-300'}`} />
            )}
          </li>
        );
      })}
    </ol>
  );
}

/**
 * Title and one-line explanation for the current step, with room for the
 * step's own navigation (e.g. "Change venue") on the right.
 */
export function StepHeader({
  title,
  description,
  actions,
}: {
  title: string;
  description: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="mb-6">
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
        <h2 className="text-xl font-semibold">{title}</h2>

        {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
      </div>

      <p className="mt-1 text-sm text-base-content/70">{description}</p>
    </div>
  );
}
