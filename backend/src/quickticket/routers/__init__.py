"""HTTP and WebSocket routes for the QuickTicket API.

Routers are grouped by domain resource and stay thin: request and response
shapes are Pydantic models, while persistence, authorization, and storage work
live in dependencies and services. Route factories are used where several
resources share the same endpoint shape, such as banner and thumbnail uploads.

"""
