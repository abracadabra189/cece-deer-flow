"""External-user integration: config, migration compatibility and identity binding."""

import asyncio
from types import SimpleNamespace

import pytest
import pytest_asyncio
from alembic import command
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from deerflow.config.auth_config import AuthAppConfig, ExternalUserAuthConfig
from deerflow.persistence import bootstrap


def _external_config(**overrides) -> ExternalUserAuthConfig:
    values = {
        "enabled": True,
        "api_key": "provisioning-test-key-0123456789",
        "provider_id": "external-phone",
        "email_domain": "users.deerflow.internal",
        "default_role": "user",
    }
    values.update(overrides)
    return ExternalUserAuthConfig(**values)


@pytest_asyncio.fixture
async def gateway_auth(tmp_path):
    """A real SQLite users table behind the real provider and repository."""
    from app.gateway.auth.local_provider import LocalAuthProvider
    from app.gateway.auth.repositories.sqlite import SQLiteUserRepository
    from deerflow.persistence.engine import close_engine, get_session_factory, init_engine

    await init_engine("sqlite", url=f"sqlite+aiosqlite:///{tmp_path / 'provisioning.db'}", sqlite_dir=str(tmp_path))
    try:
        repository = SQLiteUserRepository(get_session_factory())
        yield SimpleNamespace(provider=LocalAuthProvider(repository), repository=repository)
    finally:
        await close_engine()


async def _provision(provider, account: str, config: ExternalUserAuthConfig | None = None) -> dict:
    """Call the production resolver with the request's parsed account fields."""
    from app.gateway.auth.external_provisioning import canonical_account, email_account_or_none, get_or_provision_external_user, normalize_account

    display = normalize_account(account)
    return await get_or_provision_external_user(
        identity=canonical_account(account),
        email_account=email_account_or_none(display),
        config=config or _external_config(),
        local_provider=provider,
    )


def test_external_user_config_is_preserved_and_validated() -> None:
    config = AuthAppConfig.model_validate(
        {
            "external_user": {
                "enabled": True,
                "api_key": "x" * 16,
            }
        }
    )

    assert config.external_user.enabled is True
    assert config.external_user.api_key == "x" * 16


def test_external_user_router_keeps_both_trusted_entrypoints() -> None:
    """Restoring config alone must not leave the integration unreachable."""
    from app.gateway.routers.external_users import router

    paths = {route.path for route in router.routes}
    assert "/api/v1/auth/external/provision" in paths
    assert "/api/v1/auth/external/login" in paths


def test_external_provisioning_uses_account_as_required_identity() -> None:
    """The external-system contract matches test224: account is the identity."""
    from app.gateway.routers.external_users import ExternalProvisionRequest

    request = ExternalProvisionRequest(account="张三", phone=None, username="张三")

    assert request.account == "张三"
    assert request.phone is None


@pytest.mark.asyncio
async def test_bootstrap_upgrades_legacy_external_login_ticket_revision(tmp_path) -> None:
    """A deployed external-user database must rejoin the current migration head."""
    assert len(bootstrap._get_head_revision()) <= 32

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'legacy.db'}")
    config = bootstrap._get_alembic_config(engine)
    try:
        await asyncio.to_thread(command.upgrade, config, "0052_batch_continuation")
        async with engine.begin() as connection:
            await connection.execute(text("CREATE TABLE external_login_tickets (jti VARCHAR(64) PRIMARY KEY, user_id VARCHAR(36) NOT NULL, consumed_at DATETIME NOT NULL, expires_at DATETIME NOT NULL)"))
            await connection.execute(text("CREATE INDEX ix_external_login_tickets_expires_at ON external_login_tickets (expires_at)"))
        await asyncio.to_thread(
            command.stamp,
            config,
            "0053_external_login_tickets",
            purge=True,
        )

        await bootstrap.bootstrap_schema(engine, backend="sqlite")

        async with engine.connect() as connection:
            revisions = (await connection.execute(text("SELECT version_num FROM alembic_version"))).scalars().all()
            assert revisions == [bootstrap._get_head_revision()]
            assert (await connection.execute(text("SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'external_login_tickets'"))).scalar_one() == "external_login_tickets"
            assert (await connection.execute(text("SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'tool_approvals'"))).scalar_one() == "tool_approvals"
    finally:
        await engine.dispose()


# ---------------------------------------------------------------------------
# Email-shaped accounts bind by users.email instead of being transformed
# ---------------------------------------------------------------------------


