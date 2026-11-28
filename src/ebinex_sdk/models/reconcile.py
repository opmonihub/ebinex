"""Safe history projection and explicit reconciliation outcomes."""

from enum import StrEnum
from typing import Literal

from pydantic import AwareDatetime, Field

from ebinex_sdk.exceptions import OrderUnknownError
from ebinex_sdk.models.base import SDKModel
from ebinex_sdk.models.order import Order


class HistoryOrder(Order):
    broker_created_at: AwareDatetime | None = None
    accepted_end_at: AwareDatetime | None = None


class ReconcileStatus(StrEnum):
    CONFIRMED = "CONFIRMED"
    REJECTED = "REJECTED"
    INCONCLUSIVE = "INCONCLUSIVE"


class ReconcileResult(SDKModel):
    status: ReconcileStatus
    reason: Literal[
        "authoritative_match",
        "no_authoritative_match",
        "conflicting_identity",
        "authoritative_rejection",
        "terminal_not_observed",
    ]
    order: Order | None = Field(default=None, repr=False)
    complete: bool = False
    pages_examined: int = Field(default=0, ge=0)


class InconclusiveError(OrderUnknownError):
    """A bounded search cannot prove whether an order exists or settled."""

    def __init__(self, result: ReconcileResult) -> None:
        self.result = result
        super().__init__(
            "Order reconciliation is inconclusive; automatic resubmission is forbidden."
        )
