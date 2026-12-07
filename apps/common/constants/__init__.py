"""Numbers of the Gemini client, the emails of the demo people and the request limits."""

# The model used when GEMINI_MODEL is empty in .env.
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
# One request waits this long, in milliseconds (google-genai takes milliseconds); a longer wait is a hung connection.
AI_REQUEST_TIMEOUT_MS = 60_000
# google-genai repeats a request after a temporary error (408, 429, 5xx, timeout) by itself: all attempts with the
# first one, the pause before the second one in seconds and its growth factor.
AI_REQUEST_ATTEMPTS = 3
AI_RETRY_DELAY = 2
AI_RETRY_BACKOFF = 2
# A listing or a pair on which the model has failed (a broken answer, an error after all attempts) is sent again only
# after this many hours: translate_listings runs every hour, and a text the model fails on would fail every hour.
AI_RETRY_HOURS = 24
# The domain of the demo emails (t1@x.xx, l1@x.xx): seed builds the demo people with it, clear_demo finds them by it.
DEMO_EMAIL_DOMAIN = "x.xx"
# The emails of the demo people of earlier seed versions (landlord1@example.com, tenant12@example.com), a regular
# expression: databases filled before the short logins still hold them, and they are demo people too.
OLD_DEMO_EMAIL_PATTERN = r"^(landlord|tenant)\d+@example\.com$"
# Requests in a minute from one address without login, the "anon" rate of DEFAULT_THROTTLE_RATES: stricter than
# the "user" rate, because a guest is counted by the address only and needs no account to send them.
ANON_REQUESTS_PER_MINUTE = 30
# Requests in a minute of a logged-in user (without login: of one address), the "user" rate.
USER_REQUESTS_PER_MINUTE = 120
# Attempts in a minute from one address to log in, register, confirm the email or ask for a new password: the rates
# "login", "register", "confirm_email" and "password_reset", each counted apart. Few, so a password is not guessed.
ATTEMPTS_PER_MINUTE = 10
