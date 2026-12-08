type ViewDirectionsButtonProps = {
  latitude: number;
  longitude: number;
};

export default function ViewDirectionsButton({
  latitude,
  longitude,
}: ViewDirectionsButtonProps) {
  const directionsUrl = `https://www.google.com/maps/dir/?api=1&destination=${latitude},${longitude}`;

  return (
    <a
      href={directionsUrl}
      target="_blank"
      rel="noopener noreferrer"
      className="btn btn-primary mt-3"
    >
      View Directions
    </a>
  );
}
