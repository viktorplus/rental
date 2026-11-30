"""Tests of registration, login, token refresh, logout, the profile and the HttpOnly cookies, through HTTP."""

from datetime import timedelta
from typing import Any

from django.contrib.auth.models import Group
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from apps.common.tests.factories import create_user
from apps.users.constants import LANDLORD_GROUP, TENANT_GROUP
from apps.users.models import User

PASSWORD = "Kx9!veryStrong-pass"
# A fast hasher: the tests create and check passwords many times, the real one is slow on purpose.
FAST_PASSWORDS = override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])


def bearer(user: User) -> dict[str, str]:
    """Return the Authorization header with a fresh access token of the user."""
    return {"HTTP_AUTHORIZATION": f"Bearer {RefreshToken.for_user(user).access_token}"}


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
    ACCEPTED = {"detail": "Registration accepted. Log in with your email and password."}

    def register(self, **data: Any) -> Any:
        """Send the registration request with the default data and these changes."""
        return self.client.post("/api/v1/auth/register/", {**self.DATA, **data}, format="json")

    def test_free_email_gets_202_and_a_tenant(self) -> None:
        """202 with one sentence: no profile, no tokens, no cookies; the user is a tenant with a hashed password."""
        response = self.register()
        self.assertEqual((response.status_code, response.json()), (202, self.ACCEPTED))
        self.assertEqual(response.cookies, {})
        user = User.objects.get()
        self.assertEqual((user.email, user.first_name, user.last_name), ("anna@example.com", "Anna", "Berg"))
        self.assertEqual(list(user.groups.values_list("name", flat=True)), [TENANT_GROUP])
        self.assertTrue(user.check_password(PASSWORD))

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

    def test_eleventh_attempt_in_a_minute_gets_429(self) -> None:
        """The login limit is 10 attempts a minute: the 11th gets 429 throttled."""
        for _ in range(10):
            self.assertEqual(self.login("tenant@example.com", "Wrong!pass-2026").status_code, 401)
        response = self.login("tenant@example.com")
        self.assertEqual((response.status_code, response.json()["code"]), (429, "throttled"))

    def test_limit_ignores_forwarded_for_header(self) -> None:
        """Another X-Forwarded-For in every request does not dodge the limit: it counts by the connection address."""
        for number in range(10):
            response = self.client.post("/api/v1/auth/login/", {"email": "tenant@example.com", "password": "x"},
                                        format="json", HTTP_X_FORWARDED_FOR=f"10.0.0.{number}")
            self.assertEqual(response.status_code, 401)
        response = self.client.post("/api/v1/auth/login/", {"email": "tenant@example.com", "password": PASSWORD},
                                    format="json", HTTP_X_FORWARDED_FOR="10.0.0.99")
        self.assertEqual((response.status_code, response.json()["code"]), (429, "throttled"))

    def test_limit_is_only_on_login(self) -> None:
        """Other addresses do not count against the login limit and have none of their own."""
        for _ in range(11):
            self.assertEqual(self.client.get("/api/v1/auth/me/", **bearer(self.user)).status_code, 200)
        self.assertEqual(self.login("tenant@example.com").status_code, 200)


