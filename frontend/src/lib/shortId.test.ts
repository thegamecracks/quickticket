import { expect, test } from 'bun:test';
import { toFullId, toShortId } from './shortId';

// Expected values are literals derived independently of this module (base58
// over the UUID's integer, left-padded to 22) rather than by round-tripping,
// which would still pass if both directions shared a wrong alphabet.
const UUID = '0192f3a4-5b6c-7d8e-9f01-23456789abcd';
const SHORT = '1cgRwdhFbCvegbxMQx9YZk';

test('encodes a UUID as a 22-character short ID', () => {
  expect(toShortId(UUID)).toBe(SHORT);
  expect(toShortId('ffffffff-ffff-ffff-ffff-ffffffffffff')).toBe('xBuEXKpA6iqZQK5Kf2TnkV');
});

test('pads short IDs for UUIDs with leading zeros', () => {
  expect(toShortId('00000000-0000-0000-0000-000000000001')).toBe('1111111111111111111112');
});

test('leaves an already-short ID alone', () => {
  expect(toShortId(SHORT)).toBe(SHORT);
});

test('decodes a short ID to its UUID', () => {
  expect(toFullId(SHORT)).toBe(UUID);
});

test('passes a full UUID through, lowercased', () => {
  expect(toFullId(UUID)).toBe(UUID);
  expect(toFullId(UUID.toUpperCase())).toBe(UUID);
});

test('rejects values that are neither a UUID nor a valid short ID', () => {
  // Truncated: short-uuid would zero-pad this into 00000000-0000-0000-0005-2109558a45a4.
  expect(toFullId(SHORT.slice(0, 10))).toBeUndefined();
  // Case-mangled: still 22 valid alphabet characters, but a different UUID.
  expect(toFullId('1CGrwdhfbcvegbxmqx9yzk')).toBeUndefined();
  expect(toFullId('not-an-id')).toBeUndefined();
  expect(toFullId('')).toBeUndefined();
});
