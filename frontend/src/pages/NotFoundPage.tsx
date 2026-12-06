import PageLayout from '../components/PageLayout';
import { usePageTitle } from '../lib/usePageTitle';
export default function NotFoundPage() {
  usePageTitle('Page not found');
  return (
    <PageLayout title="404">
      <p className="text-base-content/70">Page not found.</p>
    </PageLayout>
  );
}
