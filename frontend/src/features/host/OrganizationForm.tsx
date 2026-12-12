import { useQueryClient } from '@tanstack/react-query';
import { type SubmitEvent, useState } from 'react';
import { useNavigate } from 'react-router';
import {
  getGetOrganizationQueryKey,
  useCreateOrganization,
  useEditOrganization,
  useGetOrganization,
  useProfileOrganizationMembers,
} from '../../api';
import type { OrganizationRead } from '../../api/model';
import PageLayout from '../../components/PageLayout';
import { SkeletonButton, SkeletonField, SkeletonSectionCard } from '../../components/Skeleton';
import { useAuth } from '../../lib/auth';
import { isAdministrator } from '../../lib/organizations';

// Mirrors backend validators.DisplayNameField (3–128 characters).
const DISPLAY_NAME_MIN = 3;
const DISPLAY_NAME_MAX = 128;

const validateDisplayName = (name: string): string | undefined => {
  const trimmed = name.trim();

  if (!trimmed) {
    return 'Please enter an organization name.';
  }
  if (trimmed.length < DISPLAY_NAME_MIN || trimmed.length > DISPLAY_NAME_MAX) {
    return `The organization name must be ${DISPLAY_NAME_MIN}–${DISPLAY_NAME_MAX} characters.`;
  }

  return undefined;
};

type Feedback = { error: boolean; text: string };

/**
 * Create/edit organization form. Pass `organizationId` to edit, nothing to create.
 * `embedded` renders the bare form (create-event wizard); `onCreated` replaces
 * the default post-create navigation.
 */
export function OrganizationForm({
  organizationId,
  embedded,
  onCreated,
}: {
  organizationId?: string;
  embedded?: boolean;
  onCreated?: (organization: OrganizationRead) => void;
}) {
  if (organizationId) {
    return <OrganizationEdit organizationId={organizationId} embedded={embedded} onCreated={onCreated} />;
  }

  return <OrganizationFormBody embedded={embedded} onCreated={onCreated} />;
}

function OrganizationEdit({
  organizationId,
  embedded,
  onCreated,
}: {
  organizationId: string;
  embedded?: boolean;
  onCreated?: (organization: OrganizationRead) => void;
}) {
  const { data: organization, isPending, isError, refetch } = useGetOrganization({ organizationId });

  if (isPending) {
    return (
      <PageLayout title="Edit Organization" back={{ to: '/myOrganization' }}>
        <OrganizationFormSkeleton />
      </PageLayout>
    );
  }

  if (isError || !organization) {
    return (
      <PageLayout title="Edit Organization" back={{ to: '/myOrganization' }}>
        <div className="rounded-xl border border-base-300 bg-base-200 p-8 text-center">
          <p className="text-base-content/70">Unable to load this organization.</p>
          <button type="button" className="btn btn-primary mt-4" onClick={() => void refetch()}>
            Try again
          </button>
        </div>
      </PageLayout>
    );
  }

  return <OrganizationFormBody organization={organization} embedded={embedded} onCreated={onCreated} />;
}

