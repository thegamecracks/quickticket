import type { Money } from '../api/model';

// formats to Date Long, e.g. October 12, 2026
// also converts to the device's timezone
export const formatDateLong = (date: string): string => {
  return new Intl.DateTimeFormat('en-US', { dateStyle: 'long' }).format(new Date(date));
};

// e.g. October 12, 2026 at 10:00 AM
export const formatDateLongAndTimeShort = (date: string): string => {
  return new Intl.DateTimeFormat('en-US', { dateStyle: 'long', timeStyle: 'short' }).format(new Date(date));
};

export const formatTimeMedium = (date: string): string => {
  return new Intl.DateTimeFormat('en-US', { timeStyle: 'short' }).format(new Date(date));
};

export const calcDateLongTimeMediumRange = (startDate: string, endDate: string): string => {
  return `${formatDateLongAndTimeShort(startDate)} - ${formatTimeMedium(endDate)}`;
};

export const calcTimeMediumRange = (startDate: string, endDate: string): string => {
  return `${formatTimeMedium(startDate)} - ${formatTimeMedium(endDate)}`;
};

/** Formats a Money amount, e.g. { amount: 2500, currency: 'CAD' } -> '$25.00'.
 * Divides by the currency's minor unit (2 for most, 0 for JPY-like, 3 for BHD-like). */
export const formatMoney = (money: Money): string => {
  const formatter = new Intl.NumberFormat('en-US', { style: 'currency', currency: money.currency });
  const digits = formatter.resolvedOptions().maximumFractionDigits ?? 2;
  return formatter.format(money.amount / 10 ** digits);
};
