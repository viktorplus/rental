"""Tests of registration, login, token refresh, logout and the profile, through HTTP."""

import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import Group, Permission
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework.throttling import ScopedRateThrottle

from apps.common.tests.factories import bearer, create_landlord, create_listing, create_user
from apps.users.constants import LANDLORD_GROUP, MODERATOR_GROUP, TENANT_GROUP
from apps.users.models import User

PASSWORD = "Kx9!veryStrong-pass"
# A fast hasher: the tests create and check passwords many times, the real one is slow on purpose.
FAST_PASSWORDS = override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])


def limit(scope: str) -> int:
    """Return how many attempts a minute the throttle rate of the scope allows ("10/min" gives 10)."""
    return int(settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"][scope].split("/")[0])


@FAST_PASSWORDS
class AuthApiTestCase(TestCase):
    """The common start: an API client and an empty cache, so login attempts of other tests do not count."""

    client_class = APIClient

    def setUp(self) -> None:
        """Clear the cache: the login limit keeps its counters there."""
        cache.clear()

    def login(self, email: str, password: str = PASSWORD) -> Any:
        """Send the login request and return the response."""
        return self.client.post("/api/v1/auth/login/", {"email": email, "password": password}, format="json")


class RegisterTests(AuthApiTestCase):
    """auth/register/: 202 without a profile and tokens; the password twice; a taken email gets the same answer."""

    DATA = {"first_name": "Anna", "last_name": "Berg", "email": "Anna@Example.com", "password": PASSWORD,
            "password2": PASSWORD}
    ACCEPTED = {"detail": "Registration accepted. Open the link in the mail to confirm the email, then log in."}

    def register(self, **data: Any) -> Any:
        """Send the registration request with the default data and these changes."""
        return self.client.post("/api/v1/auth/register/", {**self.DATA, **data}, format="json")

    def test_free_email_gets_202_and_a_tenant(self) -> None:
        """202 with one sentence: no profile, no tokens; a tenant with a hashed password and no confirmed email."""
        response = self.register()
        self.assertEqual((response.status_code, response.json()), (202, self.ACCEPTED))
        self.assertEqual(response.cookies, {})
        user = User.objects.get()
        self.assertEqual((user.email, user.first_name, user.last_name), ("anna@example.com", "Anna", "Berg"))
        self.assertEqual(list(user.groups.values_list("name", flat=True)), [TENANT_GROUP])
        self.assertTrue(user.check_password(PASSWORD))
        self.assertIsNone(user.email_verified_at)

    def test_landlord_flag_adds_landlord_group(self) -> None:
        """is_landlord=true: the user is in both groups."""
        self.assertEqual(self.register(is_landlord=True).status_code, 202)
        self.assertCountEqual(User.objects.get().groups.values_list("name", flat=True), [TENANT_GROUP, LANDLORD_GROUP])

    def test_different_passwords_get_400_on_password2(self) -> None:
        """The second password differs: 400, the error lies under fields.password2, nobody is created."""
        response = self.register(password2="Other!pass-2026")
        self.assertEqual((response.status_code, response.json()["fields"]), (400, {
            "password2": ["Passwords do not match"],
        }))
        self.assertFalse(User.objects.exists())

    def test_taken_email_gets_the_same_answer_and_changes_nothing(self) -> None:
        """A taken email (in another case) and a free one get equal answers; the existing account stays as it was."""
        owner = create_user("anna@example.com", TENANT_GROUP, first_name="Erste", password="Old!pass-2026")
        taken = self.register()
        free = self.register(email="lena@example.com")
        self.assertEqual((taken.status_code, dict(taken.headers), taken.content, taken.cookies),
                         (free.status_code, dict(free.headers), free.content, free.cookies))
        owner.refresh_from_db()
        self.assertEqual((owner.first_name, owner.check_password("Old!pass-2026")), ("Erste", True))
        self.assertEqual(list(owner.groups.values_list("name", flat=True)), [TENANT_GROUP])
        self.assertEqual(User.objects.filter(email="anna@example.com").count(), 1)


class LoginTests(AuthApiTestCase):
    """auth/login/: login by email gives a token pair; a wrong password and an unknown email look the same."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a tenant with a known password."""
        cls.user = create_user("tenant@example.com", TENANT_GROUP, password=PASSWORD)

    def test_login_by_email_in_any_case_gives_pair(self) -> None:
        """200 with access and refresh; the email is found in any case."""
        response = self.login("Tenant@Example.COM")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()), {"access", "refresh"})

    def test_wrong_password_and_unknown_email_get_same_401(self) -> None:
        """Both answers are equal: the response does not tell whether such an email exists."""
        wrong_password = self.login("tenant@example.com", "Wrong!pass-2026")
        unknown_email = self.login("nobody@example.com")
        self.assertEqual((wrong_password.status_code, wrong_password.json()), (401, {
            "detail": "No active account found with the given credentials", "code": "no_active_account",
        }))
        self.assertEqual((unknown_email.status_code, unknown_email.json()),
                         (wrong_password.status_code, wrong_password.json()))

    def test_attempt_over_the_limit_in_a_minute_gets_429(self) -> None:
        """One login attempt more than the "login" rate allows in a minute gets 429 throttled."""
        for _ in range(limit("login")):
            self.assertEqual(self.login("tenant@example.com", "Wrong!pass-2026").status_code, 401)
        response = self.login("tenant@example.com")
        self.assertEqual((response.status_code, response.json()["code"]), (429, "throttled"))

    def test_attempts_at_the_same_time_do_not_dodge_the_limit(self) -> None:
        """Attempts in parallel threads, twice the "login" rate: exactly the rate gets through, the rest get 429.

        The throttle asks the clock between reading and writing its history: a slow clock lets every thread read the
        history before anyone writes to it. An empty form gets 400 without a database query.
        """
        def slow_clock() -> float:
            time.sleep(0.05)
            return time.time()

        def attempt(number: int) -> int:
            return APIClient().post("/api/v1/auth/login/", {}, format="json").status_code

        attempts = 2 * limit("login")
        with (mock.patch.object(ScopedRateThrottle, "timer", staticmethod(slow_clock)),
              ThreadPoolExecutor(attempts) as threads):
            codes = list(threads.map(attempt, range(attempts)))
        self.assertEqual((codes.count(400), codes.count(429)), (limit("login"), attempts - limit("login")))

    # Without a proxy, whatever SITE_DOMAIN says in .env; behind one - test_site_domain.py.
    @override_settings(REST_FRAMEWORK={**settings.REST_FRAMEWORK, "NUM_PROXIES": 0})
    def test_limit_ignores_forwarded_for_header(self) -> None:
        """Another X-Forwarded-For in every request does not dodge the limit: it counts by the connection address."""
        for number in range(limit("login")):
            response = self.client.post("/api/v1/auth/login/", {"email": "tenant@example.com", "password": "x"},
                                        format="json", HTTP_X_FORWARDED_FOR=f"10.0.0.{number}")
            self.assertEqual(response.status_code, 401)
        response = self.client.post("/api/v1/auth/login/", {"email": "tenant@example.com", "password": PASSWORD},
                                    format="json", HTTP_X_FORWARDED_FOR="10.0.0.99")
        self.assertEqual((response.status_code, response.json()["code"]), (429, "throttled"))

    def test_login_and_registration_count_apart_and_reading_has_no_limit(self) -> None:
        """Login and registration each have their own limit; a used up one does not touch the other or reading."""
        for _ in range(limit("login") + 1):
            self.assertEqual(self.client.get("/api/v1/auth/me/", **bearer(self.user)).status_code, 200)
        for _ in range(limit("register")):
            self.assertEqual(self.client.post("/api/v1/auth/register/", {}, format="json").status_code, 400)
        self.assertEqual(self.client.post("/api/v1/auth/register/", {}, format="json").status_code, 429)
        self.assertEqual(self.login("tenant@example.com").status_code, 200)
        for _ in range(limit("login") - 1):
            self.login("tenant@example.com", "Wrong!pass-2026")
        self.assertEqual(self.login("tenant@example.com").status_code, 429)
        self.assertEqual(self.client.get("/api/v1/auth/me/", **bearer(self.user)).status_code, 200)

    def test_registration_over_the_limit_gets_the_same_429_for_any_email(self) -> None:
        """Over the "register" rate a free and a taken email get one 429 throttled, as login does; nothing new."""
        for _ in range(limit("register")):
            self.client.post("/api/v1/auth/register/", {}, format="json")
        users = User.objects.count()
        answers = [self.client.post("/api/v1/auth/register/", {
            "first_name": "Anna", "last_name": "Berg", "email": email, "password": PASSWORD, "password2": PASSWORD,
        }, format="json") for email in ("tenant@example.com", "new@example.com")]
        self.assertEqual([(answer.status_code, answer.json().get("code"), set(answer.json())) for answer in answers],
                         [(429, "throttled", {"detail", "code"})] * 2)
        self.assertEqual(User.objects.count(), users)


