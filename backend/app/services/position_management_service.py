
from uuid import UUID

from app.database.models.position_management_config import (
    PositionManagementConfig,
)
from app.repositories.position_management_repository import (
    PositionManagementRepository,
)


class PositionManagementService:
    """Application service for account-level position management."""

    def __init__(
        self,
        repository: PositionManagementRepository,
    ) -> None:
        self.repository = repository

    async def get_config(
        self,
        account_id: UUID,
    ) -> PositionManagementConfig:
        config = await self.repository.get_by_account(account_id)

        if config is None:
            raise ValueError(
                "Position management configuration was not found "
                "for this trading account."
            )

        return config

    async def update_config(
        self,
        account_id: UUID,
        *,
        enabled: bool,
    ) -> PositionManagementConfig:
        config = await self.get_config(account_id)

        return await self.repository.update(
            config,
            enabled=enabled,
        )

