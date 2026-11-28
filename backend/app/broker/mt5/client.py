from __future__ import annotations

from typing import Any

import httpx

from app.broker.exceptions import MT5BridgeUnavailableError


class MT5Client:
    """
    HTTP client for the AQE MT5 Bridge.

    Responsibilities:
        - communicate with the MT5 Bridge;
        - attach bridge authentication;
        - serialize request payloads;
        - deserialize JSON responses;
        - classify temporary connectivity failures.

    This client does not:
        - execute trading logic;
        - retry order submissions;
        - manage reconciliation;
        - implement risk management;
        - access the database.

    Important:
        Requests are never automatically retried here.
        A timed-out order submission may already have reached MT5.
    """

    def __init__(
        self,
        bridge_url: str,
        bridge_token: str,
        timeout: float = 10.0,
    ) -> None:
        bridge_url = bridge_url.strip().rstrip("/")

        if not bridge_url:
            raise ValueError("MT5 bridge URL cannot be empty.")

        if timeout <= 0:
            raise ValueError("MT5 bridge timeout must be greater than zero.")

        self.bridge_url = bridge_url

        self.headers = {
            "X-Bridge-Token": bridge_token,
        }

        self.timeout = timeout

    # ==============================================================
    # INTERNAL REQUEST
    # ==============================================================

    async def _request(
        self,
        method: str,
        endpoint: str,
        *,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
    ) -> Any:

        endpoint = str(endpoint).strip()

        if not endpoint:
            raise ValueError("MT5 Bridge endpoint cannot be empty.")

        if not endpoint.startswith("/"):
            endpoint = f"/{endpoint}"

        url = f"{self.bridge_url}{endpoint}"

        try:
            async with httpx.AsyncClient(
                timeout=self.timeout,
            ) as client:

                response = await client.request(
                    method=method,
                    url=url,
                    params=params,
                    json=json,
                    headers=self.headers,
                )

                response.raise_for_status()

        # ----------------------------------------------------------
        # TIMEOUT
        # ----------------------------------------------------------

        except httpx.TimeoutException:
            raise MT5BridgeUnavailableError("MT5 Bridge request timed out.") from None

        # ----------------------------------------------------------
        # CONNECTION / TRANSPORT FAILURE
        # ----------------------------------------------------------

        except httpx.TransportError:
            raise MT5BridgeUnavailableError(
                "MT5 Bridge is temporarily unreachable."
            ) from None

        # ----------------------------------------------------------
        # HTTP ERRORS
        # ----------------------------------------------------------

        except httpx.HTTPStatusError as exc:

            response = exc.response
            status_code = response.status_code

            # These responses normally indicate that the bridge
            # or its upstream connection is temporarily unavailable.

            if status_code in (502,408, 503, 504):
                raise MT5BridgeUnavailableError(
                    f"MT5 Bridge temporarily unavailable " f"(HTTP {status_code})."
                ) from None

            detail = None

            try:
                payload = response.json()

                if isinstance(payload, dict):
                    raw_detail = payload.get("detail")

                    if raw_detail is not None:
                        detail = str(raw_detail)

            except ValueError:
                pass

            message = (
                f"MT5 Bridge returned HTTP {status_code} " f"for {method} {endpoint}."
            )

            if detail:
                message = f"{message} {detail}"

            raise RuntimeError(message) from None

        # ----------------------------------------------------------
        # OTHER REQUEST ERRORS
        # ----------------------------------------------------------

        except httpx.RequestError:
            raise RuntimeError(
                f"MT5 Bridge request configuration failed: " f"{method} {endpoint}."
            ) from None

        # ----------------------------------------------------------
        # RESPONSE DESERIALIZATION
        # ----------------------------------------------------------

        try:
            return response.json()

        except ValueError:
            raise RuntimeError(
                f"MT5 Bridge returned invalid JSON " f"for {method} {endpoint}."
            ) from None

    # ==============================================================
    # GET
    # ==============================================================

    async def get(
        self,
        endpoint: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> Any:

        return await self._request(
            "GET",
            endpoint,
            params=params,
        )

    # ==============================================================
    # POST
    # ==============================================================

    async def post(
        self,
        endpoint: str,
        data: dict[str, Any] | None = None,
        *,
        params: dict[str, Any] | None = None,
    ) -> Any:

        return await self._request(
            "POST",
            endpoint,
            params=params,
            json=data,
        )

    # ==============================================================
    # PATCH
    # ==============================================================

    async def patch(
        self,
        endpoint: str,
        data: dict[str, Any] | None = None,
        *,
        params: dict[str, Any] | None = None,
    ) -> Any:

        return await self._request(
            "PATCH",
            endpoint,
            params=params,
            json=data,
        )
