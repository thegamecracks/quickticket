import { toShortId } from './shortId';

// An entity reference: the ID is required, the display name only when the
// caller knows it (a loaded entity) rather than a bare ID (e.g. an order).
type EntityRef = {
  id: string;
  display_name?: string;
};

/** convert a display name to lowercase without special chars in kebab-case */
export function slugify(value: string): string {
  return value
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/['’]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '');
}

function entityPath(collection: 'events' | 'venue' | 'organization', entity: EntityRef): string {
  const slug = slugify(entity.display_name ?? '');
  const base = `/${collection}/${toShortId(entity.id)}`;
  return slug ? `${base}/${slug}` : base;
}

function editPath(collection: 'events' | 'venue' | 'organization', entity: EntityRef): string {
  return `/${collection}/${toShortId(entity.id)}/edit`;
}

export const eventPath = (entity: EntityRef) => entityPath('events', entity);
export const venuePath = (entity: EntityRef) => entityPath('venue', entity);
export const organizationPath = (entity: EntityRef) => entityPath('organization', entity);

export const eventEditPath = (entity: EntityRef) => editPath('events', entity);
export const venueEditPath = (entity: EntityRef) => editPath('venue', entity);
export const organizationEditPath = (entity: EntityRef) => editPath('organization', entity);

export function organizationAnalyticsPath(entity: EntityRef): string {
  return `/organization/${toShortId(entity.id)}/analytics`;
}

export const ticketPath = (ticketId: string) => `/myTickets/${toShortId(ticketId)}`;
