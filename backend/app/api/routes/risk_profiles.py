from uuid import UUID

from fastapi import APIRouter
from fastapi import Depends
from fastapi import HTTPException
from fastapi import status

from app.api.dependencies import (
    get_owned_account,
    get_risk_profile_service,
)
from app.schemas.risk_profile import (
    RiskProfileResponse,
    RiskProfileUpdate,
)


router = APIRouter(
    prefix="/risk/accounts",
    tags=["risk"],
)


@router.get(
    "/{account_id}",
    response_model=RiskProfileResponse,
)
async def get_risk_profile(
    account_id: UUID,
    _account=Depends(get_owned_account),
    service=Depends(get_risk_profile_service),
):
    """
    Return the account's risk profile.

    A default profile is provisioned if one does not yet exist.
    """

    return await service.get_or_create_profile(account_id)


@router.patch(
    "/{account_id}",
    response_model=RiskProfileResponse,
)
async def update_risk_profile(
    account_id: UUID,
    payload: RiskProfileUpdate,
    _account=Depends(get_owned_account),
    service=Depends(get_risk_profile_service),
):
    """Update the account's persisted risk settings."""

    try:
        return await service.update_profile(
            account_id=account_id,
            update_data=payload.model_dump(exclude_unset=True),
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc