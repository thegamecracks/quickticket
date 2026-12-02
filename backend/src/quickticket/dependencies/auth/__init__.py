"""OpenID Connect authentication dependencies.

This package implements the backend-for-frontend session model: the browser
holds only a signed session cookie, while access, refresh, and ID tokens are
stored on the ``OpenIDIdentity`` row.

Provider discovery, redirect validation, token validation, and user resolution
are split into submodules and re-exported here so routers depend on one interface.

"""

from .provider import *
from .redirects import *
from .tokens import *
from .users import *
