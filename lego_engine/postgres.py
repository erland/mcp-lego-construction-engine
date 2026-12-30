"""Model persistence in a dedicated database on an external PostgreSQL server."""
from os import environ


class PostgresModels:
    def __init__(self, settings):
        import psycopg
        from psycopg.types.json import Jsonb
        self._connect = psycopg.connect
        self._json = Jsonb
        self._settings = settings
        self.migrate()

    @classmethod
    def from_env(cls, env=None):
        env = environ if env is None else env
        keys = ('PGHOST', 'PGPORT', 'PGUSER', 'PGPASSWORD', 'PGDATABASE', 'PGSSLMODE')
        if not any(env.get(key) for key in keys):
            return None
        required = ('PGHOST', 'PGUSER', 'PGPASSWORD', 'PGDATABASE')
        missing = [key for key in required if not env.get(key)]
        if missing:
            raise ValueError('Missing PostgreSQL settings: ' + ', '.join(missing))
        return cls(dict(host=env['PGHOST'], port=env.get('PGPORT') or '5432',
                        user=env['PGUSER'], password=env['PGPASSWORD'], dbname=env['PGDATABASE'],
                        sslmode=env.get('PGSSLMODE') or 'prefer', connect_timeout=5))

    def connect(self):
        # Pass credentials separately, including passwords requiring URI escaping.
        return self._connect(**self._settings)

    def migrate(self):
        with self.connect() as db:
            db.execute("SELECT pg_advisory_xact_lock(76315843047533001)")
            db.execute("""
                CREATE TABLE IF NOT EXISTS lego_schema_migrations (
                    version integer PRIMARY KEY
                )
            """)
            versions = {row[0] for row in db.execute("SELECT version FROM lego_schema_migrations")}
            if versions - {1, 2, 3, 4, 5}:
                raise ValueError('Database schema is newer than this engine')
            if 1 not in versions:
                db.execute("""
                    CREATE TABLE lego_models (
                        model_id text PRIMARY KEY,
                        owner text,
                        revision bigint NOT NULL CHECK (revision >= 0),
                        snapshot jsonb NOT NULL,
                        updated_at timestamptz NOT NULL DEFAULT now()
                    )
                """)
                db.execute("CREATE INDEX lego_models_owner_updated ON lego_models (owner, updated_at DESC, model_id)")
                db.execute("INSERT INTO lego_schema_migrations (version) VALUES (1)")

            if 2 not in versions:
                db.execute("""
                    CREATE TABLE lego_oauth_clients (
                        client_id text PRIMARY KEY,
                        metadata text NOT NULL
                    )
                """)
                db.execute("""
                    CREATE TABLE lego_oauth_sessions (
                        refresh_hash text PRIMARY KEY,
                        access_hash text UNIQUE NOT NULL,
                        client_id text NOT NULL REFERENCES lego_oauth_clients(client_id),
                        subject text NOT NULL,
                        email text NOT NULL,
                        scopes text[] NOT NULL,
                        resource text NOT NULL,
                        access_expires bigint NOT NULL,
                        refresh_expires bigint NOT NULL
                    )
                """)
                db.execute("CREATE INDEX lego_oauth_expiry ON lego_oauth_sessions (refresh_expires)")
                db.execute("INSERT INTO lego_schema_migrations (version) VALUES (2)")

            if 3 not in versions:
                db.execute("""
                    CREATE TABLE lego_web_sessions (
                        token_hash text PRIMARY KEY,
                        subject text NOT NULL,
                        email text NOT NULL,
                        origin text NOT NULL,
                        expires_at bigint NOT NULL
                    )
                """)
                db.execute("CREATE INDEX lego_web_expiry ON lego_web_sessions (expires_at)")
                db.execute("INSERT INTO lego_schema_migrations (version) VALUES (3)")

            if 4 not in versions:
                # Lock against concurrent legacy writers until trigger and baseline
                # snapshots are committed together.
                db.execute("LOCK TABLE lego_models IN SHARE ROW EXCLUSIVE MODE")
                db.execute("""
                    CREATE TABLE lego_model_revisions (
                        model_id text NOT NULL REFERENCES lego_models(model_id) ON DELETE CASCADE,
                        revision bigint NOT NULL CHECK (revision >= 0),
                        snapshot jsonb NOT NULL,
                        saved_at timestamptz NOT NULL,
                        backfilled boolean NOT NULL DEFAULT false,
                        PRIMARY KEY (model_id, revision)
                    )
                """)
                db.execute("""
                    INSERT INTO lego_model_revisions (model_id, revision, snapshot, saved_at, backfilled)
                    SELECT model_id, revision, snapshot, updated_at, true FROM lego_models
                """)
                # The trigger runs in the same transaction as the successful CAS.
                # This also captures revisions written by an older running worker.
                db.execute("""
                    CREATE FUNCTION lego_record_model_revision() RETURNS trigger
                    LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
                    BEGIN
                        INSERT INTO lego_model_revisions (model_id, revision, snapshot, saved_at)
                        VALUES (NEW.model_id, NEW.revision, NEW.snapshot, NEW.updated_at);
                        RETURN NEW;
                    END;
                    $$
                """)
                db.execute("""
                    CREATE TRIGGER lego_record_model_revision
                    AFTER INSERT OR UPDATE OF revision ON lego_models
                    FOR EACH ROW EXECUTE FUNCTION lego_record_model_revision()
                """)
                db.execute("INSERT INTO lego_schema_migrations (version) VALUES (4)")

            if 5 not in versions:
                # One picture per model, of the revision last shown. No data is
                # a model too complex to draw, with the message saying so.
                db.execute("""
                    CREATE TABLE lego_thumbnails (
                        model_id text PRIMARY KEY REFERENCES lego_models(model_id) ON DELETE CASCADE,
                        revision bigint NOT NULL,
                        renderer integer NOT NULL,
                        data bytea,
                        message text
                    )
                """)
                db.execute("INSERT INTO lego_schema_migrations (version) VALUES (5)")

    def create(self, model_id, owner, snapshot):
        with self.connect() as db:
            db.execute("INSERT INTO lego_models (model_id, owner, revision, snapshot) VALUES (%s, %s, 0, %s)",
                       (model_id, owner, self._json(snapshot)))

    def load(self, model_id, owner):
        with self.connect() as db:
            return db.execute(
                "SELECT revision, snapshot FROM lego_models WHERE model_id = %s AND owner IS NOT DISTINCT FROM %s",
                (model_id, owner)).fetchone()

    def load_revision(self, model_id, owner, revision):
        """Read a historical snapshot through the current owner boundary."""
        with self.connect() as db:
            return db.execute("""
                SELECT r.snapshot FROM lego_model_revisions r
                JOIN lego_models m ON m.model_id = r.model_id
                WHERE r.model_id = %s AND m.owner IS NOT DISTINCT FROM %s AND r.revision = %s
            """, (model_id, owner, revision)).fetchone()

    def list_revisions(self, model_id, owner, limit, before_revision=None):
        with self.connect() as db:
            # One statement, including owner and cursor, avoids leaking deleted
            # or foreign revisions between separate authorization/read queries.
            rows = db.execute("""
                SELECT r.revision, r.saved_at, jsonb_array_length(r.snapshot->'pieces'),
                       r.snapshot->>'name', r.backfilled, r.revision = m.revision
                FROM lego_model_revisions r JOIN lego_models m ON m.model_id = r.model_id
                WHERE r.model_id = %s AND m.owner IS NOT DISTINCT FROM %s
                    AND (%s::bigint IS NULL OR r.revision < %s)
                ORDER BY r.revision DESC LIMIT %s
            """, (model_id, owner, before_revision, before_revision, limit)).fetchall()
            if not rows and db.execute("""
                SELECT 1 FROM lego_models WHERE model_id = %s AND owner IS NOT DISTINCT FROM %s
            """, (model_id, owner)).fetchone() is None:
                raise ValueError('Unknown model')
        return [dict(revision=rev, saved_at=saved.isoformat(), piece_count=count,
                     name=name, backfilled=backfilled, current=current)
                for rev,saved,count,name,backfilled,current in rows]

    def save(self, model_id, owner, revision, snapshot):
        """Compare-and-swap: commit the whole new revision or nothing."""
        with self.connect() as db:
            result = db.execute("""
                UPDATE lego_models SET revision = revision + 1, snapshot = %s, updated_at = now()
                WHERE model_id = %s AND owner IS NOT DISTINCT FROM %s AND revision = %s
            """, (self._json(snapshot), model_id, owner, revision))
            if result.rowcount != 1:
                raise ValueError('Stale revision: model changed; inspect it again')

    def delete(self, model_id, owner, revision):
        with self.connect() as db:
            result = db.execute("""
                DELETE FROM lego_models WHERE model_id = %s AND owner IS NOT DISTINCT FROM %s
                    AND revision = %s
            """, (model_id, owner, revision))
            if result.rowcount != 1:
                raise ValueError('Stale revision: model changed; inspect it again')

    def load_thumbnail(self, model_id, owner, revision, renderer):
        """(data, message) kept for the current revision of the owner's model, or None."""
        with self.connect() as db:
            return db.execute("""
                SELECT t.data, t.message FROM lego_thumbnails t JOIN lego_models m ON m.model_id = t.model_id
                WHERE t.model_id = %s AND m.owner IS NOT DISTINCT FROM %s AND m.revision = %s
                    AND t.revision = m.revision AND t.renderer = %s
            """, (model_id, owner, revision, renderer)).fetchone()

    def save_thumbnail(self, model_id, owner, revision, renderer, data, message=None):
        """Keep a picture, unless the model has moved on since it was drawn."""
        with self.connect() as db:
            db.execute("""
                INSERT INTO lego_thumbnails (model_id, revision, renderer, data, message)
                SELECT model_id, revision, %s, %s, %s FROM lego_models
                WHERE model_id = %s AND owner IS NOT DISTINCT FROM %s AND revision = %s
                ON CONFLICT (model_id) DO UPDATE SET revision = excluded.revision,
                    renderer = excluded.renderer, data = excluded.data, message = excluded.message
            """, (renderer, data, message, model_id, owner, revision))

    def model_roles(self, owner, model_ids):
        """Portal-only provenance hints; current owner rows, no historical inference."""
        with self.connect() as db:
            rows = db.execute("""
                WITH sources AS (
                    SELECT DISTINCT g.value->>'source_model_id' AS source_id
                    FROM lego_models m
                    CROSS JOIN LATERAL jsonb_each(CASE WHEN jsonb_typeof(m.snapshot->'submodels') = 'object'
                        THEN m.snapshot->'submodels' ELSE '{}'::jsonb END) g
                    WHERE m.owner IS NOT DISTINCT FROM %s
                        AND g.value->>'source_model_id' = ANY(%s)
                )
                SELECT m.model_id, m.snapshot->'draft_origin', s.source_id IS NOT NULL, m.updated_at
                FROM lego_models m LEFT JOIN sources s ON s.source_id=m.model_id
                WHERE m.owner IS NOT DISTINCT FROM %s AND m.model_id = ANY(%s)
            """, (owner,model_ids,owner,model_ids)).fetchall()
        return {key: {'draft_origin':origin,'mounted_source':used,'updated_at':updated}
                for key,origin,used,updated in rows}

    def list_models(self, owner, limit, offset, query=None):
        with self.connect() as db:
            rows = db.execute("""
                SELECT model_id, revision, jsonb_array_length(snapshot->'pieces'), snapshot->>'name'
                FROM lego_models WHERE owner IS NOT DISTINCT FROM %s
                    AND (%s::text IS NULL OR strpos(lower(coalesce(snapshot->>'name', '')), lower(%s)) > 0
                         OR starts_with(model_id, lower(%s)))
                ORDER BY updated_at DESC, model_id LIMIT %s OFFSET %s
            """, (owner, query, query, query, limit, offset)).fetchall()
        return [dict(model_id=model_id, revision=revision, piece_count=count,
                     **({'name': name} if name is not None else {}))
                for model_id, revision, count, name in rows]
