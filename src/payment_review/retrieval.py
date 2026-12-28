import hashlib
import json
from datetime import date
from importlib.resources import files
from typing import Literal

from pydantic import BaseModel, Field, TypeAdapter, model_validator
from sqlalchemy import text

from payment_review.models import Queue
from payment_review.provider import DIMENSIONS, Provider, words
from payment_review.storage import Cases, lock_schema

Method = Literal["lexical", "dense", "hybrid"]


class Policy(BaseModel):
    id: str
    queue: Queue
    title: str
    from_date: date
    to_date: date | None
    action: str
    text: str = Field(min_length=1, max_length=900)

    @model_validator(mode="after")
    def check_interval(self) -> "Policy":
        if self.to_date and self.to_date <= self.from_date:
            raise ValueError("invalid policy interval")
        return self

    def passage(self) -> dict:
        return self.model_dump(mode="json") | {"market": "EEA", "start": 0, "end": len(self.text)}

    def document(self) -> str:
        return f"{self.queue} {self.title} {self.text}"


def corpus() -> list[Policy]:
    data = files("payment_review").joinpath("data/policies.json").read_text(encoding="utf-8")
    return TypeAdapter(list[Policy]).validate_json(data)


def rank_fusion(*lists: list[str]) -> list[str]:
    scores: dict[str, float] = {}
    for ranked in lists:
        for i, policy_id in enumerate(ranked, start=1):
            scores[policy_id] = scores.get(policy_id, 0) + 1 / (60 + i)
    return sorted(scores, key=lambda policy_id: (-scores[policy_id], policy_id))


class PolicyIndex:
    def __init__(self, cases: Cases, provider: Provider) -> None:
        self.engine = cases.engine
        self.postgres = cases.postgres
        self.provider = provider

    def setup(self) -> None:
        with self.engine.begin() as conn:
            lock_schema(conn, self.postgres)
            vector_type = "TEXT"
            if self.postgres:
                conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
                vector_type = f"vector({DIMENSIONS})"
            conn.execute(
                text(f"""
                CREATE TABLE IF NOT EXISTS policies (
                    id TEXT NOT NULL, version TEXT NOT NULL, checksum TEXT NOT NULL,
                    from_date TEXT NOT NULL, to_date TEXT, queue TEXT NOT NULL,
                    document TEXT NOT NULL, payload TEXT NOT NULL, embedding {vector_type} NOT NULL,
                    PRIMARY KEY (id, version)
                )
            """)
            )

    def ingest(self, policies: list[Policy]) -> int:
        by_id = {policy.id: policy for policy in policies}
        if len(by_id) != len(policies):
            raise ValueError("duplicate policy IDs")
        with self.engine.begin() as conn:
            lock_schema(conn, self.postgres)
            existing = dict(
                conn.execute(
                    text("SELECT id, checksum FROM policies WHERE version = :version"),
                    {"version": self.provider.embedding_version},
                ).all()
            )
            missing = []
            for policy in policies:
                payload = policy.model_dump_json()
                checksum = hashlib.sha256(payload.encode()).hexdigest()
                if policy.id in existing:
                    if existing[policy.id] != checksum:
                        raise ValueError(f"versioned policy changed in place: {policy.id}")
                else:
                    missing.append((policy, payload, checksum))
            if not missing:
                return 0
            vectors = self.provider.embed(
                [policy.document() for policy, _, _ in missing], task="RETRIEVAL_DOCUMENT"
            )
            vector_expr = "CAST(:embedding AS vector)" if self.postgres else ":embedding"
            query = text(f"""
                INSERT INTO policies
                (id, version, checksum, from_date, to_date, queue, document, payload, embedding)
                VALUES (:id, :version, :checksum, :start, :end, :queue, :document, :payload,
                        {vector_expr})
                ON CONFLICT DO NOTHING
            """)
            for (policy, payload, checksum), vector in zip(missing, vectors, strict=True):
                conn.execute(
                    query,
                    {
                        "id": policy.id,
                        "version": self.provider.embedding_version,
                        "checksum": checksum,
                        "start": policy.from_date.isoformat(),
                        "end": policy.to_date.isoformat() if policy.to_date else None,
                        "queue": policy.queue,
                        "document": policy.document(),
                        "payload": payload,
                        "embedding": json.dumps(vector, separators=(",", ":")),
                    },
                )
            return len(missing)

    def evaluate(
        self,
        query: str,
        as_of: date,
        *,
        queue: Queue | None = None,
        method: Method = "hybrid",
        k: int = 3,
    ) -> tuple[list[Policy], set[str]]:
        params = {
            "day": as_of.isoformat(),
            "version": self.provider.embedding_version,
            "query": query,
        }
        where = "version = :version AND from_date <= :day AND (to_date IS NULL OR :day < to_date)"
        if queue:
            where += " AND queue = :queue"
            params["queue"] = queue
        params["terms"] = " | ".join(sorted(set(words(query))))
        with self.engine.connect() as conn:
            rows = (
                conn.execute(
                    text(f"SELECT id, payload, document FROM policies WHERE {where}"), params
                )
                .mappings()
                .all()
            )
            if not rows:
                return [], set()
            policies = {row["id"]: Policy.model_validate_json(row["payload"]) for row in rows}
            if method == "dense":
                lexical = []
            elif self.postgres and params["terms"]:
                lexical = list(
                    conn.execute(
                        text(f"""
                    SELECT id FROM policies WHERE {where}
                    AND to_tsvector('english', document) @@ to_tsquery('english', :terms)
                    ORDER BY ts_rank(to_tsvector('english', document),
                                     to_tsquery('english', :terms)) DESC, id
                """),
                        params,
                    ).scalars()
                )
            else:
                tokens = set(words(query))
                overlap = {
                    row["id"]: len(tokens.intersection(words(row["document"]))) for row in rows
                }
                lexical = sorted(
                    (pid for pid in overlap if overlap[pid]), key=lambda pid: (-overlap[pid], pid)
                )
            dense = []
            if method != "lexical":
                vector = self.provider.embed([query], task="RETRIEVAL_QUERY")[0]
                if self.postgres:
                    params["vector"] = json.dumps(vector, separators=(",", ":"))
                    dense = list(
                        conn.execute(
                            text(f"""
                        SELECT id FROM policies WHERE {where}
                        ORDER BY embedding <=> CAST(:vector AS vector), id
                    """),
                            params,
                        ).scalars()
                    )
                else:
                    stored = conn.execute(
                        text(f"SELECT id, embedding FROM policies WHERE {where}"), params
                    )
                    similarity = {
                        pid: sum(a * b for a, b in zip(vector, json.loads(value), strict=True))
                        for pid, value in stored
                    }
                    dense = sorted(similarity, key=lambda pid: (-similarity[pid], pid))
        ranked = rank_fusion(lexical, dense)
        return [policies[pid] for pid in ranked[:k]], {item.action for item in policies.values()}
