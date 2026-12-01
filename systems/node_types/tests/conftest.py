"""Isolate process-local registry state for tests with different homes."""

import pytest

from systems.node_types.impl import resolver


class _RegistryIsolation:
    @pytest.fixture(autouse=True)
    def fresh_node_type_registry(self, monkeypatch, isolated_home):
        # Each test's temporary home represents a fresh application process.
        monkeypatch.setattr(resolver, "_registry", None)


def pytest_configure(config):
    # CLI integration tests also create types in their own temporary homes.
    config.pluginmanager.register(_RegistryIsolation(), "node-type-registry-isolation")
