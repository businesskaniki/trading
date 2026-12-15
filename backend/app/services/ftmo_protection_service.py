
"""Runtime services for FTMO challenge protection."""

from __future__ import annotations

import logging

from datetime import datetime, time, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping
from uuid import UUID
from zoneinfo import ZoneInfo

from app.repositories.ftmo_challenge_repository import (
    FTMOChallengeRepository,
)
from app.repositories.risk_profile_repository import (
    RiskProfileRepository,
)

from risk.ftmo_rules import (
    FTMOEvaluation,
    FTMOBreach,
    FTMOProtectionTrigger,
    FTMORulesEvaluator,
)
from risk.ftmo_accounting import reconstruct_daily_start_balance

logger = logging.getLogger(__name__)


class FTMOProtectionError(RuntimeError):
    """Raised when FTMO protection cannot be initialized safely."""


class FTMOProtectionService:
    """Manage persistent FTMO protection for one trading account."""

    TIMEZONE = ZoneInfo("Europe/Prague")

    TRADING_DAYS_SYNC_INTERVAL_SECONDS = 60.0

    def __init__(
        self,
        *,
        account_id: UUID,
        broker_manager: Any,
        session_factory,
    ) -> None:
        self.account_id = account_id
        self.broker_manager = broker_manager
        self.session_factory = session_factory

        # Trading-day reconstruction cache.
        # The phase start is included so a phase transition invalidates
        # the previous phase's cached trading-day history.
        self._last_trading_days_sync_at: datetime | None = None
        self._last_trading_days_phase_started_at: datetime | None = None

    # ==================================================================
    # BROKER ACCOUNT VALUES
    # ==================================================================

    @staticmethod
    def _account_balance(account: Any) -> Decimal:
        """Extract and validate the broker's authoritative balance."""

        if isinstance(account, Mapping):
            value = account.get("balance")
        else:
            value = getattr(account, "balance", None)

        if value is None:
            raise FTMOProtectionError(
                "Broker account response does not contain a balance."
            )

        try:
            balance = Decimal(str(value))
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise FTMOProtectionError(
                "Broker returned an invalid account balance."
            ) from exc

        if not balance.is_finite() or balance < Decimal("0"):
            raise FTMOProtectionError(
                "Broker account balance must be finite and non-negative."
            )

        return balance

    @staticmethod
    def _account_equity(account: Any) -> Decimal:
        """Extract and validate authoritative broker equity."""

        if isinstance(account, Mapping):
            value = account.get("equity")
        else:
            value = getattr(account, "equity", None)

        if value is None:
            raise FTMOProtectionError(
                "Broker account response does not contain equity."
            )

        try:
            equity = Decimal(str(value))
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise FTMOProtectionError(
                "Broker returned invalid account equity."
            ) from exc

        if not equity.is_finite():
            raise FTMOProtectionError("Broker account equity must be finite.")

        return equity

    @staticmethod
    def _normalize_timestamp(
        timestamp: datetime | None,
    ) -> datetime:
        """Normalize a timestamp to UTC."""

        if timestamp is None:
            return datetime.now(timezone.utc)

        if not isinstance(timestamp, datetime):
            raise ValueError("Timestamp must be a datetime.")

        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(
                tzinfo=timezone.utc,
            )

        return timestamp.astimezone(timezone.utc)

    # ==================================================================
    # TRADING-DAY RECONSTRUCTION
    # ==================================================================

    @staticmethod
    def _deal_field(deal: Any, field: str) -> Any:
        """Read a deal field from either a mapping or response model."""

        if isinstance(deal, Mapping):
            return deal.get(field)

        return getattr(deal, field, None)

    @classmethod
    def _deal_timestamp(cls, deal: Any) -> datetime:
        """Convert an MT5 deal timestamp to UTC."""

        raw_milliseconds = cls._deal_field(
            deal,
            "time_msc",
        )

        try:
            if raw_milliseconds is not None:
                milliseconds = Decimal(str(raw_milliseconds))

                if milliseconds.is_finite() and milliseconds > 0:
                    seconds = milliseconds / Decimal("1000")
                else:
                    raw_time = cls._deal_field(deal, "time")
                    seconds = Decimal(str(raw_time))
            else:
                raw_time = cls._deal_field(deal, "time")
                seconds = Decimal(str(raw_time))

            if not seconds.is_finite() or seconds <= 0:
                raise ValueError("Invalid MT5 deal timestamp.")

            return datetime.fromtimestamp(
                float(seconds),
                tz=timezone.utc,
            )

        except (
            InvalidOperation,
            ValueError,
            TypeError,
            OverflowError,
            OSError,
        ) as exc:
            raise FTMOProtectionError(
                "MT5 deal history contains an invalid timestamp."
            ) from exc

    async def _sync_trading_days(
        self,
        *,
        timestamp: datetime,
    ) -> None:
        """
        Reconstruct unique qualifying trading dates for the active phase.

        MT5 deal entry values:
            0 = DEAL_ENTRY_IN
            2 = DEAL_ENTRY_INOUT

        A qualifying date requires a positive-volume opening or reversal
        deal. Closing-only deals do not count.

        The reconstruction is scoped to phase_started_at and uses
        Europe/Prague trading dates.
        """

        current_time = self._normalize_timestamp(timestamp)

        # ----------------------------------------------------------
        # Read the active FTMO phase.
        # ----------------------------------------------------------

        async with self.session_factory() as session:
            repository = FTMOChallengeRepository(session)

            state = await repository.get_by_phase_account(
                self.account_id,
            )

            if state is None:
                raise FTMOProtectionError(
                    "FTMO challenge configuration was not found "
                    "for the active phase account."
                )

            if state.challenge_status != "ACTIVE":
                return

            phase_started_at = self._normalize_timestamp(
                state.phase_started_at,
            )

        # ----------------------------------------------------------
        # Avoid repeatedly downloading the entire phase history
        # during the five-second protection-monitor cycle.
        # ----------------------------------------------------------

        if (
            self._last_trading_days_sync_at is not None
            and self._last_trading_days_phase_started_at
            == phase_started_at
            and (
                current_time - self._last_trading_days_sync_at
            ).total_seconds()
            < self.TRADING_DAYS_SYNC_INTERVAL_SECONDS
        ):
            return

        # ----------------------------------------------------------
        # Retrieve complete deal history for this phase.
        # ----------------------------------------------------------

        deals = await self.broker_manager.get_deal_history(
            start=phase_started_at,
            end=current_time,
        )

        if deals is None or not isinstance(deals, (list, tuple)):
            raise FTMOProtectionError(
                "MT5 deal history is unavailable. "
                "FTMO trading days cannot be reconstructed safely."
            )

        # ----------------------------------------------------------
        # Count unique Prague trading dates with qualifying deals.
        # ----------------------------------------------------------

        qualifying_dates = set()

        for index, deal in enumerate(deals):
            entry = self._deal_field(
                deal,
                "entry",
            )

            if entry is None:
                continue

            if isinstance(entry, bool):
                raise FTMOProtectionError(
                    f"MT5 deal at index {index} has an invalid entry value."
                )

            try:
                entry_number = Decimal(str(entry))

                if (
                    not entry_number.is_finite()
                    or entry_number != entry_number.to_integral_value()
                ):
                    raise ValueError

                entry_value = int(entry_number)

            except (InvalidOperation, ValueError, TypeError) as exc:
                raise FTMOProtectionError(
                    f"MT5 deal at index {index} has an invalid entry value."
                ) from exc

            # DEAL_ENTRY_IN = 0
            # DEAL_ENTRY_INOUT = 2 (position reversal)
            if entry_value not in (0, 2):
                continue

            raw_volume = self._deal_field(
                deal,
                "volume",
            )

            try:
                volume = Decimal(str(raw_volume))
            except (InvalidOperation, ValueError, TypeError) as exc:
                raise FTMOProtectionError(
                    f"MT5 opening deal at index {index} "
                    "has an invalid volume."
                ) from exc

            if not volume.is_finite():
                raise FTMOProtectionError(
                    f"MT5 opening deal at index {index} "
                    "has a non-finite volume."
                )

            if volume <= Decimal("0"):
                continue

            deal_time = self._deal_timestamp(deal)

            if deal_time < phase_started_at or deal_time > current_time:
                continue

            qualifying_dates.add(
                FTMORulesEvaluator.trading_date(deal_time),
            )

        last_trading_date = (
            max(qualifying_dates)
            if qualifying_dates
            else None
        )

        # ----------------------------------------------------------
        # Persist the reconstructed count.
        #
        # Re-read the state because the phase assignment may have
        # changed while the broker history request was running.
        # ----------------------------------------------------------

        async with self.session_factory() as session:
            repository = FTMOChallengeRepository(session)

            state = await repository.get_by_phase_account(
                self.account_id,
            )

            if state is None:
                raise FTMOProtectionError(
                    "FTMO challenge assignment changed during "
                    "trading-day reconstruction."
                )

            latest_phase_start = self._normalize_timestamp(
                state.phase_started_at,
            )

            if (
                state.challenge_status != "ACTIVE"
                or latest_phase_start != phase_started_at
            ):
                return

            await repository.update(
                state,
                trading_days_count=len(qualifying_dates),
                last_trading_date=last_trading_date,
            )

        # Update cache only after successful persistence.
        self._last_trading_days_sync_at = current_time
        self._last_trading_days_phase_started_at = phase_started_at

    # ==================================================================
    # CONFIGURATION
    # ==================================================================

    async def is_enabled(self) -> bool:
        """Read the existing persisted FTMO protection switch."""

        async with self.session_factory() as session:
            repository = RiskProfileRepository(session)

            profile = await repository.get_by_account(
                self.account_id,
            )

            return bool(
                profile is not None
                and profile.ftmo_protection_enabled
            )

    # ==================================================================
    # DAILY REFERENCE
    # ==================================================================

    async def initialize_daily_reference(
        self,
        *,
        timestamp: datetime | None = None,
    ) -> bool:
        """
        Initialize or advance the persisted daily balance reference.

        An existing reference for the current Prague trading date is
        preserved during engine restarts.

        A daily early-protection lock is released at the next Prague
        trading-day boundary. Overall-loss locks and official breaches
        remain locked.
        """

        if not await self.is_enabled():
            return False

        current_time = self._normalize_timestamp(timestamp)

        trading_date = FTMORulesEvaluator.trading_date(
            current_time,
        )

        local_midnight = datetime.combine(
            trading_date,
            time.min,
            tzinfo=self.TIMEZONE,
        )

        day_start_utc = local_midnight.astimezone(
            timezone.utc,
        )

        # ----------------------------------------------------------
        # Read existing challenge state.
        # ----------------------------------------------------------

        async with self.session_factory() as session:
            repository = FTMOChallengeRepository(session)

            state = await repository.get_by_phase_account(
                self.account_id,
            )

            if state is None:
                raise FTMOProtectionError(
                    "FTMO protection is enabled, but no challenge "
                    "has been configured for this account."
                )

            if state.challenge_status != "ACTIVE":
                return False

            if (
                state.daily_reference_date == trading_date
                and state.daily_start_balance is not None
            ):
                return True

        # ----------------------------------------------------------
        # Obtain broker balance and deal-history snapshot.
        # ----------------------------------------------------------

        account_before = await self.broker_manager.get_account()

        balance_before = self._account_balance(
            account_before,
        )

        deals = await self.broker_manager.get_deal_history(
            start=day_start_utc,
            end=current_time,
        )

        if deals is None:
            raise FTMOProtectionError(
                "Broker deal history is unavailable. "
                "Daily balance cannot be reconstructed safely."
            )

        account_after = await self.broker_manager.get_account()

        balance_after = self._account_balance(
            account_after,
        )

        if balance_before != balance_after:
            raise FTMOProtectionError(
                "Broker balance changed during daily baseline "
                "reconstruction. Retry after the account stabilizes."
            )

        # ----------------------------------------------------------
        # Reconstruct midnight balance.
        # ----------------------------------------------------------

        try:
            daily_start_balance = reconstruct_daily_start_balance(
                current_balance=balance_after,
                deals=deals,
                day_start=day_start_utc,
                as_of=current_time,
            )
        except ValueError as exc:
            raise FTMOProtectionError(
                f"Unable to reconstruct FTMO daily starting balance: {exc}"
            ) from exc

        if daily_start_balance < Decimal("0"):
            raise FTMOProtectionError(
                "Reconstructed FTMO daily starting balance is negative."
            )

        # ----------------------------------------------------------
        # Persist the new reference.
        # ----------------------------------------------------------

        async with self.session_factory() as session:
            repository = FTMOChallengeRepository(session)

            state = await repository.get_by_phase_account(
                self.account_id,
            )

            if state is None:
                raise FTMOProtectionError(
                    "FTMO challenge configuration disappeared "
                    "during daily baseline initialization."
                )

            if state.challenge_status != "ACTIVE":
                return False

            if (
                state.daily_reference_date == trading_date
                and state.daily_start_balance is not None
            ):
                return True

            update_data = {
                "daily_reference_date": trading_date,
                "daily_start_balance": daily_start_balance,
            }

            # Release only an early daily-loss lock.
            # Never release an overall-loss lock or official breach.
            if (
                state.trading_locked
                and state.lock_reason == "FTMO_EARLY_DAILY_LOSS"
            ):
                update_data.update(
                    trading_locked=False,
                    lock_reason=None,
                    locked_at=None,
                )

            await repository.update(
                state,
                **update_data,
            )

        return True

    # ==================================================================
    # PRE-EXECUTION ENTRY GUARD
    # ==================================================================

    async def entry_block_reason(self) -> str | None:
        """
        Check FTMO protection and persistent challenge locks before
        allowing a new order.

        Returns a blocking reason when trading is not permitted.
        Returns None when FTMO protection is disabled or trading
        is permitted. Any failed protection check blocks the entry.
        """

        try:
            if not await self.is_enabled():
                return None

            # Refresh broker equity evaluation and apply any newly
            # triggered daily or overall protection lock.
            await self.evaluate_protection()

            # Read the persisted state after evaluation.
            async with self.session_factory() as session:
                repository = FTMOChallengeRepository(session)

                state = await repository.get_by_phase_account(
                    self.account_id,
                )

                if state is None:
                    return (
                        "FTMO protection is enabled, but no challenge "
                        "has been configured for this account."
                    )

                status = str(
                    getattr(
                        state.challenge_status,
                        "value",
                        state.challenge_status,
                    )
                ).upper()

                if status != "ACTIVE":
                    return (
                        "FTMO trading blocked: challenge status "
                        f"is {status}."
                    )

                if state.trading_locked:
                    reason = (
                        state.lock_reason
                        or "FTMO protection lock is active."
                    )

                    return f"FTMO trading blocked: {reason}"

            return None

        except Exception:
            # A broker, database, or evaluation failure must never allow
            # an order to pass an enabled FTMO protection check.
            logger.exception(
                "FTMO entry protection check failed: account_id=%s",
                self.account_id,
            )

            return (
                "FTMO protection check could not be completed; "
                "new orders are blocked."
            )

    # ==================================================================
    # PROTECTION ENFORCEMENT / POSITION LIQUIDATION
    # ==================================================================

    @staticmethod
    def _position_ticket(position: Any) -> int:
        """Extract a valid MT5 position ticket for close_position()."""

        if isinstance(position, Mapping):
            raw_ticket = position.get("ticket")
        else:
            raw_ticket = getattr(position, "ticket", None)

        if raw_ticket is None or isinstance(raw_ticket, bool):
            raise FTMOProtectionError(
                "Broker returned an open position without a valid ticket."
            )

        try:
            ticket_value = Decimal(str(raw_ticket))
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise FTMOProtectionError(
                "Broker returned an invalid position ticket."
            ) from exc

        if (
            not ticket_value.is_finite()
            or ticket_value <= Decimal("0")
            or ticket_value != ticket_value.to_integral_value()
        ):
            raise FTMOProtectionError(
                "Broker position ticket must be a positive integer."
            )

        return int(ticket_value)

    async def enforce_protection(self) -> dict[str, Any] | None:
        """
        Evaluate FTMO equity and liquidate open positions while a
        persistent FTMO lock or non-active challenge status is present.

        MT5 close requests use the position ticket, not the MT5 position
        identifier. After requesting closure, the broker position list is
        fetched again. Remaining positions raise FTMOProtectionError so
        the lifecycle monitor can retry on its next cycle.
        """

        if not await self.is_enabled():
            return None

        # Persist any newly triggered daily/overall lock before deciding
        # whether liquidation is required.
        await self.evaluate_protection()

        async with self.session_factory() as session:
            repository = FTMOChallengeRepository(session)

            state = await repository.get_by_phase_account(
                self.account_id,
            )

            if state is None:
                raise FTMOProtectionError(
                    "FTMO protection is enabled, but no challenge "
                    "has been configured for this account."
                )

            status = str(
                getattr(
                    state.challenge_status,
                    "value",
                    state.challenge_status,
                )
            ).upper()

            locked = bool(state.trading_locked) or status != "ACTIVE"
            lock_reason = state.lock_reason

        if not locked:
            return {
                "locked": False,
                "closed_tickets": [],
                "remaining_tickets": [],
            }

        positions = await self.broker_manager.get_positions()

        if positions is None or not isinstance(positions, (list, tuple)):
            raise FTMOProtectionError(
                "Broker returned an invalid open-position snapshot; "
                "FTMO liquidation cannot be verified."
            )

        close_attempts: list[int] = []
        close_errors: dict[int, str] = {}

        for position in positions:
            ticket = self._position_ticket(position)
            close_attempts.append(ticket)

            try:
                # Broker close is keyed by the MT5 position ticket.
                # The returned response is not treated as proof of closure.
                await self.broker_manager.close_position(ticket)

            except Exception as exc:
                close_errors[ticket] = str(exc)[:500]

                logger.exception(
                    "FTMO position close request failed: account_id=%s ticket=%s",
                    self.account_id,
                    ticket,
                )

        # Verify against a fresh authoritative broker snapshot. This also
        # handles positions closed by SL/TP or another actor during the pass.
        remaining_positions = await self.broker_manager.get_positions()

        if remaining_positions is None or not isinstance(
            remaining_positions,
            (list, tuple),
        ):
            raise FTMOProtectionError(
                "Unable to verify FTMO liquidation because the broker "
                "returned an invalid open-position snapshot."
            )

        remaining_tickets = [
            self._position_ticket(position)
            for position in remaining_positions
        ]

        if remaining_tickets:
            details = ", ".join(
                str(ticket) for ticket in remaining_tickets
            )

            error_details = "; ".join(
                f"{ticket}: {message}"
                for ticket, message in close_errors.items()
            )

            suffix = (
                f" Close errors: {error_details}."
                if error_details
                else ""
            )

            raise FTMOProtectionError(
                "FTMO protection is active, but broker positions remain open: "
                f"{details}.{suffix}"
            )

        logger.warning(
            "FTMO liquidation verified: account_id=%s reason=%s "
            "close_attempts=%s remaining=0",
            self.account_id,
            lock_reason,
            len(close_attempts),
        )

        return {
            "locked": True,
            "lock_reason": lock_reason,
            "closed_tickets": close_attempts,
            "remaining_tickets": [],
        }

    # ==================================================================
    # PROTECTION EVALUATION
    # ==================================================================

    async def evaluate_protection(
        self,
        *,
        timestamp: datetime | None = None,
    ) -> FTMOEvaluation | None:
        """
        Evaluate live broker equity against FTMO protection limits.

        Trading days are reconstructed from MT5 deal history for the
        active phase before the risk evaluation.

        Early daily or overall protection:
            Persist a trading lock.

        Official FTMO breach:
            Mark the challenge FAILED and persist a trading lock.

        Position closure and order blocking are separate runtime
        responsibilities and are not performed by this method.
        """

        current_time = self._normalize_timestamp(timestamp)

        initialized = await self.initialize_daily_reference(
            timestamp=current_time,
        )

        if not initialized:
            return None

        # ----------------------------------------------------------
        # Reconstruct and persist qualifying trading days.
        # ----------------------------------------------------------

        await self._sync_trading_days(
            timestamp=current_time,
        )

        # ----------------------------------------------------------
        # Obtain current broker equity.
        # ----------------------------------------------------------

        account = await self.broker_manager.get_account()

        equity = self._account_equity(account)
        balance = self._account_balance(account)

        trading_date = FTMORulesEvaluator.trading_date(
            current_time,
        )

        # ----------------------------------------------------------
        # Evaluate and persist the result.
        # ----------------------------------------------------------

        async with self.session_factory() as session:
            repository = FTMOChallengeRepository(session)

            state = await repository.get_by_phase_account(
                self.account_id,
            )

            if state is None:
                raise FTMOProtectionError(
                    "FTMO challenge configuration was not found."
                )

            if state.challenge_status != "ACTIVE":
                return None

            if (
                state.daily_reference_date != trading_date
                or state.daily_start_balance is None
            ):
                raise FTMOProtectionError(
                    "FTMO daily starting balance is unavailable "
                    "for the current trading date."
                )

            evaluation = FTMORulesEvaluator.evaluate(
                initial_capital=state.initial_capital,
                daily_start_balance=state.daily_start_balance,
                equity=equity,
                trading_days_count=state.trading_days_count,
            )

            # ------------------------------------------------------
            # Official FTMO breach.
            # ------------------------------------------------------

            if evaluation.breaches:
                if FTMOBreach.MAXIMUM_LOSS in evaluation.breaches:
                    reason = "FTMO_MAXIMUM_LOSS_BREACH"
                else:
                    reason = "FTMO_DAILY_LOSS_BREACH"

                await repository.update(
                    state,
                    challenge_status="FAILED",
                    trading_locked=True,
                    lock_reason=reason,
                    locked_at=state.locked_at or current_time,
                )

                return evaluation

            # ------------------------------------------------------
            # AQE early intervention.
            # ------------------------------------------------------
            # ------------------------------------------------------
            # AQE early intervention.
            # ------------------------------------------------------

            if evaluation.protection_required:
                if (
                    FTMOProtectionTrigger.EARLY_MAXIMUM_LOSS
                    in evaluation.protection_triggers
                ):
                    reason = "FTMO_EARLY_MAXIMUM_LOSS"
                else:
                    reason = "FTMO_EARLY_DAILY_LOSS"

                should_lock = not state.trading_locked

                should_upgrade_lock = (
                    state.trading_locked
                    and state.lock_reason == "FTMO_EARLY_DAILY_LOSS"
                    and reason == "FTMO_EARLY_MAXIMUM_LOSS"
                )

                if should_lock or should_upgrade_lock:
                    await repository.update(
                        state,
                        trading_locked=True,
                        lock_reason=reason,
                        locked_at=current_time,
                    )

            # ------------------------------------------------------
            # PHASE PROFIT TARGET.
            # ------------------------------------------------------

            # Do not pass a phase if an early-protection trigger
            # or existing persistent lock is active.
            if (
                not evaluation.protection_required
                and not state.trading_locked
                and evaluation.minimum_trading_days_met
            ):
                if state.phase == "CHALLENGE":
                    profit_target_percent = Decimal("0.10")
                    pass_reason = "FTMO_CHALLENGE_PASSED"

                elif state.phase == "VERIFICATION":
                    profit_target_percent = Decimal("0.05")
                    pass_reason = "FTMO_VERIFICATION_PASSED"

                else:
                    raise FTMOProtectionError(
                        f"Unsupported FTMO phase: {state.phase}"
                    )

                target_balance = (
                    state.initial_capital
                    * (Decimal("1") + profit_target_percent)
                )

                if balance >= target_balance:

                    # First authoritative position snapshot.
                    positions_before = (
                        await self.broker_manager.get_positions()
                    )

                    if (
                        positions_before is None
                        or not isinstance(positions_before, (list, tuple))
                    ):
                        raise FTMOProtectionError(
                            "Unable to verify open positions for "
                            "FTMO profit-target completion."
                        )

                    if not positions_before:

                        # Refresh the balance after confirming that
                        # the broker currently reports no open positions.
                        final_account = (
                            await self.broker_manager.get_account()
                        )

                        final_balance = self._account_balance(
                            final_account,
                        )

                        # Confirm that the account remains flat.
                        positions_after = (
                            await self.broker_manager.get_positions()
                        )

                        if (
                            positions_after is None
                            or not isinstance(
                                positions_after,
                                (list, tuple),
                            )
                        ):
                            raise FTMOProtectionError(
                                "Unable to verify final FTMO position "
                                "status."
                            )

                        if (
                            not positions_after
                            and final_balance >= target_balance
                        ):
                            await repository.update(
                                state,
                                challenge_status="PASSED",
                                trading_locked=True,
                                lock_reason=pass_reason,
                                locked_at=current_time,
                            )

                            logger.info(
                                "FTMO phase objectives completed: "
                                "account_id=%s phase=%s "
                                "balance=%s target=%s "
                                "trading_days=%s",
                                self.account_id,
                                state.phase,
                                final_balance,
                                target_balance,
                                state.trading_days_count,
                            )

            return evaluation