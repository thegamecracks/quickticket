import { useState } from 'react';
import { useProfileLocations } from '../api';
import { getActiveLocation } from '../lib/activeLocation';
import { useAuth } from '../lib/auth';

type ViewDirectionsButtonProps = {
  latitude: number;
  longitude: number;
};

export default function ViewDirectionsButton({
  latitude,
  longitude,
}: ViewDirectionsButtonProps) {
  const { user } = useAuth();

  const { data: locations } = useProfileLocations({
    query: { enabled: user != null },
  });

  const savedLocation = user
    ? getActiveLocation(user.id, locations ?? [])
    : undefined;

  const [currentLocation, setCurrentLocation] = useState<{
    lat: number;
    lng: number;
  } | null>(null);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const origin = currentLocation ?? savedLocation?.location_coords;

  const params = new URLSearchParams({
    api: '1',
    destination: `${latitude},${longitude}`,
  });

  if (origin) {
    params.set('origin', `${origin.lat},${origin.lng}`);
  }

  const directionsUrl = `https://www.google.com/maps/dir/?${params}`;

  function useCurrentLocation() {
    setError('');

    if (!navigator.geolocation) {
      setError('Geolocation is not available in your browser.');
      return;
    }

    setLoading(true);

    navigator.geolocation.getCurrentPosition(
      (position) => {
        setCurrentLocation({
          lat: position.coords.latitude,
          lng: position.coords.longitude,
        });
        setLoading(false);
      },
      () => {
        setError('Unable to access your location. You can still view directions.');
        setLoading(false);
      },
      { timeout: 10000 },
    );
  }

  return (
    <div className="mt-3 space-y-2">
      <p className="text-sm text-base-content/70">
        Starting from: {
          currentLocation
            ? 'Current location'
            : savedLocation?.display_name ?? 'Google Maps default'
        }
      </p>

      <div className="flex flex-wrap gap-2">
        <a
          href={directionsUrl}
          target="_blank"
          rel="noopener noreferrer"
          className="btn btn-primary"
        >
          View Directions
        </a>

        <button
          type="button"
          className="btn btn-outline"
          onClick={useCurrentLocation}
          disabled={loading}
        >
          {loading ? 'Getting location...' : 'Use Current Location'}
        </button>

        {currentLocation && savedLocation && (
          <button
            type="button"
            className="btn btn-outline"
            onClick={() => {
              setCurrentLocation(null);
              setError('');
            }}
          >
            Use Saved Location
          </button>
        )}
      </div>

      {error && (
        <p role="status" className="text-sm text-error">
          {error}
        </p>
      )}
    </div>
  );
}