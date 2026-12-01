import type { Profile } from '../../api/model';
import type { Money } from '../../lib/types';
import type { Event } from '../events/types';

export type Ticket = {
  id: string; // UUID (ticket_id)
  event_id: Event['id'];
  user_id: Profile['id'];
  created_at: string; // ISO 8601 datetime
  paid_cost: Money;
};
