"""How a person signs in on the platform's graph, in the unit suites: the
base's `managers_signing_in`, over every manager of the engine and the
platform. The graph is handed twins of its own, one per project, and
`provider_login` signs a person in through the customers'."""

from typing import Any

from acme.infra.root import InfraInterface
from acme.integrations.identity.twin import IdentityProviderTwinImpl
from acme.integrations.impl.configured import IntegrationsOverImpl
from acme.integrations.model_providers.registry import absent_model_providers
from acme.om.platform_root import PlatformManagers, build_platform_managers
from acme.om.storage.root import StorageInterface
from acme.om.tenancy.impl.manager import TenancyOptions

from contracts.signing_in import operators_twin, signing_in


def platform_managers_signing_in(
    storage: StorageInterface,
    infra: InfraInterface,
    tenancy_options: TenancyOptions | None = None,
    **options: Any,
) -> PlatformManagers:
    """`build_platform_managers` over twins of its own."""
    twin, operators = IdentityProviderTwinImpl(), operators_twin()
    managers = build_platform_managers(
        storage,
        infra,
        tenancy_options,
        None,
        IntegrationsOverImpl(twin, operators, absent_model_providers()),
        **options,
    )
    signing_in(managers.tenancy, twin, operators)
    return managers
