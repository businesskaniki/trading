from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy.exc import IntegrityError

from app.core.constants import BrokerType
from app.database.models.ftmo_challenge import FTMOChallengeState
from app.database.models.risk_profile import RiskProfile
from app.repositories.ftmo_challenge_repository import (
    FTMOChallengeRepository,
)
from app.repositories.risk_profile_repository import (
    RiskProfileRepository,
)
from app.repositories.trading_account_repository import (
    TradingAccountRepository,
)


class FTMOChallengeService:
    """Business logic for persistent FTMO challenge configuration."""

    VALID_PHASES = {
        "CHALLENGE",
        "VERIFICATION",
    }

    def __init__(
        self,
        repository: FTMOChallengeRepository,
        trading_account_repository: TradingAccountRepository,
        risk_profile_repository: RiskProfileRepository,
    ) -> None:
        self.repository = repository
        self.trading_account_repository = trading_account_repository
        self.risk_profile_repository = risk_profile_repository

    async def get_state(
        self,
        account_id: UUID,
    ) -> FTMOChallengeState | None:
        """Return the challenge by original or active phase account."""

        state = await self.repository.get_by_account(account_id)

        if state is not None:
            return state

        return await self.repository.get_by_phase_account(account_id)

    async def configure_challenge(
        self,
        account_id: UUID,
        *,
        initial_capital: Decimal,
        phase: str = "CHALLENGE",
    ) -> FTMOChallengeState:
        """
        Create the original FTMO challenge configuration.

        Initial capital is explicitly supplied by the user. It is never
        inferred from the broker's current balance or equity.

        Existing challenge baselines cannot be silently overwritten.
        """

        if not isinstance(initial_capital, Decimal):
            initial_capital = Decimal(str(initial_capital))

        if not initial_capital.is_finite() or initial_capital <= Decimal("0"):
            raise ValueError(
                "Initial challenge capital must be a finite positive amount."
            )

        normalized_phase = phase.strip().upper()

        if normalized_phase not in self.VALID_PHASES:
            raise ValueError("Phase must be CHALLENGE or VERIFICATION.")

        existing = await self.repository.get_by_account(account_id)

        if existing is not None:
            if (
                existing.initial_capital != initial_capital
                or existing.phase != normalized_phase
            ):
                raise ValueError(
                    "An FTMO challenge is already configured for this account. "
                    "Its original capital and phase cannot be overwritten "
                    "through initial configuration."
                )

            return existing

        state = await self.repository.create(
            account_id=account_id,
            initial_capital=initial_capital,
            phase=normalized_phase,
        )

        if state.initial_capital != initial_capital or state.phase != normalized_phase:
            raise ValueError(
                "An FTMO challenge was configured concurrently with "
                "different initial settings. The existing baseline "
                "has been preserved."
            )

        return state

    async def assign_verification_account(
        self,
        original_account_id: UUID,
        verification_account_id: UUID,
        *,
        user_id: UUID,
    ) -> FTMOChallengeState:
        """
        Advance a passed Challenge to Verification on a new MT5 account.

        The original account and initial capital remain attached to the
        challenge record. Only phase-specific account and tracking fields
        are changed.
        """

        state = await self.repository.get_by_account(original_account_id)

        if state is None:
            raise LookupError("FTMO challenge configuration was not found.")

        if state.phase != "CHALLENGE":
            raise ValueError(
                "A Verification account can only be assigned after the "
                "Challenge phase."
            )

        if state.challenge_status != "PASSED":
            raise ValueError(
                "The Challenge must be marked PASSED before assigning "
                "a Verification account."
            )

        if verification_account_id == original_account_id:
            raise ValueError(
                "Verification must use the new MT5 account issued for "
                "the Verification phase."
            )

        verification_account = await self.trading_account_repository.get_by_id_and_user(
            account_id=verification_account_id,
            user_id=user_id,
        )

        if verification_account is None:
            raise LookupError(
                "Verification trading account was not found for this user."
            )

        if verification_account.broker != BrokerType.MT5:
            raise ValueError("The Verification account must use the MT5 broker.")

        if not verification_account.active:
            raise ValueError("The Verification trading account is not active in AQE.")

        existing_assignment = await self.repository.get_by_phase_account(
            verification_account_id
        )

        if existing_assignment is not None and existing_assignment.id != state.id:
            raise ValueError(
                "This trading account is already assigned to another " "FTMO challenge."
            )

        db = self.repository.db

        try:
            # Enable the existing FTMO switch on the new phase account.
            risk_profile = await self.risk_profile_repository.get_by_account(
                verification_account_id
            )

            if risk_profile is None:
                risk_profile = RiskProfile(
                    account_id=verification_account_id,
                    ftmo_protection_enabled=True,
                )
                db.add(risk_profile)
            else:
                risk_profile.ftmo_protection_enabled = True
                db.add(risk_profile)

            # Advance the existing challenge record to Verification.
            now = datetime.now(timezone.utc)

            state.phase = "VERIFICATION"
            state.phase_account_id = verification_account_id
            state.challenge_status = "ACTIVE"
            state.phase_started_at = now

            # Reset all phase-specific tracking.
            state.daily_reference_date = None
            state.daily_start_balance = None
            state.trading_days_count = 0
            state.last_trading_date = None

            # A Challenge-phase lock must not carry into Verification.
            state.trading_locked = False
            state.lock_reason = None
            state.locked_at = None

            db.add(state)
            await db.commit()
            await db.refresh(state)

            return state

        except IntegrityError as exc:
            await db.rollback()
            raise ValueError(
                "The Verification account is already assigned to an " "FTMO challenge."
            ) from exc
