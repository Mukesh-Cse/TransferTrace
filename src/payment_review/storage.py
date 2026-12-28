import json
from collections.abc import Generator
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import Connection, create_engine, inspect, text

from payment_review.config import Settings

WORKSPACE = "workspace"


class Cases:
    """Case identity and per-thread serialization, separate from the graph checkpoints."""

    def __init__(self, settings: Settings) -> None:
        self.postgres = bool(settings.database_url)
        if self.postgres:
            url = settings.database_url.replace("postgresql://", "postgresql+psycopg://", 1)
            self.engine = create_engine(url, pool_size=4, max_overflow=4, pool_pre_ping=True)
        else:
            settings.data_dir.mkdir(parents=True, exist_ok=True)
            self.engine = create_engine(
                f"sqlite:///{settings.data_dir / 'app.db'}", connect_args={"timeout": 35}
            )

    def setup(self) -> None:
        with self.engine.begin() as conn:
            if not self.postgres:
                conn.exec_driver_sql("BEGIN IMMEDIATE")
            lock_schema(conn, self.postgres)
            conn.execute(
                text("""
                CREATE TABLE IF NOT EXISTS cases (
                    id TEXT PRIMARY KEY, payload TEXT NOT NULL,
                    owner TEXT NOT NULL DEFAULT 'workspace',
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)
            )
            if "owner" not in {column["name"] for column in inspect(conn).get_columns("cases")}:
                conn.execute(
                    text("ALTER TABLE cases ADD COLUMN owner TEXT NOT NULL DEFAULT 'workspace'")
                )
            conn.execute(
                text("CREATE INDEX IF NOT EXISTS cases_owner_created ON cases (owner, created_at)")
            )

    def ensure(self, case_id: UUID, payload: dict, owner: str = WORKSPACE) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO cases (id, payload, owner) VALUES (:id, :payload, :owner) ON CONFLICT DO NOTHING"
                ),
                {
                    "id": str(case_id),
                    "payload": json.dumps(payload, sort_keys=True),
                    "owner": owner,
                },
            )

    @contextmanager
    def lock(self, case_id: UUID, owner: str = WORKSPACE) -> Generator[dict | None]:
        with self.engine.begin() as conn:
            if not self.postgres:
                conn.exec_driver_sql("BEGIN IMMEDIATE")
            query = "SELECT payload FROM cases WHERE id = :id AND owner = :owner"
            if self.postgres:
                query += " FOR UPDATE"
            payload = conn.execute(
                text(query), {"id": str(case_id), "owner": owner}
            ).scalar_one_or_none()
            yield json.loads(payload) if payload else None

    def owns(self, case_id: UUID, owner: str) -> bool:
        with self.engine.connect() as conn:
            return (
                conn.execute(
                    text("SELECT 1 FROM cases WHERE id = :id AND owner = :owner"),
                    {"id": str(case_id), "owner": owner},
                ).scalar_one_or_none()
                is not None
            )

    def ids(self, owner: str = WORKSPACE) -> list[str]:
        with self.engine.connect() as conn:
            return list(
                conn.execute(
                    text(
                        "SELECT id FROM cases WHERE owner = :owner ORDER BY created_at DESC, id LIMIT 40"
                    ),
                    {"owner": owner},
                ).scalars()
            )


def lock_schema(conn: Connection, postgres: bool) -> None:
    if postgres:
        conn.execute(text("SELECT pg_advisory_xact_lock(621953)"))
