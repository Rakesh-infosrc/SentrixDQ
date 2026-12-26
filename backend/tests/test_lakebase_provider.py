from __future__ import annotations

import os
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from app.providers.databricks import lakebase


class LakebaseProviderTests(unittest.TestCase):
    def setUp(self) -> None:
        lakebase._token_cache._tokens.clear()
        lakebase._token_cache._hosts.clear()
        lakebase._token_cache._default_user = None
        lakebase._WorkspaceClientHolder._client = None

    def test_parse_and_resolve_endpoint_name(self) -> None:
        ep = "projects/sentrixdq-control/branches/production/endpoints/primary"
        parts = lakebase.parse_endpoint_name(ep)
        self.assertIsNotNone(parts)
        assert parts is not None
        self.assertEqual(parts.project_id, "sentrixdq-control")
        self.assertEqual(parts.branch_id, "production")
        self.assertEqual(parts.endpoint_id, "primary")

        with patch.dict(os.environ, {"ENDPOINT_NAME": ep}, clear=False):
            self.assertEqual(lakebase.resolve_endpoint_name(), ep)
            self.assertEqual(
                lakebase.resolve_endpoint_name(branch="rule-tuning-q1"),
                "projects/sentrixdq-control/branches/rule-tuning-q1/endpoints/primary",
            )

    def test_branch_slug_validation(self) -> None:
        self.assertEqual(lakebase.validate_branch_slug("Dev-Test-01"), "dev-test-01")
        with self.assertRaises(ValueError):
            lakebase.validate_branch_slug("bad branch!")
        with self.assertRaises(ValueError):
            lakebase.validate_branch_slug("-leading-dash")

    def test_oauth_token_cache_and_ttl_refresh(self) -> None:
        mock_client = MagicMock()
        mock_client.postgres.generate_database_credential.side_effect = [
            SimpleNamespace(token="tok-1"),
            SimpleNamespace(token="tok-2"),
        ]
        lakebase._WorkspaceClientHolder._client = mock_client

        ep = "projects/sentrixdq-control/branches/production/endpoints/primary"
        with patch.dict(os.environ, {"PGPASSWORD": ""}, clear=False):
            with patch("app.providers.databricks.lakebase.time.monotonic", side_effect=[100.0, 100.0, 200.0, 3200.0, 3200.0]):
                t1 = lakebase._token_cache.get_token(ep)
                t1_cached = lakebase._token_cache.get_token(ep)
                t2 = lakebase._token_cache.get_token(ep)
        self.assertEqual(t1, "tok-1")
        self.assertEqual(t1_cached, "tok-1")
        self.assertEqual(t2, "tok-2")
        self.assertEqual(mock_client.postgres.generate_database_credential.call_count, 2)

    def test_protected_branch_delete_raises(self) -> None:
        with patch.dict(
            os.environ,
            {"ENDPOINT_NAME": "projects/sentrixdq-control/branches/production/endpoints/primary"},
            clear=False,
        ):
            for protected in ("production", "main", "master"):
                with self.assertRaises(ValueError):
                    lakebase.delete_branch(protected)

    def test_healthcheck_unconfigured(self) -> None:
        with patch.dict(
            os.environ,
            {"ENDPOINT_NAME": "", "LAKEBASE_PROJECT": "", "PGHOST": ""},
            clear=False,
        ):
            res = lakebase.healthcheck()
        self.assertEqual(res["status"], "unconfigured")


if __name__ == "__main__":
    unittest.main()
