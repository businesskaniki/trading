
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.dependencies import (
    get_owned_account,
    get_position_management_service,
)
from app.database.models.trading_account import TradingAccount
from app.schemas.position_management import (
    PositionManagementResponse,
    PositionManagementUpdate,
)
from app.services.position_management_service import (
    PositionManagementService,
)


router = APIRouter(
    prefix="/position-management/accounts",
    tags=["position-management"],
)


@router.get(
    "/{account_id}",
    response_model=PositionManagementResponse,
)
async def get_position_management_config(
    account_id: UUID,
    _account: TradingAccount = Depends(get_owned_account),
    service: PositionManagementService = Depends(
        get_position_management_service,
    ),
):
    try:
        return await service.get_config(account_id)

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.patch(
    "/{account_id}",
    response_model=PositionManagementResponse,
)
async def update_position_management_config(
    account_id: UUID,
    payload: PositionManagementUpdate,
    _account: TradingAccount = Depends(get_owned_account),
    service: PositionManagementService = Depends(
        get_position_management_service,
    ),
):
    try:
        return await service.update_config(
            account_id,
            enabled=payload.enabled,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
