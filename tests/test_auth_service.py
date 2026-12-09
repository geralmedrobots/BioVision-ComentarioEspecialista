import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from security.auth_service import (
    AuthenticationError,
    AuthorizationError,
    AuthService,
    Permission,
    Role,
)


class AuthServiceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.account_path = Path(self.temporary.name) / "security" / "accounts.json"
        self.now = 1000.0
        self.auth = AuthService(
            self.account_path,
            session_timeout_seconds=120,
            clock=lambda: self.now,
        )

    def tearDown(self):
        self.temporary.cleanup()

    def test_first_administrator_must_be_provisioned_explicitly(self):
        self.assertFalse(self.auth.is_provisioned())
        with self.assertRaises(AuthenticationError):
            self.auth.authenticate("admin", "some-long-password")

        self.auth.provision_initial_administrator("admin.user", "a-very-long-password")

        self.assertTrue(self.auth.is_provisioned())
        stored = json.loads(self.account_path.read_text(encoding="utf-8"))
        user = stored["users"]["admin.user"]
        self.assertNotIn("a-very-long-password", self.account_path.read_text(encoding="utf-8"))
        self.assertEqual(user["role"], Role.ADMINISTRATOR.value)
        self.assertNotEqual(user["password_hash"], "a-very-long-password")

    def test_initial_administrator_cannot_be_provisioned_twice(self):
        self.auth.provision_initial_administrator("admin", "a-very-long-password")

        with self.assertRaises(AuthenticationError):
            self.auth.provision_initial_administrator("second", "another-long-password")

    def test_equal_passwords_use_distinct_salts_and_identifiers_are_case_insensitive(self):
        password = "Palavra-passe sintética 123!"
        self.auth.provision_initial_administrator("admin", password)
        admin = self.auth.authenticate("admin", password)
        self.auth.create_user(admin, "revisor", password, Role.REVIEWER)
        with self.assertRaisesRegex(AuthenticationError, "Já existe"):
            self.auth.create_user(admin, "REVISOR", password, Role.SPECIALIST)
        users = json.loads(self.account_path.read_text(encoding="utf-8"))["users"]
        self.assertNotEqual(users["admin"]["salt"], users["revisor"]["salt"])
        self.assertNotEqual(users["admin"]["password_hash"], users["revisor"]["password_hash"])

    def test_failed_account_write_preserves_previous_credentials(self):
        password = "Palavra-passe sintética 123!"
        self.auth.provision_initial_administrator("admin", password)
        admin = self.auth.authenticate("admin", password)
        previous = self.account_path.read_bytes()
        with patch("security.auth_service.os.replace", side_effect=PermissionError):
            with self.assertRaisesRegex(AuthenticationError, "guardar a base"):
                self.auth.create_user(admin, "revisor", password, Role.REVIEWER)
        self.assertEqual(self.account_path.read_bytes(), previous)
        self.assertEqual(self.auth.list_users(admin), (("admin", Role.ADMINISTRATOR, True),))

    def test_role_permissions_and_user_management_are_enforced(self):
        self.auth.provision_initial_administrator("admin", "a-very-long-password")
        admin = self.auth.authenticate("admin", "a-very-long-password")
        self.auth.create_user(
            admin,
            "reviewer",
            "reviewer-long-password",
            Role.REVIEWER,
        )
        reviewer = self.auth.authenticate("reviewer", "reviewer-long-password")

        self.assertEqual(
            self.auth.require(reviewer, Permission.VIEW_RECORDS),
            reviewer,
        )
        with self.assertRaises(AuthorizationError):
            self.auth.require(reviewer, Permission.RESTORE_BACKUPS)
        with self.assertRaises(AuthorizationError):
            self.auth.create_user(
                reviewer,
                "another",
                "another-long-password",
                Role.SPECIALIST,
            )

    def test_repeated_failures_lock_account_until_timeout(self):
        self.auth.provision_initial_administrator("admin", "a-very-long-password")

        for _ in range(5):
            with self.assertRaises(AuthenticationError):
                self.auth.authenticate("admin", "incorrect-password")
        with self.assertRaises(AuthenticationError):
            self.auth.authenticate("admin", "a-very-long-password")

        self.now += 301
        session = self.auth.authenticate("admin", "a-very-long-password")
        self.assertEqual(session.role, Role.ADMINISTRATOR)

    def test_disabled_account_revokes_existing_session(self):
        self.auth.provision_initial_administrator("admin", "a-very-long-password")
        admin = self.auth.authenticate("admin", "a-very-long-password")
        self.auth.create_user(
            admin,
            "specialist",
            "specialist-long-password",
            Role.SPECIALIST,
        )
        specialist = self.auth.authenticate("specialist", "specialist-long-password")

        self.auth.set_user_enabled(admin, "specialist", False)
        self.auth.set_user_enabled(admin, "specialist", True)

        with self.assertRaises(AuthorizationError):
            self.auth.require(specialist, Permission.VIEW_RECORDS)

    def test_password_change_invalidates_existing_sessions(self):
        self.auth.provision_initial_administrator("admin", "a-very-long-password")
        admin = self.auth.authenticate("admin", "a-very-long-password")
        self.auth.create_user(
            admin,
            "specialist",
            "specialist-long-password",
            Role.SPECIALIST,
        )
        specialist = self.auth.authenticate("specialist", "specialist-long-password")

        self.auth.change_password(
            admin,
            "updated-specialist-password",
            username="specialist",
        )

        with self.assertRaises(AuthorizationError):
            self.auth.require(specialist, Permission.VIEW_RECORDS)
        self.assertEqual(
            self.auth.authenticate("specialist", "updated-specialist-password").role,
            Role.SPECIALIST,
        )

    def test_role_change_invalidates_previous_session(self):
        self.auth.provision_initial_administrator("admin", "a-very-long-password")
        admin = self.auth.authenticate("admin", "a-very-long-password")
        self.auth.create_user(
            admin,
            "specialist",
            "specialist-long-password",
            Role.SPECIALIST,
        )
        specialist = self.auth.authenticate("specialist", "specialist-long-password")

        self.auth.set_user_role(admin, "specialist", Role.REVIEWER)

        with self.assertRaises(AuthorizationError):
            self.auth.require(specialist, Permission.VIEW_RECORDS)
        self.assertEqual(
            self.auth.authenticate("specialist", "specialist-long-password").role,
            Role.REVIEWER,
        )

    def test_last_administrator_cannot_be_disabled(self):
        self.auth.provision_initial_administrator("admin", "a-very-long-password")
        admin = self.auth.authenticate("admin", "a-very-long-password")

        with self.assertRaises(AuthenticationError):
            self.auth.set_user_enabled(admin, "admin", False)
        self.assertEqual(
            self.auth.list_users(admin),
            (("admin", Role.ADMINISTRATOR, True),),
        )

    def test_expired_or_logged_out_session_is_rejected(self):
        self.auth.provision_initial_administrator("admin", "a-very-long-password")
        session = self.auth.authenticate("admin", "a-very-long-password")
        self.now += 121

        with self.assertRaises(AuthorizationError):
            self.auth.require(session, Permission.VIEW_RECORDS)

        active = self.auth.authenticate("admin", "a-very-long-password")
        self.auth.logout(active)
        with self.assertRaises(AuthorizationError):
            self.auth.require(active, Permission.VIEW_RECORDS)

    def test_authentication_configuration_and_credentials_are_validated(self):
        with self.assertRaises(ValueError):
            AuthService(self.account_path, session_timeout_seconds=59)
        with self.assertRaises(AuthenticationError):
            AuthService._validate_username("invalid username")
        with self.assertRaises(AuthenticationError):
            AuthService._validate_password("x" * 1025)

    def test_malformed_account_storage_fails_closed(self):
        self.account_path.parent.mkdir(parents=True, exist_ok=True)
        for contents in (
            "{",
            '{"version":2,"users":{}}',
            '{"version":1,"users":{"admin":{"username":"admin"}}}',
        ):
            with self.subTest(contents=contents):
                self.account_path.write_text(contents, encoding="utf-8")
                with self.assertRaises(AuthenticationError):
                    self.auth.is_provisioned()

    def test_corrupted_encoded_credentials_are_rejected(self):
        self.auth.provision_initial_administrator("admin", "a-very-long-password")
        stored = json.loads(self.account_path.read_text(encoding="utf-8"))
        stored["users"]["admin"]["salt"] = "not-base64!"
        self.account_path.write_text(json.dumps(stored), encoding="utf-8")

        with self.assertRaises(AuthenticationError):
            self.auth.is_provisioned()

    def test_last_administrator_cannot_be_demoted(self):
        self.auth.provision_initial_administrator("admin", "a-very-long-password")
        admin = self.auth.authenticate("admin", "a-very-long-password")

        with self.assertRaises(AuthenticationError):
            self.auth.set_user_role(admin, "admin", Role.SPECIALIST)

        self.assertEqual(self.auth.list_users(admin)[0][1], Role.ADMINISTRATOR)


if __name__ == "__main__":
    unittest.main()