def test_email_account_detection_uses_the_users_email_contract() -> None:
    """Only a value ``users.email`` would accept counts as an address."""
    from app.gateway.auth.external_provisioning import email_account_or_none

    assert email_account_or_none("a.b+c@corp.example.com") == "a.b+c@corp.example.com"
    assert email_account_or_none("Alice@CORP.example.com") == "Alice@corp.example.com"
    # A login name, a CJK name and a malformed address keep the identity path.
    assert email_account_or_none("zhang.san") is None
    assert email_account_or_none("张三") is None
    assert email_account_or_none("not-an-email@") is None


@pytest.mark.asyncio
async def test_an_email_account_binds_the_existing_row(gateway_auth) -> None:
    """An address names an account that already exists; nothing is transformed."""
    existing = await gateway_auth.provider.create_user(email="alice@corp.example.com", password="correct-horse-battery")

    result = await _provision(gateway_auth.provider, "Alice@CORP.example.com")

    assert result["created"] is False
    assert result["user"].id == existing.id
    assert result["user"].system_role == existing.system_role
    assert await gateway_auth.provider.count_users() == 1
    # The stored address is untouched: no synthetic local part was derived.
    assert result["user"].email == "alice@corp.example.com"


@pytest.mark.asyncio
async def test_an_email_account_is_created_with_its_own_address_and_stays_stable(gateway_auth) -> None:
    first = await _provision(gateway_auth.provider, "new.person@corp.example.com")

    assert first["created"] is True
    assert first["user"].email == "new.person@corp.example.com"
    assert first["user"].oauth_id == "new.person@corp.example.com"
    assert first["user"].password_hash is None

    second = await _provision(gateway_auth.provider, "NEW.PERSON@corp.example.com")

    assert second["created"] is False
    assert second["user"].id == first["user"].id
    assert await gateway_auth.provider.count_users() == 1


@pytest.mark.asyncio
async def test_a_legacy_synthetic_row_still_matches_the_email(gateway_auth) -> None:
    """Rows provisioned before this rule keep their account and history.

    They stored the canonical address as ``oauth_id`` and a hashed address as
    ``users.email``; the email lookup misses, and the identity fallback must find
    them instead of creating a second account for the same person.
    """
    from app.gateway.auth.external_provisioning import canonical_account, derive_email

    config = _external_config()
    identity = canonical_account("legacy@corp.example.com")
    legacy = await gateway_auth.provider.create_oauth_user(
        email=derive_email(identity, config.email_domain),
        oauth_provider=config.provider_id,
        oauth_id=identity,
    )

    result = await _provision(gateway_auth.provider, "legacy@corp.example.com", config)

    assert result["created"] is False
    assert result["user"].id == legacy.id
    assert await gateway_auth.provider.count_users() == 1


@pytest.mark.asyncio
async def test_a_disabled_email_owner_is_refused(gateway_auth) -> None:
    from fastapi import HTTPException

    existing = await gateway_auth.provider.create_user(email="suspended@corp.example.com", password="correct-horse-battery")
    await gateway_auth.repository.set_disabled(str(existing.id), True)

    with pytest.raises(HTTPException) as raised:
        await _provision(gateway_auth.provider, "suspended@corp.example.com")

    assert raised.value.status_code == 403


@pytest.mark.asyncio
async def test_an_email_account_binds_an_admin_row_without_changing_its_role(gateway_auth) -> None:
    """Binding reuses the row as-is: role, credentials and history are untouched.

    This is the wider authority the email path buys the provisioning key — it can
    now resolve an account it did not create — so it is pinned explicitly.
    """
    admin = await gateway_auth.provider.create_first_admin(email="root@corp.example.com", password="correct-horse-battery")

    result = await _provision(gateway_auth.provider, "root@corp.example.com")

    assert result["created"] is False
    assert result["user"].id == admin.id
    assert result["user"].system_role == "admin"
    assert result["user"].password_hash is not None  # still a password account
    assert await gateway_auth.provider.count_users() == 1


@pytest.mark.asyncio
async def test_a_non_email_account_keeps_the_synthetic_address(gateway_auth) -> None:
    result = await _provision(gateway_auth.provider, "张三")

    assert result["created"] is True
    assert result["user"].email.endswith("@users.deerflow.internal")
    assert result["user"].email.startswith("u")  # hashed, not the CJK name
    assert result["user"].oauth_id == "张三"
