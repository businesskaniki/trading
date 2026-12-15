from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import field_validator


class FTMOChallengeCreate(BaseModel):
    """Request schema for configuring an FTMO 2-Step challenge."""

    initial_capital: Decimal = Field(
        gt=Decimal("0"),
    )

    phase: Literal["CHALLENGE", "VERIFICATION"] = "CHALLENGE"

    @field_validator("initial_capital")
    @classmethod
    def validate_initial_capital(cls, value: Decimal) -> Decimal:
        if not value.is_finite() or value <= Decimal("0"):
            raise ValueError(
                "Initial challenge capital must be a finite positive amount."
            )

        return value


class FTMOVerificationAccountAssign(BaseModel):
    """Request to assign a new account to the Verification phase."""

    verification_account_id: UUID


class FTMOChallengeResponse(BaseModel):
    """Persistent FTMO challenge state returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    account_id: UUID
    phase_account_id: UUID

    initial_capital: Decimal

    phase: Literal["CHALLENGE", "VERIFICATION"]
    phase_started_at: datetime

    challenge_status: Literal["ACTIVE", "PASSED", "FAILED"]

    daily_reference_date: date | None
    daily_start_balance: Decimal | None

    trading_days_count: int
    last_trading_date: date | None

    trading_locked: bool
    lock_reason: str | None
    locked_at: datetime | None

    created_at: datetime
    updated_at: datetime
