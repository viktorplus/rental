"""Numbers of the Gemini client and the domain of the demo emails."""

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
