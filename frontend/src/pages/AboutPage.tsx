import PageLayout from '../components/PageLayout';
import { usePageTitle } from '../lib/usePageTitle';
export default function AboutPage() {
  usePageTitle('About');
  return (
    <PageLayout title="About">
      <p className="text-base-content/70">About QuickTicket coming soon.</p>
    </PageLayout>
  );
}
