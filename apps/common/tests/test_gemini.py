"""Tests of the Gemini client: what goes out, what comes back and which failure stops a run. No network is used."""

from typing import Any
from unittest import mock

from django.test import SimpleTestCase, override_settings
from google.genai.errors import ClientError

from apps.common.constants import DEFAULT_GEMINI_MODEL
from apps.common.services.gemini import GeminiClient, GeminiError, GeminiQuotaExceeded, gemini_client, read_answer

SCHEMA = {"type": "object", "properties": {"score": {"type": "number"}}, "required": ["score"]}


def quota_error(quota_id: str) -> ClientError:
    """A 429 RESOURCE_EXHAUSTED in the shape the Gemini API sends it (google.rpc.QuotaFailure)."""
    details = [{"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [{"quotaId": quota_id}]}]
    return ClientError(429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "Quota exceeded.",
                                       "details": details}})


class GeminiClientTests(SimpleTestCase):
    """The client with the google-genai library replaced."""

    def setUp(self) -> None:
        """Replace the client of the library; a request reaches no network."""
        patcher = mock.patch("google.genai.Client")
        self.library = patcher.start()
        self.addCleanup(patcher.stop)
        self.generate = self.library.return_value.models.generate_content

    @staticmethod
    def ask(payload: dict[str, Any] | None = None) -> str:
        """Send a request through a new client."""
        return GeminiClient("test-key", "some-model").generate_json("Rate it.", SCHEMA, payload or {})

    def test_request_carries_the_prompt_the_schema_and_the_data(self) -> None:
        """The prompt goes as the system instruction, the data as JSON text in its own letters; the answer is text."""
        self.generate.return_value.text = '{"score": 6}'
        self.assertEqual(self.ask({"text": "Тихо"}), '{"score": 6}')
        request = self.generate.call_args.kwargs
        self.assertEqual((request["model"], request["contents"]), ("some-model", '{"text": "Тихо"}'))
        self.assertEqual((request["config"]["system_instruction"], request["config"]["response_json_schema"],
                          request["config"]["response_mime_type"]), ("Rate it.", SCHEMA, "application/json"))

    def test_library_error_becomes_gemini_error_without_the_key(self) -> None:
        """A failure of the library is a GeminiError whose text does not carry the key."""
        self.generate.side_effect = RuntimeError("request with test-key failed")
        with self.assertRaises(GeminiError) as caught:
            self.ask()
        self.assertNotIn("test-key", str(caught.exception))
        self.assertNotIsInstance(caught.exception, GeminiQuotaExceeded)

    def test_daily_quota_is_told_from_the_minute_quota(self) -> None:
        """A used up daily limit is GeminiQuotaExceeded; a per-minute limit is a plain GeminiError."""
        self.generate.side_effect = quota_error("GenerateRequestsPerDayPerProjectPerModel-FreeTier")
        with self.assertRaises(GeminiQuotaExceeded):
            self.ask()
        self.generate.side_effect = quota_error("GenerateRequestsPerMinutePerProjectPerModel-FreeTier")
        with self.assertRaises(GeminiError) as caught:
            self.ask()
        self.assertNotIsInstance(caught.exception, GeminiQuotaExceeded)

    def test_client_comes_from_the_settings_and_only_with_a_key(self) -> None:
        """Without GEMINI_API_KEY there is no client; an empty GEMINI_MODEL is the default model."""
        self.assertIsNone(gemini_client())
        with override_settings(GEMINI_API_KEY="test-key", GEMINI_MODEL=""):
            self.assertEqual(gemini_client().model_name, DEFAULT_GEMINI_MODEL)
        with override_settings(GEMINI_API_KEY="test-key", GEMINI_MODEL="other"):
            self.assertEqual(gemini_client().model_name, "other")

    def test_library_takes_the_settings_of_the_client(self) -> None:
        """The real library accepts the timeout and the retries: it checks them when the client is made."""
        mock.patch.stopall()
        self.assertEqual(GeminiClient("test-key", "some-model").model_name, "some-model")

    def test_answer_outside_json_is_gemini_error(self) -> None:
        """An answer that is not a JSON object is a GeminiError."""
        for text in ("Sure! Here it is", "[1]", ""):
            with self.subTest(text=text), self.assertRaises(GeminiError):
                read_answer(text)
