export interface Notification {
  id: string; // UUID (notification_id)
  user_id: string; // UUID FK -> account
  created_at: string; // ISO 8601 datetime
  expires_at: string; // ISO 8601 datetime
  email_at: string | null; // ISO 8601 datetime
  is_read: boolean;
  content_short: string;
  content_full: string;
}
