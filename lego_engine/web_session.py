"""Browser sessions of the portal: pending sign-ins and signed-in cookies."""
from dataclasses import dataclass
from time import time
from .auth import SESSION_SECONDS

SESSION_COOKIE = '__Host-lego-web'
LOGIN_COOKIE = '__Secure-lego-web-login'
STATE_PREFIX = 'web-'


@dataclass(frozen=True)
class WebLogin:
    nonce: str
    verifier: str
    cookie_hash: str
    expires_at: float


class WebSessions:
    """Hash-only, origin-bound browser sessions, durable when PG is configured."""
    def __init__(self, database, origin):
        self.database = database
        self.origin = origin
        self.local = {}

    def create(self, hashed, subject, email):
        now = int(time())
        if self.database is None:
            self.local = {key: row for key, row in self.local.items() if row[2] > now}
            if len(self.local) >= 1024:
                return False
            self.local[hashed] = (subject, email, now + SESSION_SECONDS)
            return True
        with self.database.connect() as db:
            db.execute("SELECT pg_advisory_xact_lock(76315843047533004)")
            db.execute("DELETE FROM lego_web_sessions WHERE expires_at <= %s", (now,))
            result = db.execute("""
                INSERT INTO lego_web_sessions (token_hash, subject, email, origin, expires_at)
                SELECT %s, %s, %s, %s, %s WHERE (SELECT COUNT(*) FROM lego_web_sessions) < 1024
            """, (hashed, subject, email, self.origin, now + SESSION_SECONDS))
            return result.rowcount == 1

    def load(self, hashed):
        now = int(time())
        if self.database is None:
            row = self.local.get(hashed)
            return row[:2] if row and row[2] > now else None
        with self.database.connect() as db:
            return db.execute("""
                SELECT subject, email FROM lego_web_sessions
                WHERE token_hash = %s AND origin = %s AND expires_at > %s
            """, (hashed, self.origin, now)).fetchone()

    def delete(self, hashed):
        if self.database is None:
            self.local.pop(hashed, None)
        else:
            with self.database.connect() as db:
                db.execute("DELETE FROM lego_web_sessions WHERE token_hash = %s AND origin = %s",
                           (hashed, self.origin))