function OrganizationFormBody({
  organization,
  embedded,
  onCreated,
}: {
  organization?: OrganizationRead;
  embedded?: boolean;
  onCreated?: (organization: OrganizationRead) => void;
}) {
  const isEdit = Boolean(organization);
  const navigate = useNavigate();
  const { user, refreshUser } = useAuth();

  const [displayName, setDisplayName] = useState(organization?.display_name ?? '');
  const [feedback, setFeedback] = useState<Feedback | null>(null);

  const createOrganization = useCreateOrganization();
  const queryClient = useQueryClient();
  const editOrganization = useEditOrganization({
    mutation: {
      onSuccess: (_saved, variables) => {
        void queryClient.invalidateQueries({
          queryKey: getGetOrganizationQueryKey(variables.pathParams),
        });
      },
    },
  });

  const saving = createOrganization.isPending || editOrganization.isPending;

  // A user can only ever own one organization (the backend rejects a second).
  const { data: members, isPending: membersPending } = useProfileOrganizationMembers({
    query: { enabled: user != null, refetchOnMount: 'always' },
  });
  const adminMemberships = members?.filter(isAdministrator) ?? [];
  const canEdit = organization ? adminMemberships.some((m) => m.organization_id === organization.id) : true;

  const handleSubmit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();

    if (!user || saving) return;

    const name = displayName.trim();
    const error = validateDisplayName(name);
    if (error) {
      setFeedback({ error: true, text: error });
      return;
    }

    setFeedback(null);

    try {
      if (organization) {
        if (name === organization.display_name) {
          setFeedback({ error: false, text: 'No changes to save.' });
          return;
        }

        await editOrganization.mutateAsync({
          pathParams: { organizationId: organization.id },
          data: { display_name: name },
        });
        setFeedback({ error: false, text: 'Organization updated successfully.' });
        return;
      }

      const created = await createOrganization.mutateAsync({ data: { display_name: name } });

      // The created membership only exists on the backend; refresh so
      // membership-dependent UI sees it without a page reload.
      await refreshUser();

      if (onCreated) {
        onCreated(created);
      } else if (!embedded) {
        // Embedded in the create-event wizard: stay put so the next step shows.
        navigate('/myOrganization');
      }
    } catch {
      // The global mutation cache already toasted the backend's reason.
      setFeedback({
        error: true,
        text: organization
          ? 'Could not save the organization. Please try again.'
          : 'Failed to create the organization. Please try again.',
      });
    }
  };

  const content = (
    <>
      {user === undefined || (user != null && membersPending) ? (
        <p className="text-base-content/70">Checking permissions...</p>
      ) : !canEdit ? (
        <div role="alert" className="alert alert-error">
          Only an administrator of this organization can edit it.
        </div>
      ) : !isEdit && adminMemberships.length > 0 ? (
        <div role="alert" className="alert alert-error">
          You already own an organization.
        </div>
      ) : (
        <div className="space-y-6">
          {!embedded && (
            <p className="text-base-content/70">
              {isEdit
                ? "Update your organization's name below."
                : 'Create an organization to start hosting venues and events.'}
            </p>
          )}

          <form onSubmit={handleSubmit} className="space-y-5">
            <section className="space-y-5 rounded-xl border border-base-300 bg-base-100 p-5 shadow-sm sm:p-6">
              <div>
                <label htmlFor="organizationName" className="mb-2 block text-sm font-medium">
                  Organization Name <span className="text-error">*</span>
                </label>

                <input
                  id="organizationName"
                  type="text"
                  className="input input-bordered w-full"
                  placeholder="e.g. Aurora Community Events"
                  value={displayName}
                  onChange={(event) => {
                    setDisplayName(event.target.value);
                    setFeedback(null);
                  }}
                  minLength={DISPLAY_NAME_MIN}
                  maxLength={DISPLAY_NAME_MAX}
                  required
                />
              </div>
            </section>

            {feedback && (
              <div
                role={feedback.error ? 'alert' : 'status'}
                className={`alert ${feedback.error ? 'alert-error' : 'alert-success'}`}
              >
                <span>{feedback.text}</span>
              </div>
            )}

            <div className="flex flex-wrap justify-end gap-3">
              {isEdit ? (
                <button
                  type="button"
                  className="btn btn-ghost"
                  disabled={saving}
                  onClick={() => navigate('/myOrganization')}
                >
                  Cancel
                </button>
              ) : (
                !embedded && (
                  <button
                    type="button"
                    className="btn btn-ghost"
                    onClick={() => {
                      setDisplayName('');
                      setFeedback(null);
                    }}
                  >
                    Clear
                  </button>
                )
              )}

              <button type="submit" className="btn btn-primary" disabled={saving}>
                {saving ? (isEdit ? 'Saving...' : 'Creating...') : isEdit ? 'Save Changes' : 'Create Organization'}
              </button>
            </div>
          </form>
        </div>
      )}
    </>
  );

  if (embedded) return content;

  return (
    <PageLayout
      title={isEdit ? 'Edit Organization' : 'Create Organization'}
      back={isEdit ? { to: '/myOrganization' } : undefined}
    >
      {content}
    </PageLayout>
  );
}

/** Create/edit organization page. Pass `organizationId` to edit an existing organization. */
export default function OrganizationEditorPage({ organizationId }: { organizationId?: string }) {
  return <OrganizationForm organizationId={organizationId} />;
}

/** Mirrors the edit form (intro line, name field, action buttons) while the
 * organization loads. */
function OrganizationFormSkeleton() {
  return (
    <div className="space-y-6" aria-live="polite">
      <span className="sr-only">Loading the form...</span>
      <div className="skeleton h-4 w-64" aria-hidden="true" />
      <form className="space-y-5" aria-hidden="true">
        <SkeletonSectionCard className="p-5 sm:p-6" header={false}>
          <SkeletonField labelWidth="w-36" />
        </SkeletonSectionCard>
        <div className="flex flex-wrap justify-end gap-3">
          <SkeletonButton width="w-20" />
          <SkeletonButton width="w-36" />
        </div>
      </form>
    </div>
  );
}
