import json
from collections.abc import Generator
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import Connection, create_engine, text

from payment_review.config import Settings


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
            if self.postgres:
                conn.execute(text("SELECT pg_advisory_xact_lock(621953)"))
            conn.execute(
                text("""
                CREATE TABLE IF NOT EXISTS cases (
                    id TEXT PRIMARY KEY, payload TEXT NOT NULL,
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)
            )

    def ensure(self, case_id: UUID, payload: dict) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO cases (id, payload) VALUES (:id, :payload) ON CONFLICT DO NOTHING"
                ),
                {"id": str(case_id), "payload": json.dumps(payload, sort_keys=True)},
            )

    @contextmanager
    def lock(self, case_id: UUID) -> Generator[dict | None]:
        with self.engine.begin() as conn:
            if not self.postgres:
                conn.exec_driver_sql("BEGIN IMMEDIATE")
            query = "SELECT payload FROM cases WHERE id = :id"
            if self.postgres:
                query += " FOR UPDATE"
            payload = conn.execute(text(query), {"id": str(case_id)}).scalar_one_or_none()
            yield json.loads(payload) if payload else None

    def ids(self) -> list[str]:
        with self.engine.connect() as conn:
            return list(
                conn.execute(
                    text("SELECT id FROM cases ORDER BY created_at DESC, id LIMIT 40")
                ).scalars()
            )


def lock_schema(conn: Connection, postgres: bool) -> None:
    if postgres:
        conn.execute(text("SELECT pg_advisory_xact_lock(621953)"))
