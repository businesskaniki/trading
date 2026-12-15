from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models.ftmo_challenge import FTMOChallengeState


class FTMOChallengeRepository:
    """Database operations for persistent FTMO challenge state."""

    ALLOWED_UPDATE_FIELDS = {
        "initial_capital",
        "phase",
        "phase_account_id",
        "challenge_status",
        "phase_started_at",
        "daily_reference_date",
        "daily_start_balance",
        "trading_days_count",
        "last_trading_date",
        "trading_locked",
        "lock_reason",
        "locked_at",
    }

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_by_account(
        self,
        account_id: UUID,
    ) -> FTMOChallengeState | None:
        """Return the challenge by its original Challenge account."""

        result = await self.db.execute(
            select(FTMOChallengeState).where(
                FTMOChallengeState.account_id == account_id,
            )
        )

        return result.scalar_one_or_none()

    async def get_by_phase_account(
        self,
        account_id: UUID,
    ) -> FTMOChallengeState | None:
        """Return the challenge assigned to the account's active phase."""

        result = await self.db.execute(
            select(FTMOChallengeState).where(
                FTMOChallengeState.phase_account_id == account_id,
            )
        )

        return result.scalar_one_or_none()

    async def create(
        self,
        *,
        account_id: UUID,
        initial_capital,
        phase: str = "CHALLENGE",
    ) -> FTMOChallengeState:
        """Create a challenge using the original account for its first phase."""

        state = FTMOChallengeState(
            account_id=account_id,
            phase_account_id=account_id,
            initial_capital=initial_capital,
            phase=phase,
        )

        self.db.add(state)
        await self.db.commit()
        await self.db.refresh(state)

        return state

    async def update(
        self,
        state: FTMOChallengeState,
        **data,
    ) -> FTMOChallengeState:
        """Update explicitly permitted challenge fields."""

        for field, value in data.items():
            if field not in self.ALLOWED_UPDATE_FIELDS:
                raise ValueError(
                    f"Unsupported FTMO challenge field: {field}"
                )

            setattr(state, field, value)

        await self.db.commit()
        await self.db.refresh(state)

        return state