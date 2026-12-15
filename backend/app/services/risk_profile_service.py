from uuid import UUID

from pydantic import ValidationError

from risk.config import RiskConfig

from app.database.models.risk_profile import RiskProfile
from app.repositories.risk_profile_repository import (
    RiskProfileRepository,
)


PROFILE_CONFIG_FIELDS = (
    "risk_per_trade",
    "max_risk_per_trade",
    "max_portfolio_risk",
    "max_daily_loss",
    "max_drawdown",
    "enforce_daily_loss_limit",
    "enforce_drawdown_limit",
    "max_open_positions",
    "max_positions_per_symbol",
    "min_position_size",
    "max_position_size",
    "max_portfolio_exposure",
    "max_symbol_exposure",
    "max_strategy_exposure",
    "require_stop_loss",
    "min_risk_reward",
)


class RiskProfileService:
    """Business logic for persisted account-level risk configuration."""

    def __init__(
        self,
        repository: RiskProfileRepository,
    ):
        self.repository = repository

    async def get_or_create_profile(
        self,
        account_id: UUID,
    ) -> RiskProfile:
        profile = await self.repository.get_by_account(account_id)

        if profile is None:
            profile = await self.repository.create_default(account_id)

        return profile

    @staticmethod
    def _profile_config_data(
        profile: RiskProfile,
    ) -> dict:
        return {
            field: getattr(profile, field)
            for field in PROFILE_CONFIG_FIELDS
        }

    @staticmethod
    def _validate_config(
        data: dict,
    ) -> RiskConfig:
        try:
            config = RiskConfig.model_validate(data)
        except ValidationError as exc:
            messages = "; ".join(
                error["msg"] for error in exc.errors()
            )

            raise ValueError(
                f"Invalid risk configuration: {messages}"
            ) from exc

        if config.risk_per_trade > config.max_risk_per_trade:
            raise ValueError(
                "Risk per trade cannot exceed maximum risk per trade."
            )

        if config.risk_per_trade > config.max_portfolio_risk:
            raise ValueError(
                "Risk per trade cannot exceed maximum portfolio risk."
            )

        if config.min_position_size > config.max_position_size:
            raise ValueError(
                "Minimum position size cannot exceed maximum position size."
            )

        return config

    async def get_risk_config(
        self,
        account_id: UUID,
    ) -> RiskConfig:
        """
        Load the current persisted settings as a validated RiskConfig.

        This is called by the live context provider for risk evaluation.
        """

        profile = await self.get_or_create_profile(account_id)

        return self._validate_config(
            self._profile_config_data(profile)
        )

    async def update_profile(
        self,
        account_id: UUID,
        update_data: dict,
    ) -> RiskProfile:
        profile = await self.get_or_create_profile(account_id)

        candidate = self._profile_config_data(profile)

        # Only validate fields belonging to the general Risk Engine.
        # FTMO protection is a separate account-level setting.
        risk_update_data = {
            field: value
            for field, value in update_data.items()
            if field in PROFILE_CONFIG_FIELDS
        }

        candidate.update(risk_update_data)

        # Validate the complete resulting general risk configuration.
        self._validate_config(candidate)

        # Persist both general risk settings and FTMO settings.
        return await self.repository.update(
            profile,
            **update_data,
        )