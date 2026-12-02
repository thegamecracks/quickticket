# Content-addressed image storage

Banner and thumbnail object keys include the owning entity's ID and a truncated
SHA-256 of the processed image bytes:

```text
banners/{entity.id}/{sha256(image_bytes)[:32]}.jpeg
thumbnails/{entity.id}/{sha256(image_bytes)[:32]}.jpeg
```

Uploads are normalized to JPEG first, so the same visual input can produce a
different key if processing settings change, while repeated uploads of the same
processed bytes reuse one object. The `StorageObject` table enforces uniqueness
on `(storage_provider_id, object_key)` and inserts with `ON CONFLICT DO NOTHING`
so concurrent uploads converge on one row.

## Consequences

- Object keys are effectively immutable. Replacing an image creates a new key
  instead of overwriting the old object.
- Storage and database writes are not atomic. Upload writes the object before a
  separate session commits its row, and deletion removes the object before the
  row, so failures can leave orphaned objects or dangling rows.
- Signed image URLs are short-lived redirects rather than stable public URLs;
  clients must follow the redirect again after expiry.
- The content hash is only a deduplication key, not a security boundary or a
  guarantee that the object store cannot be modified out of band.
