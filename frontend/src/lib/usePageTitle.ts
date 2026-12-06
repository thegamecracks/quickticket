import { useEffect } from 'react';

const SITE_NAME = 'QuickTicket';

/**
 * Sets the browser tab's title for the current page, e.g. `My Tickets - QuickTicket`.
 *
 * Call once at the top of a page component, before any early returns, so the
 * title is always set no matter which loading/error branch renders. Omit the
 * argument for the bare site name (the home page does this).
 */
export function usePageTitle(pageTitle?: string) {
  useEffect(() => {
    document.title = pageTitle ? `${pageTitle} - ${SITE_NAME}` : SITE_NAME;
  }, [pageTitle]);
}
