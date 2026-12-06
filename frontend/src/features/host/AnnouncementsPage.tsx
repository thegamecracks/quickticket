import PageLayout from '../../components/PageLayout';
import { usePageTitle } from '../../lib/usePageTitle';
export default function AnnouncementsPage() {
  usePageTitle('Announcements');
  return (
    <PageLayout title="Announcements">
      <p className="text-base-content/70">Send event updates to attendees here.</p>
    </PageLayout>
  );
}
