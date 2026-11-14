from pydantic import SecretStr

from ebinex_sdk.config import Credentials
from ebinex_sdk.exceptions import (
    AuthenticationError,
    FeatureNotImplementedError,
    OrderError,
    TransportError,
)
from ebinex_sdk.models import AccountEnvironment, Session
from ebinex_sdk.models.readiness import ConnectionState
from ebinex_sdk.services._accounts import invalidate_auth, parse_accounts
from ebinex_sdk.services._base import Service
from ebinex_sdk.storage import StorageBinding


class AuthService(Service):
    async def authenticate(self, credentials: Credentials | None = None) -> Session:
        """Restore first; explicit credentials allow exactly one login fallback."""
        try:
            session = await self.restore()
        except AuthenticationError:
            if credentials is None:
                raise
        else:
            if session is not None:
                return session
        if credentials is None:
            raise AuthenticationError("Provide explicit credentials or a restorable session.")
        return await self.login(credentials)

    async def restore(self) -> Session | None:
        """Validate encrypted identity and TEST binding against the native server."""
        context = self._context
        if self._config.environment != AccountEnvironment.TEST:
            raise AuthenticationError("Only TEST native authentication is enabled.")
        async with context.account_lock:
            if context.state == ConnectionState.CLOSED:
                raise AuthenticationError("This client is closed; construct a new client.")
            if context.active_attempts:
                raise OrderError("Authentication cannot change during an active attempt.")
            await context.prepare_stores()
            stored = await context.stored_session()
            session = stored.session if stored is not None else None
            binding = stored.binding if stored is not None else None
            if session is None and context.auth_store is not None:
                session = await context.auth_store.load()
            if session is None:
                return None
            invalidate_auth(context)
            generation = context.generation
            context.state = ConnectionState.CONNECTING
            try:
                if session.expires_at is not None and session.expires_at <= context.clock.utcnow():
                    raise AuthenticationError(
                        "Stored session expired; explicit authentication required."
                    )
                headers = {"Authorization": "Bearer " + session.access_token.get_secret_value()}
                if binding is None:
                    # Legacy injected stores have no persisted binding. Discover exactly one TEST.
                    listing = await context.http.request(
                        "GET", "/users/listAccounts", headers=headers
                    )
                    rows = parse_accounts(listing)
                    tests = [
                        row.account
                        for row in rows
                        if row.account.environment == AccountEnvironment.TEST
                    ]
                    if len(tests) != 1:
                        raise AuthenticationError("Session did not confirm one TEST account.")
                    selected = tests[0]
                else:
                    from ebinex_sdk.models import Account

                    selected = Account(id=binding.account_id, environment=AccountEnvironment.TEST)
                profile = await context.http.request(
                    "GET", "/users", headers={**headers, "accountId": selected.id}
                )
                if (
                    not isinstance(profile, dict)
                    or not isinstance(profile.get("id"), str)
                    or not profile["id"].strip()
                ):
                    raise AuthenticationError("Session did not confirm a native identity.")
                principal = profile["id"]
                if binding is not None and principal != binding.identity:
                    raise AuthenticationError("Stored session identity does not match the server.")
                listing = await context.http.request("GET", "/users/listAccounts", headers=headers)
                try:
                    rows = parse_accounts(listing)
                except TransportError:
                    raise AuthenticationError("Session did not confirm a TEST account.") from None
                confirmed = [
                    row.account
                    for row in rows
                    if row.account.id == selected.id
                    and row.account.environment == AccountEnvironment.TEST
                ]
                if len(confirmed) != 1:
                    raise AuthenticationError("Stored TEST account does not match the server.")
                confirmed_binding = StorageBinding(identity=principal, account_id=selected.id)
                await context.validate_journal(confirmed_binding)
                if (
                    context.generation != generation
                    or context.readiness.state == ConnectionState.CLOSED
                ):
                    raise AuthenticationError("Authentication context ended before validation.")
                context.session, context.principal_id, context.account = (
                    session,
                    principal,
                    confirmed[0],
                )
                context._auth_binding = confirmed_binding
                context.state = ConnectionState.SYNCING
                return session
            except AuthenticationError:
                if context.generation == generation:
                    invalidate_auth(context)
                    await context.clear_persisted_auth(binding)
                raise
            except BaseException:
                if context.generation == generation:
                    invalidate_auth(context)
                raise

    async def invalidate_local(self) -> None:
        """Remove local authentication only; unresolved journal entries survive."""
        context = self._context
        async with context.account_lock:
            if context.state == ConnectionState.CLOSED:
                raise AuthenticationError("This client is closed; construct a new client.")
            if context.active_attempts:
                raise OrderError("Authentication cannot change during an active attempt.")
            await context.prepare_stores()
            binding = context._auth_binding
            invalidate_auth(context)
            await context.clear_persisted_auth(binding)

    async def login(self, credentials: Credentials) -> Session:
        context = self._context
        if self._config.environment != AccountEnvironment.TEST:
            raise AuthenticationError("Only TEST native authentication is enabled.")
        async with context.account_lock:
            if context.state == ConnectionState.CLOSED:
                raise AuthenticationError("This client is closed; construct a new client.")
            if context.active_attempts:
                raise OrderError("Authentication cannot change during an active attempt.")
            await context.prepare_stores()
            invalidate_auth(context)
            generation = context.generation
            context.state = ConnectionState.CONNECTING
            payload: dict[str, object] = {
                "email": credentials.email,
                "password": credentials.password.get_secret_value(),
                "keepLoggedIn": False,
            }
            if credentials.code_2fa is not None:
                payload["code2fa"] = credentials.code_2fa.get_secret_value()
            if credentials.captcha_code is not None:
                payload["captchaCode"] = credentials.captcha_code.get_secret_value()
            try:
                response = await context.http.request("POST", "/auth/login", payload=payload)
                if not isinstance(response, dict):
                    raise AuthenticationError("Invalid authentication response.")
                token, user, accounts = (
                    response.get("token"),
                    response.get("user"),
                    response.get("accounts"),
                )
                if (
                    not isinstance(token, str)
                    or not token.strip()
                    or not isinstance(user, dict)
                    or not isinstance(user.get("id"), str)
                    or not user["id"].strip()
                    or not isinstance(accounts, list)
                ):
                    raise AuthenticationError("Authentication response lacks verified identity.")
                principal = user["id"]
                test_ids = {
                    row.get("id")
                    for row in accounts
                    if isinstance(row, dict)
                    and row.get("environment") == "TEST"
                    and row.get("userRole") == "REGULAR"
                    and row.get("userId") == principal
                    and isinstance(row.get("id"), str)
                }
                if not test_ids:
                    raise AuthenticationError("Login did not confirm a regular TEST identity.")
                session = Session(access_token=SecretStr(token))
                listing = await context.http.request(
                    "GET", "/users/listAccounts", headers={"Authorization": "Bearer " + token}
                )
                try:
                    rows = parse_accounts(listing)
                except TransportError:
                    rows = ()
                confirmed = [
                    row.account
                    for row in rows
                    if row.account.id in test_ids
                    and row.account.environment == AccountEnvironment.TEST
                ]
                if len(confirmed) != 1:
                    raise AuthenticationError("Server validation did not confirm one TEST account.")
                if context.generation != generation or context.state == ConnectionState.CLOSED:
                    raise AuthenticationError("Authentication context ended before validation.")
                binding = StorageBinding(identity=principal, account_id=confirmed[0].id)
                await context.validate_journal(binding)
                await context.save_auth(binding, session)
                if (
                    context.generation != generation
                    or context.readiness.state == ConnectionState.CLOSED
                ):
                    raise AuthenticationError("Authentication context ended before persistence.")
                context.session = session
                context.principal_id = principal
                context.account = confirmed[0]
                context.state = ConnectionState.SYNCING
                return session
            except BaseException:
                if context.generation == generation:
                    invalidate_auth(context)
                    if context.state != ConnectionState.CLOSED:
                        context.state = ConnectionState.AUTH_REQUIRED
                raise
            finally:
                payload.clear()

    async def logout(self) -> None:
        raise FeatureNotImplementedError("auth.logout")
