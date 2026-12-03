"""Alembic environment for the QuickTicket database schema.

https://alembic.sqlalchemy.org/en/latest/

The environment reads its database URL from :class:`quickticket.settings.Settings`
and targets the metadata declared in :mod:`quickticket.models`, keeping
migrations aligned with the ORM. Batch rendering is enabled so the same
revisions can run against SQLite and PostgreSQL.

"""
