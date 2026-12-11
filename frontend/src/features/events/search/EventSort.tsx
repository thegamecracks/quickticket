import { useSortBy } from 'react-instantsearch';
import { SORT_OPTIONS } from './types';

export default function EventSort() {
  const { currentRefinement, options, refine } = useSortBy({ items: SORT_OPTIONS });

  return (
    <label className="flex items-center gap-2 text-sm">
      <span className="font-medium w-20">Sort by</span>
      <select
        className="select select-bordered select-sm"
        value={currentRefinement}
        onChange={(event) => refine(event.target.value)}
      >
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </label>
  );
}
