"""PostgreSQL storage for registered OAuth clients and issued sessions."""
from hashlib import sha256
from time import time
from typing import NamedTuple


def token_hash(token):
    return sha256(token.encode()).hexdigest()


class StoredSession(NamedTuple):
    client_id: str
    subject: str
    email: str
    scopes: list[str]
    resource: str
    access_expires: int
    refresh_expires: int


class PostgresOAuthStore:
    def __init__(self, database):
        self.database = database

    def import_clients(self, rows):
        with self.database.connect() as db:
            db.execute("SELECT pg_advisory_xact_lock(76315843047533002)")
            for client_id, metadata in rows:
                db.execute("""
                    INSERT INTO lego_oauth_clients VALUES (%s, %s)
                    ON CONFLICT (client_id) DO NOTHING
                """, (client_id, metadata))

    def get_client(self, client_id):
        with self.database.connect() as db:
            row = db.execute("SELECT metadata FROM lego_oauth_clients WHERE client_id = %s",
                             (client_id,)).fetchone()
            return row[0] if row else None

    def register_client(self, client_id, metadata):
        with self.database.connect() as db:
            db.execute("SELECT pg_advisory_xact_lock(76315843047533002)")
            result = db.execute("""
                INSERT INTO lego_oauth_clients
                SELECT %s, %s WHERE (SELECT COUNT(*) FROM lego_oauth_clients) < 1024
            """, (client_id, metadata))
            return result.rowcount == 1

    def issue(self, session):
        access, refresh = session.access, session.refresh
        with self.database.connect() as db:
            db.execute("SELECT pg_advisory_xact_lock(76315843047533003)")
            db.execute("DELETE FROM lego_oauth_sessions WHERE refresh_expires <= %s", (int(time()),))
            result = db.execute("""
                INSERT INTO lego_oauth_sessions
                (refresh_hash, access_hash, client_id, subject, email, scopes, resource,
                 access_expires, refresh_expires)
                SELECT %s, %s, %s, %s, %s, %s, %s, %s, %s
                WHERE (SELECT COUNT(*) FROM lego_oauth_sessions) < 1024
            """, (token_hash(refresh.token), token_hash(access.token), access.client_id,
                  access.subject, session.email, access.scopes, access.resource,
                  access.expires_at, refresh.expires_at))
            return result.rowcount == 1

    def load(self, token, resource, *, refresh=False):
        column = 'refresh_hash' if refresh else 'access_hash'
        expiry = 'refresh_expires' if refresh else 'access_expires'
        # Both interpolated names are fixed internal identifiers, never user input.
        with self.database.connect() as db:
            row = db.execute(f"""
                SELECT client_id, subject, email, scopes, resource, access_expires, refresh_expires
                FROM lego_oauth_sessions WHERE {column} = %s AND resource = %s AND {expiry} > %s
            """, (token_hash(token), resource, int(time()))).fetchone()
        return StoredSession(*row) if row else None

    def rotate(self, old_token, session):
        access, refresh = session.access, session.refresh
        with self.database.connect() as db:
            # One successful update even if multiple workers loaded the same token.
            result = db.execute("""
                UPDATE lego_oauth_sessions
                SET refresh_hash = %s, access_hash = %s, scopes = %s, access_expires = %s
                WHERE refresh_hash = %s AND client_id = %s AND resource = %s
                  AND refresh_expires > %s
            """, (token_hash(refresh.token), token_hash(access.token), access.scopes, access.expires_at,
                  token_hash(old_token), access.client_id, access.resource, int(time())))
            return result.rowcount == 1

    def revoke(self, token, client_id, resource):
        hashed = token_hash(token)
        with self.database.connect() as db:
            db.execute("""
                DELETE FROM lego_oauth_sessions WHERE client_id = %s AND resource = %s
                AND (refresh_hash = %s OR access_hash = %s)
            """, (client_id, resource, hashed, hashed))
