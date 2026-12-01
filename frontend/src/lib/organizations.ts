// Organization membership helpers shared by the auth provider and the pages
// that gate on membership.

import type { ProfileOrganizationMember } from '../api/model';

/** Membership flag values from models.organizations `OrganizationMemberPermissions`. */
export const OrganizationMemberPermissions = {
  // Mirrors backend OrganizationMemberPermissions.OWNER (1) — the backend
  // itself notes the "owner" name is provisional, so we call it ADMINISTRATOR.
  ADMINISTRATOR: 1,
} as const;

/** True when the membership carries the ADMINISTRATOR flag. */
export function isAdministrator(member: ProfileOrganizationMember): boolean {
  return (member.permissions & OrganizationMemberPermissions.ADMINISTRATOR) !== 0;
}
