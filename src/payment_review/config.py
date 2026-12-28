import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    data_dir: Path = Path(".runtime")
    database_url: str = ""
    mode: str = "offline"
    reviewer: str = "reviewer"
    password: str = ""
    gcp_project: str = ""
    gcp_location: str = "global"
    generation_model: str = "gemini-2.5-flash"
    embedding_model: str = "gemini-embedding-001"

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            data_dir=Path(os.getenv("PAYMENT_DATA_DIR", ".runtime")),
            database_url=os.getenv("DATABASE_URL", ""),
            mode=os.getenv("PAYMENT_MODEL_MODE", "offline"),
            reviewer=os.getenv("PAYMENT_REVIEWER", "reviewer"),
            password=os.getenv("PAYMENT_REVIEW_PASSWORD", ""),
            gcp_project=os.getenv("GOOGLE_CLOUD_PROJECT", ""),
            gcp_location=os.getenv("GOOGLE_CLOUD_LOCATION", "global"),
            generation_model=os.getenv("PAYMENT_GENERATION_MODEL", "gemini-2.5-flash"),
            embedding_model=os.getenv("PAYMENT_EMBEDDING_MODEL", "gemini-embedding-001"),
        )

    def validate(self) -> None:
        if self.mode not in {"offline", "vertex"}:
            raise ValueError("PAYMENT_MODEL_MODE must be offline or vertex")
        if self.mode == "vertex" and not self.gcp_project:
            raise ValueError("Vertex mode requires GOOGLE_CLOUD_PROJECT")
        if self.database_url and not self.database_url.startswith("postgresql://"):
            raise ValueError("DATABASE_URL must use postgresql://")
        if os.getenv("K_SERVICE") and (len(self.password) < 16 or not self.database_url):
            raise ValueError("Cloud Run requires a review password and PostgreSQL")
