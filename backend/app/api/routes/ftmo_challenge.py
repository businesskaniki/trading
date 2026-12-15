from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.dependencies import (
    get_current_user,
    get_ftmo_challenge_service,
    get_owned_account,
)
from app.database.models.trading_account import TradingAccount
from app.schemas.ftmo_challenge import (
    FTMOChallengeCreate,
    FTMOChallengeResponse,
    FTMOVerificationAccountAssign,
)
from app.services.ftmo_challenge_service import FTMOChallengeService

router = APIRouter(
    prefix="/ftmo/accounts",
    tags=["ftmo-protection"],
)


@router.get(
    "/{account_id}/challenge",
    response_model=FTMOChallengeResponse | None,
)
async def get_ftmo_challenge(
    account_id: UUID,
    _account: TradingAccount = Depends(get_owned_account),
    service: FTMOChallengeService = Depends(
        get_ftmo_challenge_service,
    ),
):
    """Return the account's FTMO challenge configuration, if configured."""

    return await service.get_state(account_id)


@router.post(
    "/{account_id}/challenge",
    response_model=FTMOChallengeResponse,
    status_code=status.HTTP_201_CREATED,
)
async def configure_ftmo_challenge(
    account_id: UUID,
    payload: FTMOChallengeCreate,
    _account: TradingAccount = Depends(get_owned_account),
    service: FTMOChallengeService = Depends(
        get_ftmo_challenge_service,
    ),
):
    """Configure the original capital and phase for an FTMO challenge."""

    try:
        return await service.configure_challenge(
            account_id,
            initial_capital=payload.initial_capital,
            phase=payload.phase,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.post(
    "/{account_id}/challenge/verification-account",
    response_model=FTMOChallengeResponse,
)
async def assign_ftmo_verification_account(
    account_id: UUID,
    payload: FTMOVerificationAccountAssign,
    _account: TradingAccount = Depends(get_owned_account),
    current_user=Depends(get_current_user),
    service: FTMOChallengeService = Depends(
        get_ftmo_challenge_service,
    ),
):
    """Assign the user's new MT5 account to the Verification phase."""

    try:
        return await service.assign_verification_account(
            original_account_id=account_id,
            verification_account_id=payload.verification_account_id,
            user_id=current_user.id,
        )

    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
