from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import model_validator


class RiskProfileUpdate(BaseModel):
    """Partial update schema for an account's Risk Engine settings."""

    risk_per_trade: Decimal | None = Field(
        default=None,
        gt=Decimal("0"),
        le=Decimal("1"),
    )

    max_risk_per_trade: Decimal | None = Field(
        default=None,
        gt=Decimal("0"),
        le=Decimal("1"),
    )

    max_portfolio_risk: Decimal | None = Field(
        default=None,
        gt=Decimal("0"),
        le=Decimal("1"),
    )

    max_daily_loss: Decimal | None = Field(
        default=None,
        gt=Decimal("0"),
        le=Decimal("1"),
    )

    max_drawdown: Decimal | None = Field(
        default=None,
        gt=Decimal("0"),
        le=Decimal("1"),
    )

    enforce_daily_loss_limit: bool | None = None
    enforce_drawdown_limit: bool | None = None
    ftmo_protection_enabled: bool | None = None

    max_open_positions: int | None = Field(
        default=None,
        ge=1,
    )

    max_positions_per_symbol: int | None = Field(
        default=None,
        ge=1,
    )

    min_position_size: Decimal | None = Field(
        default=None,
        gt=Decimal("0"),
    )

    max_position_size: Decimal | None = Field(
        default=None,
        gt=Decimal("0"),
    )

    max_portfolio_exposure: Decimal | None = Field(
        default=None,
        gt=Decimal("0"),
    )

    max_symbol_exposure: Decimal | None = Field(
        default=None,
        gt=Decimal("0"),
    )

    max_strategy_exposure: Decimal | None = Field(
        default=None,
        gt=Decimal("0"),
    )

    require_stop_loss: bool | None = None

    min_risk_reward: Decimal | None = Field(
        default=None,
        gt=Decimal("0"),
    )

    @model_validator(mode="after")
    def reject_explicit_nulls(self):
        for field_name in self.model_fields_set:
            if getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null.")

        if not self.model_fields_set:
            raise ValueError("At least one risk setting must be supplied.")

        return self


class RiskProfileResponse(BaseModel):
    """Risk profile returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    account_id: UUID

    risk_per_trade: Decimal
    max_risk_per_trade: Decimal
    max_portfolio_risk: Decimal

    max_daily_loss: Decimal
    max_drawdown: Decimal
    ftmo_protection_enabled: bool

    enforce_daily_loss_limit: bool
    enforce_drawdown_limit: bool

    max_open_positions: int
    max_positions_per_symbol: int

    min_position_size: Decimal
    max_position_size: Decimal

    max_portfolio_exposure: Decimal
    max_symbol_exposure: Decimal
    max_strategy_exposure: Decimal

    require_stop_loss: bool
    min_risk_reward: Decimal

    created_at: datetime
    updated_at: datetime
