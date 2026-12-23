from __future__ import annotations

import base64
import importlib.util
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
if str(ROOT / "app") not in sys.path:
    sys.path.insert(0, str(ROOT / "app"))

from phone_api import create_app  # noqa: E402
from services.auth import (  # noqa: E402
    AuthActor,
    ClerkRequestAuthenticator,
    build_clerk_authenticator,
    resolve_clerk_authorized_parties,
)


class AuthActorTests(unittest.TestCase):
    def test_role_permission_hierarchy(self) -> None:
        reader = AuthActor("user_reader", "Reader", "reader")
        operator = AuthActor("user_operator", "Operator", "operator")
        admin = AuthActor("user_admin", "Admin", "admin")

        self.assertTrue(reader.can("read"))
        self.assertFalse(reader.can("write"))
        self.assertFalse(reader.can("admin"))

        self.assertTrue(operator.can("read"))
        self.assertTrue(operator.can("write"))
        self.assertFalse(operator.can("admin"))

        self.assertTrue(admin.can("read"))
        self.assertTrue(admin.can("write"))
        self.assertTrue(admin.can("admin"))

    def test_clerk_authenticator_requires_authorized_parties(self) -> None:
        class StubRoleStore:
            def resolve_actor(self, subject: str):
                return None

        with self.assertRaisesRegex(ValueError, "authorized party"):
            ClerkRequestAuthenticator("sk_test_example", [], StubRoleStore())


