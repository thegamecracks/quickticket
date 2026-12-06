import PageLayout from '../../components/PageLayout';
import { usePageTitle } from '../../lib/usePageTitle';
export default function AttendeesPage() {
  usePageTitle('Attendees');
  return (
    <PageLayout title="Attendees">
      <p className="text-base-content/70">Attendee list coming soon.</p>
    </PageLayout>
  );
}
