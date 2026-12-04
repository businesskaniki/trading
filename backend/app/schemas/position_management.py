from datetime import datetime
from uuid import UUID

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import model_validator


class PositionManagementUpdate(BaseModel):
    """Partial update schema for account-level DPM activation."""

    enabled: bool

    @model_validator(mode="after")
    def validate_update(self):
        if not self.model_fields_set:
            raise ValueError(
                "The enabled setting must be supplied."
            )

        return self


class PositionManagementResponse(BaseModel):
    """DPM configuration returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    account_id: UUID
    enabled: bool
    created_at: datetime
    updated_at: datetime
    