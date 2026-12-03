import { createContext } from 'react';
import type { Profile } from '../../api/model';

export interface AuthContextType {
  /** `undefined` while unknown, `null` when signed out. */
  user: Profile | null | undefined;
  login: (redirPage: string) => void;
  logout: (redirPage: string) => void;
  isOrganizationAdministrator: (organizationId: string) => boolean;
  /** Refetches the profile and its memberships; call after actions that change
   *  either (e.g. creating an organization) so membership-dependent UI updates. */
  refreshUser: () => Promise<void>;
}

// https://react.dev/reference/react/createContext
export const AuthContext = createContext<AuthContextType | undefined>(undefined);
