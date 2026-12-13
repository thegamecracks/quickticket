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

/** An event's date and time lines, so the end date is never lost on a
 * multi-day event. A same-day event keeps the compact pair the cards and
 * detail page already showed ("December 6, 2026" / "6:00 PM - 10:00 PM");
 * an event ending on another calendar day shows both dates
 * ("December 6, 2026 - December 8, 2026").
 */
export const formatEventWhen = (startsAt: string, endsAt: string): { date: string; time: string } => {
  const sameDay = new Date(startsAt).toDateString() === new Date(endsAt).toDateString();
  return sameDay
    ? { date: formatDateLong(startsAt), time: calcTimeMediumRange(startsAt, endsAt) }
    : {
        date: `${formatDateLong(startsAt)} - ${formatDateLong(endsAt)}`,
        time: `${formatTimeMedium(startsAt)} - ${formatTimeMedium(endsAt)}`,
      };
};

/** Parse `YYYY-MM-DD` as a local calendar date. `new Date('YYYY-MM-DD')` is UTC midnight. */
export const parseCalendarDate = (isoDate: string): Date => {
  const [year, month, day] = isoDate.slice(0, 10).split('-').map(Number);
  return new Date(year ?? 0, (month ?? 1) - 1, day ?? 1);
};

// e.g. Nov 10, 2026
export const formatCalendarDate = (isoDate: string): string => {
  return new Intl.DateTimeFormat('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  }).format(parseCalendarDate(isoDate));
};

// e.g. Nov 10
export const formatCalendarDateShort = (isoDate: string): string => {
  return new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric' }).format(parseCalendarDate(isoDate));
};

// e.g. Nov
export const formatMonthShort = (isoDate: string): string => {
  return new Intl.DateTimeFormat('en-US', { month: 'short' }).format(parseCalendarDate(isoDate));
};

// e.g. Nov 2026
export const formatMonthYearShort = (isoDate: string): string => {
  return new Intl.DateTimeFormat('en-US', { month: 'short', year: 'numeric' }).format(parseCalendarDate(isoDate));
};

/** Formats a Money amount, e.g. { amount: 2500, currency: 'CAD' } -> '$25.00'.
 * Divides by the currency's minor unit (2 for most, 0 for JPY-like, 3 for BHD-like). */
export const formatMoney = (money: Money): string => {
  const formatter = new Intl.NumberFormat('en-US', { style: 'currency', currency: money.currency });
  const digits = formatter.resolvedOptions().maximumFractionDigits ?? 2;
  return formatter.format(money.amount / 10 ** digits);
};