class TokenTests(AuthApiTestCase):
    """auth/refresh/ and auth/logout/: rotation, the blacklist, the refresh token only from the body."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a tenant with a known password."""
        cls.user = create_user("tenant@example.com", TENANT_GROUP, password=PASSWORD)

    def refresh(self, token: str | None = None) -> Any:
        """Send the refresh request: with the token in the body, or with an empty body."""
        return self.client.post("/api/v1/auth/refresh/", {"refresh": token} if token else {}, format="json")

    def test_refresh_rotates_and_old_refresh_is_rejected(self) -> None:
        """Refresh gives a new pair with a new refresh token; the old one used again gets 401 token_not_valid."""
        old = self.login("tenant@example.com").json()["refresh"]
        response = self.refresh(old)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()), {"access", "refresh"})
        self.assertNotEqual(response.json()["refresh"], old)
        again = self.refresh(old)
        self.assertEqual((again.status_code, again.json()["code"]), (401, "token_not_valid"))

    def test_refresh_and_logout_of_a_deleted_user(self) -> None:
        """The user is deleted while logged in: refresh is 401 token_not_valid, logout stays 204."""
        refresh = self.login("tenant@example.com").json()["refresh"]
        User.objects.get(email="tenant@example.com").delete()
        response = self.refresh(refresh)
        self.assertEqual((response.status_code, response.json()["code"]), (401, "token_not_valid"))
        response = self.client.post("/api/v1/auth/logout/", {"refresh": refresh}, format="json")
        self.assertEqual(response.status_code, 204)

    def test_refresh_without_token_in_body_gets_400(self) -> None:
        """After a login the body has no refresh token: 400, the field is required; nothing else is read."""
        self.login("tenant@example.com")
        response = self.refresh()
        self.assertEqual((response.status_code, response.json()["fields"]), (400, {
            "refresh": ["This field is required."],
        }))

    def test_logout_blacklists_refresh(self) -> None:
        """204; the refresh token is in the blacklist, so refresh with it gets 401."""
        refresh = self.login("tenant@example.com").json()["refresh"]
        response = self.client.post("/api/v1/auth/logout/", {"refresh": refresh}, format="json")
        self.assertEqual(response.status_code, 204)
        self.assertEqual(self.refresh(refresh).status_code, 401)

    def test_logout_with_bad_refresh_gets_401(self) -> None:
        """A broken or already revoked refresh token: 401 token_not_valid."""
        response = self.client.post("/api/v1/auth/logout/", {"refresh": "not-a-token"}, format="json")
        self.assertEqual((response.status_code, response.json()["code"]), (401, "token_not_valid"))

    def test_logout_without_token_in_body_gets_400(self) -> None:
        """After a login the body has no refresh token: 400, the field is required, the token stays valid."""
        refresh = self.login("tenant@example.com").json()["refresh"]
        response = self.client.post("/api/v1/auth/logout/", {}, format="json")
        self.assertEqual((response.status_code, response.json()["fields"]), (400, {
            "refresh": ["This field is required."],
        }))
        self.assertEqual(self.refresh(refresh).status_code, 200)

    def test_answers_carry_tokens_only_in_the_body(self) -> None:
        """Login, refresh and logout set nothing in the browser: no Set-Cookie header in any of them."""
        login = self.login("tenant@example.com")
        refresh = self.refresh(login.json()["refresh"])
        logout = self.client.post("/api/v1/auth/logout/", {"refresh": refresh.json()["refresh"]}, format="json")
        for name, response in (("login", login), ("refresh", refresh), ("logout", logout)):
            with self.subTest(answer=name):
                self.assertEqual(response.cookies, {})


