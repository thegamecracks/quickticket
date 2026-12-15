// Organization membership helpers shared by the auth provider and the pages
// that gate on membership.

import type { ProfileOrganizationMember } from '../api/model';

/** Membership flag values from models.organizations `OrganizationMemberPermissions`. */
export const OrganizationMemberPermissions = {
  // Mirrors backend OrganizationMemberPermissions.OWNER (1)
  OWNER: 1,
} as const;

/** True when the membership carries the OWNER flag. */
export function isOwner(member: ProfileOrganizationMember): boolean {
  return (member.permissions & OrganizationMemberPermissions.OWNER) !== 0;
}
