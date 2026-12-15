import { APIProvider } from '@vis.gl/react-google-maps';
import type { ReactNode } from 'react';

const API_KEY = import.meta.env['PUBLIC_GOOGLE_MAPS_API_KEY'] ?? '';

/** Wraps Google Maps usage with the site's API key and load-error logging. */
export default function MapsProvider({ libraries, children }: { libraries?: string[]; children: ReactNode }) {
  return (
    <APIProvider
      apiKey={API_KEY}
      libraries={libraries}
      onError={(error) => console.error('Google Maps failed to load:', error)}
    >
      {children}
    </APIProvider>
  );
}
