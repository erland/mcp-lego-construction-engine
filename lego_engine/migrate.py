"""One-shot migration gate for the external PostgreSQL database."""
from .postgres import PostgresModels


def main():
    try:
        storage = PostgresModels.from_env()
        if storage is None:
            raise ValueError('PostgreSQL configuration is required for migration')
    except ValueError as error:
        raise SystemExit(str(error)) from None
    with storage.connect() as db:
        versions = [str(row[0]) for row in db.execute(
            "SELECT version FROM lego_schema_migrations ORDER BY version")]
    print("Verified migrations: " + ", ".join(versions))


if __name__ == '__main__':
    main()
