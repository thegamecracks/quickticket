import PageLayout from '../../components/PageLayout';
import { usePageTitle } from '../../lib/usePageTitle';
export default function NotificationsPage() {
  usePageTitle('Notifications');
  return (
    <PageLayout title="Notifications">
      <p className="text-base-content/70">Your notifications will be listed here.</p>
    </PageLayout>
  );
}
