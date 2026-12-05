"""The test runner of the project: no test opens a network connection."""

import socket
from collections.abc import Callable
from typing import Any

from django.test import override_settings
from django.test.runner import DiscoverRunner
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle


class NetworkBlockedError(RuntimeError):
    """A test tried to open a network connection.

    Not an OSError: code that survives a failure of the network (the geocoder, for one) does not swallow it.
    """


def refuse_connection(connect: Callable[..., Any]) -> Callable[..., Any]:
    """Return the stand-in for socket.connect() or connect_ex() while the tests run."""
    def stand_in(sock: socket.socket, address: Any) -> Any:
        # The address of a Unix socket is a path: the processes of "test --parallel" talk over it inside the computer.
        if isinstance(address, (str, bytes)):
            return connect(sock, address)
        raise NetworkBlockedError(f"Tests do not open network connections: {address!r}. Replace the service by a fake.")
    return stand_in


def refuse_lookup(host: Any, *args: Any, **kwargs: Any) -> None:
    """Stand in for socket.getaddrinfo() while the tests run: a name lookup is a DNS query that leaves the computer."""
    raise NetworkBlockedError(f"Tests do not open network connections: lookup of {host!r}. Replace the service by a "
                              "fake.")


class NoNetworkTestRunner(DiscoverRunner):
    """Django's runner; while the tests run, every socket connection and name lookup raises NetworkBlockedError.

    The geocoder and Gemini are off (NOMINATIM_USER_AGENT and GEMINI_API_KEY empty) whatever .env says: a test turns
    one on with override_settings and a fake. The MySQL client (mysqlclient) connects and looks the host up in C, past
    the Python socket, so tests on MySQL still reach the database.

    The request limits of every address ("user" and "anon") are off: all tests come from one address and would use
    them up. A test of a limit turns it on with mock.patch.object(<throttle class>, "THROTTLE_RATES", <rates>).
    """

    def setup_test_environment(self, **kwargs: Any) -> None:
        """Replace the connect methods and getaddrinfo of the socket, switch the outside services off."""
        super().setup_test_environment(**kwargs)
        self.saved_socket = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo
        socket.socket.connect = refuse_connection(socket.socket.connect)
        socket.socket.connect_ex = refuse_connection(socket.socket.connect_ex)
        socket.getaddrinfo = refuse_lookup
        self.no_services = override_settings(NOMINATIM_USER_AGENT="", GEMINI_API_KEY="")
        self.no_services.enable()
        # Attributes of these classes only: the rates of login, registration and the mail links stay on.
        UserRateThrottle.THROTTLE_RATES = {"user": None}
        AnonRateThrottle.THROTTLE_RATES = {"anon": None}

    def teardown_test_environment(self, **kwargs: Any) -> None:
        """Give the socket its methods and the settings their values back."""
        del UserRateThrottle.THROTTLE_RATES
        del AnonRateThrottle.THROTTLE_RATES
        self.no_services.disable()
        socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo = self.saved_socket
        super().teardown_test_environment(**kwargs)
