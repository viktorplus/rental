"""Numbers of the Gemini client."""

# The model used when GEMINI_MODEL is empty in .env.
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
# One request waits this long, in milliseconds (google-genai takes milliseconds); a longer wait is a hung connection.
AI_REQUEST_TIMEOUT_MS = 60_000
# google-genai repeats a request after a temporary error (408, 429, 5xx, timeout) by itself: all attempts with the
# first one, the pause before the second one in seconds and its growth factor.
AI_REQUEST_ATTEMPTS = 3
AI_RETRY_DELAY = 2
AI_RETRY_BACKOFF = 2