class ResolveClerkAuthorizedPartiesTests(unittest.TestCase):
    def test_preview_appends_normalized_deduplicated_vercel_origins(self) -> None:
        parties = resolve_clerk_authorized_parties(
            "https://custom.example.com/ , https://branch-alias.vercel.app/",
            vercel_env="preview",
            vercel_url="  deploy-123.vercel.app/  ",
            vercel_branch_url="https://branch-alias.vercel.app/",
        )

        self.assertEqual(
            parties,
            [
                "https://custom.example.com",
                "https://branch-alias.vercel.app",
                "https://deploy-123.vercel.app",
            ],
        )

    def test_preview_allows_empty_authorized_parties_when_vercel_origin_present(self) -> None:
        self.assertEqual(
            resolve_clerk_authorized_parties(
                None,
                vercel_env="preview",
                vercel_url="pr-46.vercel.app",
                vercel_branch_url="fusball-git-pr-46.vercel.app",
            ),
            [
                "https://pr-46.vercel.app",
                "https://fusball-git-pr-46.vercel.app",
            ],
        )

        with self.assertRaisesRegex(ValueError, "authorized party"):
            resolve_clerk_authorized_parties(
                "   ",
                vercel_env="preview",
                vercel_url="",
                vercel_branch_url=None,
            )

    def test_non_preview_ignores_vercel_urls_and_fails_closed(self) -> None:
        for env in ("production", "development", None, "", "Preview", "staging"):
            with self.subTest(vercel_env=env):
                self.assertEqual(
                    resolve_clerk_authorized_parties(
                        "https://fusball.example.com",
                        vercel_env=env,
                        vercel_url="deploy-123.vercel.app",
                        vercel_branch_url="branch-123.vercel.app",
                    ),
                    ["https://fusball.example.com"],
                )
                with self.assertRaisesRegex(ValueError, "authorized party"):
                    resolve_clerk_authorized_parties(
                        "",
                        vercel_env=env,
                        vercel_url="deploy-123.vercel.app",
                        vercel_branch_url="branch-123.vercel.app",
                    )

    def test_preview_rejects_malformed_vercel_origins(self) -> None:
        malformed_values = [
            "http://deploy-123.vercel.app",
            "javascript:alert(1)",
            "ftp://deploy-123.vercel.app",
            "deploy-123.vercel.app/phone",
            "https://deploy-123.vercel.app/api/auth",
            "deploy-123.vercel.app?next=/phone",
            "deploy-123.vercel.app#frag",
            "user@deploy-123.vercel.app",
            "https://user:pass@deploy-123.vercel.app",
            "deploy 123.vercel.app",
            "deploy\t123.vercel.app",
            "//evil.example.com",
            "https:///evil.example.com",
            "deploy-123.vercel.app\\evil",
            "notahostname",
            "deploy-123.vercel.app:notaport",
            "deploy-123.vercel.app:",
            "https://deploy-123.vercel.app:",
        ]
        for bad in malformed_values:
            with self.subTest(bad_origin=bad):
                with self.assertRaises(ValueError):
                    resolve_clerk_authorized_parties(
                        "https://custom.example.com",
                        vercel_env="preview",
                        vercel_url=bad,
                    )

    def test_build_clerk_authenticator_passes_preview_origins(self) -> None:
        with patch("services.auth.ClerkRequestAuthenticator") as mock_auth:
            build_clerk_authenticator(
                secret_key="sk_test_example",
                authorized_parties=None,
                database_url="postgresql://example/db",
                vercel_env="preview",
                vercel_url="deploy-123.vercel.app",
                vercel_branch_url="https://branch-alias.vercel.app/",
            )

        mock_auth.assert_called_once()
        kwargs = mock_auth.call_args.kwargs
        self.assertEqual(
            kwargs["authorized_parties"],
            [
                "https://deploy-123.vercel.app",
                "https://branch-alias.vercel.app",
            ],
        )

    def test_create_app_forwards_vercel_preview_metadata_to_clerk_authenticator(self) -> None:
        encoded = (
            base64.urlsafe_b64encode(b"example.clerk.accounts.dev$").decode("ascii").rstrip("=")
        )
        publishable_key = f"pk_test_{encoded}"

        class StubStore:
            def readiness(self):
                return {"ok": True}

        with patch("services.auth.ClerkRequestAuthenticator") as mock_auth:
            create_app(
                auth_mode="clerk",
                database_url="postgresql://example/db",
                write_store=StubStore(),
                clerk_secret_key="sk_test_example",
                clerk_publishable_key=publishable_key,
                clerk_authorized_parties=None,
                vercel_env="preview",
                vercel_url="deploy-46.vercel.app",
                vercel_branch_url="fusball-git-pr-46.vercel.app",
            )

        mock_auth.assert_called_once()
        self.assertEqual(
            mock_auth.call_args.kwargs["authorized_parties"],
            [
                "https://deploy-46.vercel.app",
                "https://fusball-git-pr-46.vercel.app",
            ],
        )

        with self.assertRaisesRegex(ValueError, "authorized party"):
            create_app(
                auth_mode="clerk",
                database_url="postgresql://example/db",
                write_store=StubStore(),
                clerk_secret_key="sk_test_example",
                clerk_publishable_key=publishable_key,
                clerk_authorized_parties=None,
                vercel_env="production",
                vercel_url="deploy-46.vercel.app",
                vercel_branch_url="fusball-git-pr-46.vercel.app",
            )

    def test_vercel_entrypoint_passes_vercel_env_variables_to_create_app(self) -> None:
        env = {
            "FUSBALL_AUTH_MODE": "clerk",
            "DATABASE_URL": "postgresql://example/db",
            "CLERK_SECRET_KEY": "sk_test_example",
            "CLERK_PUBLISHABLE_KEY": "pk_test_example",
            "VERCEL_ENV": "preview",
            "VERCEL_URL": "deploy-46.vercel.app",
            "VERCEL_BRANCH_URL": "fusball-git-pr-46.vercel.app",
        }
        spec = importlib.util.spec_from_file_location(
            "test_vercel_index_entry",
            ROOT / "api" / "index.py",
        )
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        with (
            patch.dict(os.environ, env, clear=True),
            patch("phone_api.create_app") as mock_create_app,
        ):
            spec.loader.exec_module(module)

        mock_create_app.assert_called_once()
        kwargs = mock_create_app.call_args.kwargs
        self.assertEqual(kwargs["vercel_env"], "preview")
        self.assertEqual(kwargs["vercel_url"], "deploy-46.vercel.app")
        self.assertEqual(kwargs["vercel_branch_url"], "fusball-git-pr-46.vercel.app")


if __name__ == "__main__":
    unittest.main()
