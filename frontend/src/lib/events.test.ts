import { expect, test } from 'bun:test';
import { eventPhase } from './events';

const event = {
  starts_at: '2026-10-17T00:00:00Z',
  ends_at: '2026-10-18T00:00:00Z',
};

test('reports an event before its start as upcoming', () => {
  expect(eventPhase(event, new Date('2026-10-16T23:59:59Z'))).toBe('upcoming');
});

test('treats the event start as ongoing', () => {
  expect(eventPhase(event, new Date('2026-10-17T00:00:00Z'))).toBe('ongoing');
});

test('reports an event during its window as ongoing', () => {
  expect(eventPhase(event, new Date('2026-10-17T12:00:00Z'))).toBe('ongoing');
});

test('treats the event end as ended', () => {
  expect(eventPhase(event, new Date('2026-10-18T00:00:00Z'))).toBe('ended');
});

test('reports an event after its end as ended', () => {
  expect(eventPhase(event, new Date('2026-10-18T00:00:01Z'))).toBe('ended');
});
