import { MutationCache, QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router';
import { toast } from 'sonner';
import './index.css';
import App from './App.tsx';
import { THEME_STORAGE_KEY } from './features/account/themes.ts';
import { formatApiError } from './lib/apiErrors';

// theme-change only applies the saved theme while one of its controls is
// mounted, which would flash the default theme on every other page. Restore it
// here, before the first render.
const savedTheme = localStorage.getItem(THEME_STORAGE_KEY);
if (savedTheme) {
  document.documentElement.setAttribute('data-theme', savedTheme);
}

// Modest staleness window so navigating between pages reuses cached lists
// instead of refetching on every mount.
const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 30_000 } },
  // Failed mutations toast the backend's reason (issue #148); call sites
  // keep their inline feedback for client-side validation and persistence.
  mutationCache: new MutationCache({
    onError: (error) => toast.error(formatApiError(error)),
  }),
});

const rootElement = document.getElementById('root');
if (rootElement === null) {
  throw new Error('Root element #root not found in index.html');
}

createRoot(rootElement).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
