import PageLayout from '../../components/PageLayout';
import { usePageTitle } from '../../lib/usePageTitle';
export default function EventDashboardPage() {
  usePageTitle('Event Dashboard');
  return (
    <PageLayout title="Event Dashboard">
      <p className="text-base-content/70">Sales and attendance stats coming soon.</p>
    </PageLayout>
  );
}
