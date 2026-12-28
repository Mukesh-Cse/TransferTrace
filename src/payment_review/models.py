from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

Queue = Literal["duplicate", "delayed", "failed", "disputed"]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)]


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CaseInput(InputModel):
    as_of: date
    market: Literal["EEA"] = "EEA"
    channel: Literal["instant", "standard"]
    status: Literal["posted", "pending", "rejected", "unknown"]
    amount_minor: int | None = None
    age_hours: int
    retry_count: int
    repeated_posting: bool = False
    customer_denies: bool = False
    rejection_record: bool = False
    description: ShortText

    @field_validator("age_hours", "retry_count", "amount_minor")
    @classmethod
    def bounded_non_negative(cls, value: int | None) -> int | None:
        if value is not None and not 0 <= value <= 1_000_000_000:
            raise ValueError("outside supported range")
        return value


class ReviewInput(InputModel):
    operation_id: Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{8,64}$")]
    expected_revision: Annotated[int, Field(ge=1)]
    decision: Literal["approve", "revise", "defer"]
    note: ShortText
