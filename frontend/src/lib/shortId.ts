import { createTranslator } from 'short-uuid';

/**
 * Entity IDs travel as short IDs in URLs and as full UUIDs in API requests.
 * `short-uuid` re-encodes the same 128 bits in base58, so translating back
 * needs no server lookup; the cost is that a short ID is 22 characters, not
 * the handful a truncated (and therefore lossy) ID would allow.
 *
 * `consistentLength` pads every ID to `maxLength`, which makes length a
 * reliable part of telling a short ID from anything else.
 */
const translator = createTranslator();

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * Encode a full UUID as the short ID used in paths.
 *
 * Anything that is not a UUID is returned unchanged, so callers can encode
 * defensively without double-encoding an ID that is already short.
 */
export function toShortId(value: string): string {
  return UUID_PATTERN.test(value) ? translator.fromUUID(value) : value;
}

/**
 * Decode a path ID to the full UUID the API expects, or `undefined` when the
 * value is neither a UUID nor a valid short ID.
 *
 * Full UUIDs pass through so URLs minted before short IDs — including the
 * ones the backend still generates — keep resolving. Validation is rigorous
 * because base58 has no checksum: a case-mangled short ID is still 22 valid
 * alphabet characters, and would otherwise decode to a different, plausible
 * UUID. Every stored ID is a UUIDv7, whose version and variant satisfy that
 * check, so a real ID is never rejected.
 */
export function toFullId(value: string): string | undefined {
  if (UUID_PATTERN.test(value)) return value.toLowerCase();
  if (!translator.validate(value, true)) return undefined;
  return translator.toUUID(value);
}
