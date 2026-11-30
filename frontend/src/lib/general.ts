import type { Money } from './types';

// Stripe zero-decimal currencies: `amount` is already the major unit.
const ZERO_DECIMAL_CURRENCIES = new Set([
  'BIF',
  'CLP',
  'DJF',
  'GNF',
  'JPY',
  'KMF',
  'KRW',
  'MGA',
  'PYG',
  'RWF',
  'UGX',
  'VND',
  'VUV',
  'XAF',
  'XOF',
  'XPF',
]);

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

/** Parse `YYYY-MM-DD` as a local calendar date. `new Date('YYYY-MM-DD')` is UTC midnight. */
export const parseCalendarDate = (isoDate: string): Date => {
  const [year, month, day] = isoDate.slice(0, 10).split('-').map(Number);
  return new Date(year ?? 0, (month ?? 1) - 1, day ?? 1);
};

export const formatCalendarDate = (isoDate: string): string => {
  return new Intl.DateTimeFormat('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  }).format(parseCalendarDate(isoDate));
};

export const formatCalendarDateShort = (isoDate: string): string => {
  return new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric' }).format(parseCalendarDate(isoDate));
};

/** Format money for display. `amount` is the currency's smallest unit, except zero-decimal currencies. */
export const formatMoney = (money: Money): string => {
  const currency = money.currency.toUpperCase();
  const digits = ZERO_DECIMAL_CURRENCIES.has(currency) ? 0 : 2;
  const major = money.amount / 10 ** digits;

  try {
    return new Intl.NumberFormat('en-US', {
      style: 'currency',
      currency,
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    }).format(major);
  } catch {
    return `${major.toFixed(digits)} ${currency}`;
  }
};
