import { useQueryClient } from '@tanstack/react-query';
import axios from 'axios';
import { createContext, type ReactNode, useCallback, useContext, useEffect } from 'react';
import {
  getProfileAddressesQueryKey,
  getProfileOrganizationMembersQueryKey,
  useProfileMe,
  useProfileOrganizationMembers,
} from '../api';
import type { Profile } from '../api/model';
import { submitAuthFlow } from './authFlow';
import { isAdministrator } from './organizations';

interface AuthContextType {
  /** `undefined` while unknown, `null` when signed out. */
  user: Profile | null | undefined;
  login: (redirPage: string) => void;
  logout: (redirPage: string) => void;
  isOrganizationAdministrator: (organizationId: string) => boolean;
  /** Refetches the profile and its memberships; call after actions that change
   *  either (e.g. creating an organization) so membership-dependent UI updates. */
  refreshUser: () => Promise<void>;
}

/** Only a 401 proves we're signed out. */
function isUnauthorized(error: unknown): boolean {
  return axios.isAxiosError(error) && error.response?.status === 401;
}

// https://react.dev/reference/react/createContext
const AuthContext = createContext<AuthContextType | undefined>(undefined);

export const AuthProvider = ({ children }: { children: ReactNode }) => {
  const profileQuery = useProfileMe({ query: { retry: false } });
  const { error: profileError, refetch: refetchProfile } = profileQuery;

  const membersQuery = useProfileOrganizationMembers({ query: { enabled: profileQuery.isSuccess } });
  const { refetch: refetchMembers } = membersQuery;

  const queryClient = useQueryClient();

  useEffect(() => {
    if (!profileError) return;
    if (isUnauthorized(profileError)) {
      // Signed out, invalidate any cached user data
      queryClient.removeQueries({ queryKey: getProfileAddressesQueryKey() });
      queryClient.removeQueries({ queryKey: getProfileOrganizationMembersQueryKey() });
    } else {
      console.warn('auth check failed — staying in unknown state', profileError);
    }
  }, [profileError, queryClient]);

  const user: Profile | null | undefined = profileQuery.isSuccess
    ? profileQuery.data
    : isUnauthorized(profileError)
      ? null
      : undefined;

  const refreshUser = useCallback(async () => {
    const profile = await refetchProfile();
    if (profile.isSuccess) {
      // refetch would bypass { enabled } if not guarded
      await refetchMembers();
    }
  }, [refetchProfile, refetchMembers]);

  const login = (redirPage: string) => {
    submitAuthFlow('login', redirPage);
  };

  const logout = (redirPage: string) => {
    submitAuthFlow('logout', redirPage);
  };

  /** True when the user is an administrator of the given organization. */
  const isOrganizationAdministrator = (organizationId: string): boolean => {
    return Boolean(
      membersQuery.data?.some((member) => member.organization_id === organizationId && isAdministrator(member)),
    );
  };

  // react 19, do not need .Provider anymore. Removed!
  return (
    <AuthContext value={{ user, login, logout, isOrganizationAdministrator, refreshUser }}>{children}</AuthContext>
  );
};

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
};
