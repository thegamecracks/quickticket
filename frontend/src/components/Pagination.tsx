import { ChevronLeftIcon, ChevronRightIcon } from '@heroicons/react/24/solid';

interface PaginationProps {
  currentPage: number;
  totalPages: number;
  onChangePage: (page: number) => void;
}

export function Pagination(props: PaginationProps) {
  const { currentPage, totalPages, onChangePage } = props;

  return (
    <>
      {/* Pagination */}
      {totalPages > 1 && (
        <div className="mt-8 flex items-center justify-center gap-4">
          <button
            type="button"
            className="btn btn-outline"
            disabled={currentPage === 1}
            onClick={() => onChangePage(currentPage - 1)}
          >
            <ChevronLeftIcon className="size-6" />
          </button>

          <span className="text-sm">
            Page {currentPage} of {totalPages}
          </span>

          <button
            type="button"
            className="btn btn-primary"
            disabled={currentPage === totalPages}
            onClick={() => onChangePage(currentPage + 1)}
          >
            <ChevronRightIcon className="size-6" />
          </button>
        </div>
      )}
    </>
  );
}
