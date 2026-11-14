from ebinex_sdk.exceptions import (
    AuthenticationError,
    FeatureNotImplementedError,
    OrderError,
    TransportError,
)
from ebinex_sdk.models import Account, AccountEnvironment, Balance, Profile
from ebinex_sdk.services._accounts import (
    AccountRow,
    authentication_headers,
    invalidate_auth,
    parse_accounts,
)
from ebinex_sdk.services._base import Service


class AccountService(Service):
    async def _fetch_rows(self) -> tuple[AccountRow, ...]:
        context = self._context
        headers = authentication_headers(context)
        generation, session = context.generation, context.session
        try:
            response = await context.http.request("GET", "/users/listAccounts", headers=headers)
        except AuthenticationError:
            if context.generation == generation and context.session is session:
                invalidate_auth(context)
                await context.clear_persisted_auth()
            raise
        if context.generation != generation or context.session is not session:
            raise TransportError("Account response belongs to an obsolete context.")
        return parse_accounts(response)

    async def list(self) -> tuple[Account, ...]:
        return tuple(row.account for row in await self._fetch_rows())

    async def select(self, account_id: str) -> Account:
        context = self._context
        async with context.account_lock:
            if context.active_attempts:
                raise OrderError("Account switching is blocked during an active attempt.")
            rows = await self._fetch_rows()
            selected = next((row.account for row in rows if row.account.id == account_id), None)
            if selected is None or selected.environment != AccountEnvironment.TEST:
                raise AuthenticationError("A confirmed TEST account is required.")
            if context.account != selected:
                context.handshake_ready = False
                context.subscriptions_ready = False
                context.reconciliation_ready = False
                context.proof_available = False
                context.generation += 1
                context.account = selected
                if context.principal_id is not None and context.session is not None:
                    from ebinex_sdk.storage import StorageBinding

                    binding = StorageBinding(identity=context.principal_id, account_id=selected.id)
                    await context.validate_journal(binding)
                    await context.save_auth(binding, context.session)
            return selected

    async def balance(self) -> Balance:
        context = self._context
        selected = context.account
        if selected is None or selected.environment != AccountEnvironment.TEST:
            raise AuthenticationError("Select a confirmed TEST account first.")
        rows = await self._fetch_rows()
        row = next((row for row in rows if row.account.id == selected.id), None)
        if row is None or row.account.environment != AccountEnvironment.TEST:
            invalidate_auth(context)
            await context.clear_persisted_auth()
            raise AuthenticationError("Selected TEST account is absent from the server response.")
        if row.balance is None:
            raise TransportError("Server response has no account balance.")
        # The active public client maps trading accounts to USD; no auxiliary bank route needed.
        return Balance(account_id=selected.id, amount=row.balance, currency="USD")

    async def profile(self) -> Profile:
        raise FeatureNotImplementedError("accounts.profile")
