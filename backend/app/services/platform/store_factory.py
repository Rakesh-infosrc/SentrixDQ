from __future__ import annotations

"""
Persistence store factory — backward-compatible facade over platform container.

New code should prefer:
  from app.core.container import get_platform_container
  container.secrets / container.repositories.users / ...

Legacy callers continue to use get_secret_store(), get_config_store(), etc.
"""

import logging

from app.core.container import get_platform_container

logger = logging.getLogger(__name__)


def get_secret_store():
    """Secrets provider (GCP Secret Manager or local JSON when USE_LOCAL_SECRETS=true)."""
    return get_platform_container().secrets


def get_config_store():
    return get_platform_container().legacy_config_store


def get_summary_store():
    return get_platform_container().legacy_summary_store


def get_results_store():
    return get_platform_container().legacy_results_store


def get_anomaly_rules_store():
    return get_platform_container().legacy_anomaly_rules_store


def get_anomaly_observations_store():
    return get_platform_container().legacy_anomaly_observations_store


def get_schedule_store():
    return get_platform_container().legacy_schedule_store


def get_anomaly_store():
    return get_platform_container().legacy_anomaly_store


def get_rule_results_store():
    return get_platform_container().legacy_rule_results_store


def get_connections_store():
    return get_platform_container().legacy_connections_store


def get_dashboard_lineage_store():
    """Firestore dashboard lineage persistence (GCP today)."""
    return get_platform_container().legacy_dashboard_lineage_store
