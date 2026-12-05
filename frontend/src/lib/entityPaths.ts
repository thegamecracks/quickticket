// pair of shorthand ID and display name
type NamedEntity = {
  public_id: string;
  display_name: string;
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

function entityPath(collection: 'events' | 'venue' | 'organization', entity: NamedEntity): string {
  const slug = slugify(entity.display_name);
  const base = `/${collection}/${entity.public_id}`;
  return slug ? `${base}/${slug}` : base;
}

export const eventPath = (entity: NamedEntity) => entityPath('events', entity);
export const venuePath = (entity: NamedEntity) => entityPath('venue', entity);
export const organizationPath = (entity: NamedEntity) => entityPath('organization', entity);