class AccessTests(AuthApiTestCase):
    """Login is needed by default: 401 without it, 403 when logged in without the role; open addresses stay open."""

    def test_me_without_token_gets_401(self) -> None:
        """No token: 401 not_authenticated."""
        response = self.client.get("/api/v1/auth/me/")
        self.assertEqual((response.status_code, response.json()), (401, {
            "detail": "Authentication credentials were not provided.", "code": "not_authenticated",
        }))

    def test_bad_token_gets_401_token_not_valid(self) -> None:
        """A broken or expired token: 401 token_not_valid."""
        response = self.client.get("/api/v1/auth/me/", HTTP_AUTHORIZATION="Bearer not-a-token")
        self.assertEqual((response.status_code, response.json()["code"]), (401, "token_not_valid"))

    def test_become_landlord_gives_landlord_permission(self) -> None:
        """A tenant: 200 with the profile, the user now has listings.add_listing; a repeat gets the same 200."""
        tenant = create_user("tenant@example.com", TENANT_GROUP)
        response = self.client.post("/api/v1/auth/become-landlord/", **bearer(tenant))
        self.assertEqual(response.status_code, 200)
        self.assertCountEqual(response.json()["groups"], [TENANT_GROUP, LANDLORD_GROUP])
        self.assertIs(response.json()["is_landlord"], True)
        self.assertTrue(User.objects.get(pk=tenant.pk).has_perm("listings.add_listing"))
        again = self.client.post("/api/v1/auth/become-landlord/", **bearer(tenant))
        self.assertEqual((again.status_code, again.json()), (200, response.json()))

    def test_become_landlord_401_and_403(self) -> None:
        """Not logged in: 401; logged in without the tenant role: 403 permission_denied."""
        self.assertEqual(self.client.post("/api/v1/auth/become-landlord/").status_code, 401)
        landlord = create_user("landlord@example.com", LANDLORD_GROUP)
        response = self.client.post("/api/v1/auth/become-landlord/", **bearer(landlord))
        self.assertEqual((response.status_code, response.json()), (403, {
            "detail": "Only a tenant can do this.", "code": "permission_denied",
        }))

    def test_open_addresses_need_no_token(self) -> None:
        """health/, the places and the catalog answer 200 without a token."""
        for url in ("/api/v1/health/", "/api/v1/locations/lands/", "/api/v1/locations/cities/",
                    "/api/v1/listings/"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_api_root_is_404_with_login_too(self) -> None:
        """/api/v1/ is not an address for anyone: the common JSON 404 without a token and with one."""
        user = create_user("tenant@example.com", TENANT_GROUP)
        for name, headers in (("anonymous", {}), ("logged in", bearer(user))):
            with self.subTest(user=name):
                response = self.client.get("/api/v1/", **headers)
                self.assertEqual((response.status_code, response.json()),
                                 (404, {"detail": "Not found.", "code": "not_found"}))


class ProfileTests(AuthApiTestCase):
    """auth/me/: GET shows the profile, PATCH changes only the first and last name."""

    def test_get_shows_profile(self) -> None:
        """The profile of the logged-in user, groups as names."""
        user = create_user("tenant@example.com", TENANT_GROUP)
        response = self.client.get("/api/v1/auth/me/", **bearer(user))
        self.assertEqual(response.json(), {"id": str(user.pk), "email": "tenant@example.com", "first_name": "Test",
                                           "last_name": "User", "groups": [TENANT_GROUP], "is_landlord": False,
                                           "is_tenant": True, "landlord_verified": False})

    def test_is_landlord_follows_the_permission(self) -> None:
        """True with the landlord group, with the permission of one's own and for a superuser; false for a tenant."""
        own_permission = create_user("own@example.com", TENANT_GROUP)
        own_permission.user_permissions.add(Permission.objects.get(codename="add_listing"))
        users = {
            create_user("tenant@example.com", TENANT_GROUP): False,
            create_user("landlord@example.com", LANDLORD_GROUP): True,
            own_permission: True,
            create_user("root@example.com", is_superuser=True): True,
        }
        for user, expected in users.items():
            with self.subTest(user=user.email):
                self.assertIs(self.client.get("/api/v1/auth/me/", **bearer(user)).json()["is_landlord"], expected)

    def test_is_tenant_tells_who_may_become_a_landlord(self) -> None:
        """is_tenant is the permission auth/become-landlord/ checks: a moderator without a role gets false and 403."""
        users = {
            create_user("tenant@example.com", TENANT_GROUP): True,
            create_user("landlord@example.com", LANDLORD_GROUP): False,
            create_user("moderator@example.com", MODERATOR_GROUP): False,
            create_user("root@example.com", is_superuser=True): True,
        }
        for user, expected in users.items():
            with self.subTest(user=user.email):
                self.assertIs(self.client.get("/api/v1/auth/me/", **bearer(user)).json().get("is_tenant"), expected)
                status = self.client.post("/api/v1/auth/become-landlord/", **bearer(user)).status_code
                self.assertEqual(status, 200 if expected else 403)

    def test_profile_tells_whether_the_landlord_is_verified(self) -> None:
        """landlord_verified is false until an administrator verifies the landlord, the date itself is not shown."""
        shown = [self.client.get("/api/v1/auth/me/", **bearer(user)).json()["landlord_verified"]
                 for user in (create_user("new@example.com", LANDLORD_GROUP), create_landlord())]
        self.assertEqual(shown, [False, True])

    def test_landlord_verified_tells_whether_own_listings_are_in_the_catalog(self) -> None:
        """The warning of the site follows landlord_verified: a superuser's listing waits for the date as any other."""
        root = create_user("root@example.com", is_superuser=True)
        listing = create_listing(owner=root)
        for verified_at in (None, timezone.now()):
            with self.subTest(verified=verified_at is not None):
                User.objects.filter(pk=root.pk).update(landlord_verified_at=verified_at)
                verified = self.client.get("/api/v1/auth/me/", **bearer(root)).json()["landlord_verified"]
                catalog = [row["id"] for row in self.client.get("/api/v1/listings/").json()["results"]]
                self.assertEqual((verified, str(listing.pk) in catalog), (verified_at is not None,) * 2)

    def test_patch_changes_only_names(self) -> None:
        """The email, groups and staff flag in the body are ignored; the response is the new profile."""
        user = create_user("tenant@example.com", TENANT_GROUP)
        response = self.client.patch("/api/v1/auth/me/", {
            "first_name": "Anna", "last_name": "Berg", "email": "boss@example.com", "is_staff": True,
            "groups": [LANDLORD_GROUP],
        }, format="json", **bearer(user))
        self.assertEqual(response.status_code, 200)
        self.assertEqual((response.json()["first_name"], response.json()["last_name"]), ("Anna", "Berg"))
        user.refresh_from_db()
        self.assertEqual((user.first_name, user.last_name, user.email, user.is_staff),
                         ("Anna", "Berg", "tenant@example.com", False))
        self.assertEqual(list(user.groups.all()), [Group.objects.get(name=TENANT_GROUP)])

    def test_patch_under_jwt_names_the_user_in_history(self) -> None:
        """A profile edit with a JWT, with no session, is recorded in the history as made by that user."""
        user = create_user("tenant@example.com", TENANT_GROUP)
        response = self.client.patch("/api/v1/auth/me/", {"first_name": "Anna"}, format="json", **bearer(user))
        self.assertEqual(response.status_code, 200)
        record = user.history.first()
        self.assertEqual((record.first_name, record.history_user), ("Anna", user))

    def test_patch_with_empty_name_gets_400(self) -> None:
        """An empty first name: 400 with the error under fields.first_name."""
        user = create_user("tenant@example.com", TENANT_GROUP)
        response = self.client.patch("/api/v1/auth/me/", {"first_name": ""}, format="json", **bearer(user))
        self.assertEqual((response.status_code, list(response.json()["fields"])), (400, ["first_name"]))
