from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models.risk_profile import RiskProfile


class RiskProfileRepository:
    """Persistence operations for account risk profiles."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_account(
        self,
        account_id: UUID,
    ) -> RiskProfile | None:
        result = await self.db.execute(
            select(RiskProfile).where(
                RiskProfile.account_id == account_id,
            )
        )

        return result.scalar_one_or_none()

    async def create_default(
        self,
        account_id: UUID,
    ) -> RiskProfile:
        profile = RiskProfile(account_id=account_id)

        self.db.add(profile)

        try:
            await self.db.commit()
        except IntegrityError:
            # Another request may have created the profile
            # concurrently. Roll back and retrieve that row.
            await self.db.rollback()

            existing = await self.get_by_account(account_id)

            if existing is not None:
                return existing

            raise

        await self.db.refresh(profile)

        return profile

    async def update(
        self,
        profile: RiskProfile,
        **data,
    ) -> RiskProfile:
        for field, value in data.items():
            setattr(profile, field, value)

        self.db.add(profile)

        await self.db.commit()
        await self.db.refresh(profile)

        return profile
