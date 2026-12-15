import { AdvancedMarker, Map as MapView } from '@vis.gl/react-google-maps';
import MapsProvider from './MapsProvider';

const MAP_KEY = import.meta.env['PUBLIC_GOOGLE_MAPS_MAP_ID'] ?? '';

export default function GoogleMap({ latitude, longitude }: { latitude: number; longitude: number }) {
  return (
    <MapsProvider>
      <MapView
        mapId={MAP_KEY}
        style={{ width: '100%', height: '20rem' }}
        defaultCenter={{ lat: latitude, lng: longitude }}
        defaultZoom={14}
        gestureHandling="greedy"
      >
        <AdvancedMarker position={{ lat: latitude, lng: longitude }} />
      </MapView>
    </MapsProvider>
  );
}
