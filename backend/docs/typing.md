# Typing

`Any` switches checking off for a value and for every expression built from it,
so the looseness spreads to code that never mentioned it. Each technique below
names a real type instead, or narrows to one where the value is known. The bar:
every annotation you add or touch either names a real type, narrows to one, or
carries an escape hatch with a reason.

The gate is ANN401, which is enabled. A bare `# noqa: ANN401` at the end of a
line is rejected by the `deny-pattern` hook in `.pre-commit-config.yaml`, so the
escape hatch is `# noqa: ANN401 - <why>`.

## `object` for a value you only pass along

`object` accepts every value, like `Any`, but supports nothing without a check,
so the looseness stays inside one function instead of reaching its callers.

```python
def _error_message(value: object) -> str | None:
    if isinstance(value, str) and value.startswith(_ERROR_PREFIX):
        return value
    return None


def _record(self, op: str, *args: object) -> None:
    self.calls.append((op, *args))
```

## The union its implementations return

A protocol whose return type is `Any | None` hides what its implementations
already agree on. Read their return types and write the union, including the
parameter types the stores accept:

```python
class Cache(Protocol):
    async def get(self, key: str) -> bytes | str | None: ...
    async def set(self, key: str, value: bytes | int | str, *, ...) -> object: ...
```

## Narrow where you know the type

The union moves one check to each call site, which is the only place that knows
what was stored: the cached text is a `str` and the cached code verifier is a
`str`, while the store itself cannot say so. `assert isinstance` narrows for ty
and states the invariant for the reader.

```python
cached = await cache.get(key)
if cached is not None:
    assert isinstance(cached, str)
    return parse(cached)
```

## A named type the value satisfies

`TextIO` is what a stream parameter means, and `sys.stdout`, an open file, and
`io.StringIO` all satisfy it:

```python
def stream_supports_colour(stream: TextIO) -> bool:
```

## `Unpack` for a keyword bag

When the keys are known, a `TypedDict` types `**kwargs` key by key and
`Unpack` splices it into the signature. `total=False` because a builder leaves
every field optional.

```python
class _FakeSearchBackendParams(TypedDict, total=False):
    keys: dict[str, SearchKey]
    documents: dict[str, dict[str, Any]]
    tasks: dict[int, TaskStatus]


def a_provisioned_backend(**fields: Unpack[_FakeSearchBackendParams]) -> FakeSearchBackend:
```

## `dict[str, object]` under a `response_model`

FastAPI validates and serialises the body against `response_model`, so the
handler's own annotation only has to admit "a JSON object". `object` keeps the
values unreadable as `Any` at a call site while the envelope's real shape stays
in one place.

```python
@router.get("", response_model=KeysetPagedResponse[EventRead, DateTimeSortKey])
async def get_events(...) -> dict[str, object]:
    return {"items": items, "next": next_key, "total": total}
```

## Escape hatches

Two hatches, both for a signature someone else dictates.

Drop the annotation when the caller's contract is the shape: an unannotated
parameter (ANN001, ANN003) says the type is not yours to describe, where `Any`
would claim it is. `tests/fixtures/search.py`:

```python
def factory(**kwargs) -> httpx2.AsyncClient:  # noqa: ANN003 - called by meilisearch_python_sdk
```

Keep `Any` when the value must be forwarded unchanged, since `object` cannot be
handed to a parameter typed more narrowly. A subclass mirroring its parent's
`__init__` is the case, as in `dependencies/db.py`:

```python
def __init__(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401 - pass-through
    super().__init__(*args, **kwargs)
```

## Where `Any` stays

A JSON payload whose values genuinely have no type keeps `dict[str, Any]` or
`Mapping[str, Any]`, as the serializers in `models/money.py` and
`models/types.py` and the Stripe payloads in `payments.py` do. ANN401 flags a
bare `Any` annotation rather than one nested in a generic, so those pass the
lint; the `Any` is confined to the boundary where the payload is read and
converted into a model.
