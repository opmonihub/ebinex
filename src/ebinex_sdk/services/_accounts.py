"""Allowlisted account projection shared by authentication and account queries."""

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from ebinex_sdk._context import ClientContext
from ebinex_sdk.exceptions import AuthenticationError, TransportError
from ebinex_sdk.models import Account, AccountEnvironment
from ebinex_sdk.models.readiness import ConnectionState


@dataclass(frozen=True)
class AccountRow:
    account: Account = field(repr=False)
    balance: Decimal | None = field(default=None, repr=False)


def parse_accounts(data: object) -> tuple[AccountRow, ...]:
    if not isinstance(data, list) or not data:
        raise TransportError("Invalid account listing.")
    rows: list[AccountRow] = []
    seen: set[str] = set()
    for item in data:
        if not isinstance(item, dict):
            raise TransportError("Invalid account record.")
        environment = item.get("environment")
        if environment == "SPOT":
            continue  # Observed auxiliary account; not a trading environment in this SDK.
        if not isinstance(environment, str) or environment not in {"TEST", "REAL"}:
            raise TransportError("Unknown account environment.")
        account_id = item.get("id")
        if not isinstance(account_id, str) or not account_id.strip() or account_id in seen:
            raise TransportError("Invalid or duplicate account identity.")
        if item.get("userRole") != "REGULAR":
            continue
        seen.add(account_id)
        amount: Decimal | None = None
        value = item.get("defaultCoinBalance")
        if value is not None:
            if isinstance(value, bool) or not isinstance(value, str | int | float | Decimal):
                raise TransportError("Invalid account balance.")
            try:
                amount = Decimal(str(value))
            except InvalidOperation:
                pass
            if amount is None or not amount.is_finite():
                raise TransportError("Invalid account balance.")
        rows.append(
            AccountRow(Account(id=account_id, environment=AccountEnvironment(environment)), amount)
        )
    return tuple(rows)


def invalidate_auth(context: ClientContext) -> None:
    context.generation += 1
    if context.state != ConnectionState.CLOSED:
        context.state = ConnectionState.AUTH_REQUIRED
    context.session = None
    context.principal_id = None
    context.account = None
    context.stomp_connected = False
    context.heartbeat_ready = False
    context.clock_ready = False
    context.subscriptions_ready = False
    context.handshake_ready = False
    context.reconciliation_ready = False
    context.proof_available = False


def authentication_headers(context: ClientContext) -> dict[str, str]:
    if context.state == ConnectionState.CLOSED:
        raise AuthenticationError("This client is closed; construct a new client.")
    session = context.session
    if session is None:
        raise AuthenticationError("A validated session is required.")
    if session.expires_at is not None and session.expires_at <= context.clock.utcnow():
        invalidate_auth(context)
        raise AuthenticationError("Session expired; explicit authentication is required.")
    if context.config.environment != AccountEnvironment.TEST:
        raise AuthenticationError("Only TEST queries are enabled in this implementation.")
    return {"Authorization": "Bearer " + session.access_token.get_secret_value()}
