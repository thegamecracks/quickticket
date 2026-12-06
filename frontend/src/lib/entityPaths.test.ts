import { expect, test } from 'bun:test';
import {
  eventEditPath,
  eventPath,
  organizationEditPath,
  organizationPath,
  ticketPath,
  venueEditPath,
  venuePath,
} from './entityPaths';

const UUID = '0192f3a4-5b6c-7d8e-9f01-23456789abcd';
const SHORT = '1cgRwdhFbCvegbxMQx9YZk';

test('builds an entity path from a short ID and a slug', () => {
  expect(eventPath({ id: UUID, display_name: 'My Event' })).toBe(`/events/${SHORT}/my-event`);
  expect(venuePath({ id: UUID, display_name: 'Town Hall' })).toBe(`/venue/${SHORT}/town-hall`);
  expect(organizationPath({ id: UUID, display_name: 'The Org' })).toBe(`/organization/${SHORT}/the-org`);
});

test('omits the slug when the display name is unknown', () => {
  expect(eventPath({ id: UUID })).toBe(`/events/${SHORT}`);
});

test('builds edit paths without a slug', () => {
  expect(eventEditPath({ id: UUID })).toBe(`/events/${SHORT}/edit`);
  expect(venueEditPath({ id: UUID })).toBe(`/venue/${SHORT}/edit`);
  expect(organizationEditPath({ id: UUID })).toBe(`/organization/${SHORT}/edit`);
});

test('builds a ticket path', () => {
  expect(ticketPath(UUID)).toBe(`/myTickets/${SHORT}`);
});

test('leaves an already-short ID alone', () => {
  expect(eventPath({ id: SHORT, display_name: 'My Event' })).toBe(`/events/${SHORT}/my-event`);
  expect(ticketPath(SHORT)).toBe(`/myTickets/${SHORT}`);
});