class TokenTests(AuthApiTestCase):
    """auth/refresh/ and auth/logout/: rotation, the blacklist, the refresh token from the body or the cookie."""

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
        self.client.cookies.clear()
        response = self.refresh(old)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()), {"access", "refresh"})
        self.assertNotEqual(response.json()["refresh"], old)
        again = self.refresh(old)
        self.assertEqual((again.status_code, again.json()["code"]), (401, "token_not_valid"))

    def test_refresh_takes_token_from_cookie_without_body(self) -> None:
        """A browser cannot read its HttpOnly cookie: without refresh in the body the cookie is used."""
        self.login("tenant@example.com")
        response = self.refresh()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.cookies["refresh_token"].value, response.json()["refresh"])

    def test_no_refresh_anywhere_gets_400(self) -> None:
        """Neither the body nor the cookie has a refresh token: 400, the field is required."""
        response = self.refresh()
        self.assertEqual((response.status_code, response.json()["fields"]), (400, {
            "refresh": ["This field is required."],
        }))

    def test_logout_blacklists_refresh_and_deletes_cookies(self) -> None:
        """204; the refresh token is in the blacklist, so refresh with it gets 401; both cookies are deleted."""
        refresh = self.login("tenant@example.com").json()["refresh"]
        response = self.client.post("/api/v1/auth/logout/", {"refresh": refresh}, format="json")
        self.assertEqual(response.status_code, 204)
        for name in ("access_token", "refresh_token"):
            with self.subTest(cookie=name):
                self.assertEqual((response.cookies[name].value, response.cookies[name]["max-age"]), ("", 0))
        self.assertEqual(self.refresh(refresh).status_code, 401)

    def test_logout_with_bad_refresh_still_deletes_cookies(self) -> None:
        """A broken or already revoked refresh token: 401 token_not_valid, but both cookies are deleted anyway."""
        self.login("tenant@example.com")
        response = self.client.post("/api/v1/auth/logout/", {"refresh": "not-a-token"}, format="json")
        self.assertEqual((response.status_code, response.json()["code"]), (401, "token_not_valid"))
        for name in ("access_token", "refresh_token"):
            with self.subTest(cookie=name):
                self.assertEqual((response.cookies[name].value, response.cookies[name]["max-age"]), ("", 0))

    def test_logout_by_cookie_without_body(self) -> None:
        """Logout of a browser: the refresh token comes from the cookie and goes to the blacklist."""
        refresh = self.login("tenant@example.com").json()["refresh"]
        self.assertEqual(self.client.post("/api/v1/auth/logout/").status_code, 204)
        self.assertEqual(self.refresh(refresh).status_code, 401)


class CookieTests(AuthApiTestCase):
    """The login and refresh responses set HttpOnly cookies; Secure comes from the JWT_COOKIE_SECURE setting."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a tenant with a known password."""
        cls.user = create_user("tenant@example.com", TENANT_GROUP, password=PASSWORD)

    def test_login_sets_httponly_lax_cookies_for_token_lifetime(self) -> None:
        """Both cookies: HttpOnly, SameSite=Lax, path /, max-age = the token lifetime, no Secure by default."""
        response = self.login("tenant@example.com")
        tokens = response.json()
        for name, key, max_age in (("access_token", "access", 15 * 60), ("refresh_token", "refresh", 24 * 3600)):
            with self.subTest(cookie=name):
                cookie = response.cookies[name]
                self.assertEqual(cookie.value, tokens[key])
                self.assertEqual((cookie["httponly"], cookie["samesite"], cookie["path"], cookie["max-age"]),
                                 (True, "Lax", "/", max_age))
                self.assertEqual(cookie["secure"], "")

    def test_secure_flag_follows_setting(self) -> None:
        """JWT_COOKIE_SECURE=True (a server with HTTPS): the cookies are sent only over HTTPS."""
        with self.settings(JWT_COOKIE_SECURE=True):
            response = self.login("tenant@example.com")
        self.assertTrue(response.cookies["access_token"]["secure"])
        self.assertTrue(response.cookies["refresh_token"]["secure"])

    def test_access_cookie_without_header_logs_in(self) -> None:
        """The middleware turns the access_token cookie into the Authorization header."""
        self.client.cookies["access_token"] = str(RefreshToken.for_user(self.user).access_token)
        response = self.client.get("/api/v1/auth/me/")
        self.assertEqual((response.status_code, response.json()["email"]), (200, "tenant@example.com"))

    def test_header_wins_over_cookie(self) -> None:
        """Both a header and a cookie: the header decides who is logged in."""
        other = create_user("other@example.com", TENANT_GROUP)
        self.client.cookies["access_token"] = str(RefreshToken.for_user(self.user).access_token)
        response = self.client.get("/api/v1/auth/me/", **bearer(other))
        self.assertEqual(response.json()["email"], "other@example.com")

    def test_expired_or_broken_cookie_is_left_out(self) -> None:
        """A dead access_token cookie does not log in: open addresses answer 200, closed ones 401 not_authenticated."""
        expired = AccessToken.for_user(self.user)
        expired.set_exp(lifetime=-timedelta(minutes=1))
        for name, token in (("expired", str(expired)), ("broken", "not-a-token")):
            with self.subTest(cookie=name):
                self.client.cookies["access_token"] = token
                self.assertEqual(self.client.get("/api/v1/listings/").status_code, 200)
                response = self.client.get("/api/v1/auth/me/")
                self.assertEqual((response.status_code, response.json()["code"]), (401, "not_authenticated"))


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
                                           "last_name": "User", "groups": [TENANT_GROUP]})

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
