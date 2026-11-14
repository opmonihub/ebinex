import asyncio

from ebinex_sdk.exceptions import (
    AuthenticationError,
    FeatureNotImplementedError,
    OrderError,
    StorageError,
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


async def _settle(task: asyncio.Task[None]) -> bool:
    """Finish a durable transition before delivering cancellation to its caller."""
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
    task.result()
    return cancelled


class AccountService(Service):
    async def _discard_selection_auth(self) -> None:
        context = self._context
        invalidate_auth(context)
        try:
            if context.auth_storage is not None:
                stored = await context.auth_storage.read_stored_session(allow_expired=True)
                if stored is not None:
                    await context.clear_persisted_auth(stored.binding)
            elif context.auth_store is not None:
                await context.auth_store.invalidate()
        finally:
            context._auth_binding = None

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
                generation, session, previous = context.generation, context.session, context.account
                principal = context.principal_id
                previous_binding = context._auth_binding

                def check_scope() -> None:
                    if (
                        context.generation != generation
                        or context.session is not session
                        or context.account != previous
                        or context.principal_id != principal
                    ):
                        raise TransportError("Account context changed during selection.")

                if context.journal_storage is not None:
                    if previous_binding is None or previous is None:
                        raise StorageError("Account switching requires a verified journal binding.")
                    if (
                        previous_binding.account_id != previous.id
                        or previous_binding.identity != principal
                    ):
                        raise StorageError("Current account and journal binding disagree.")
                    entries = await context.journal_storage.list_journal(previous_binding)
                    if any(
                        entry.state in {"INTENDED", "DISPATCHING", "UNKNOWN", "ACCEPTED"}
                        for entry in entries
                    ):
                        raise OrderError("Reconcile unresolved attempts before switching accounts.")
                check_scope()
                cancelled = False
                if principal is not None and session is not None:
                    from ebinex_sdk.storage import StorageBinding

                    binding = StorageBinding(identity=principal, account_id=selected.id)
                    # Validate the destination before changing the current account or generation.
                    await context.validate_journal(binding)
                    check_scope()
                    try:
                        cancelled = await _settle(
                            asyncio.create_task(context.save_auth(binding, session))
                        )
                        check_scope()
                    except BaseException:
                        # A failed/cancelled native write may already have committed.
                        # Remove authentication by its actual durable binding, never
                        # restore an obsolete session or erase any journal.
                        await _settle(asyncio.create_task(self._discard_selection_auth()))
                        raise
                context.handshake_ready = False
                context.subscriptions_ready = False
                context.reconciliation_ready = False
                context.proof_available = False
                context.generation += 1
                context.account = selected
                if cancelled:
                    raise asyncio.CancelledError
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
