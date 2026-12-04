
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models.position_management_config import (
    PositionManagementConfig,
)


class PositionManagementRepository:
    """Database access for account-level position management."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_by_account(
        self,
        account_id: UUID,
    ) -> PositionManagementConfig | None:
        result = await self.db.execute(
            select(PositionManagementConfig).where(
                PositionManagementConfig.account_id == account_id
            )
        )

        return result.scalar_one_or_none()

    async def update(
        self,
        config: PositionManagementConfig,
        **data,
    ) -> PositionManagementConfig:
        for field, value in data.items():
            if field != "enabled":
                raise ValueError(
                    f"Unsupported position management field: {field}"
                )

            setattr(config, field, value)

        await self.db.commit()
        await self.db.refresh(config)

        return config
