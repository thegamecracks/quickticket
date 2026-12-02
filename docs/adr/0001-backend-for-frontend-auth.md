# Backend-for-frontend authentication

The browser holds a signed, encrypted session cookie containing only the user
ID and login time; access, refresh, and ID tokens are stored on the
`OpenIDIdentity` row. Earlier versions sent encrypted access and refresh tokens
to the browser, which exposed long-lived credentials and made every refresh a
client-visible operation. Keeping tokens server-side lets the backend validate
the access token, refresh it when needed, and clear it on logout, at the cost of
a database lookup and token validation on every authenticated request.

## Consequences

- Request resolution must distinguish "session cookie says who the user is"
  from "the provider still considers this session authenticated".
- A failed refresh has to commit the token clearing before returning 401,
  otherwise the request transaction rolls it back and the next request retries
  the same rejected refresh token.
- Multiple concurrent refreshes can race; the current implementation documents
  that limitation rather than serializing refreshes.
- RP-initiated logout cannot clear local state until the provider redirects
  back, or the browser and provider can disagree about whether logout happened.
