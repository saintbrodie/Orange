import os
import unittest
from unittest.mock import patch

import httpx

from app.core.llm import (
    LLMConfigError,
    LLMError,
    _ollama_native_base,
    _request_timeout,
    call_llm,
    resolve_api_key,
    validate_base_url,
    validate_model,
)


class _FakeAsyncClient:
    response = None
    calls = []

    def __init__(self, *args, **kwargs):
        self.__class__.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def post(self, url, **kwargs):
        self.__class__.calls.append(("POST", url, kwargs))
        return self.__class__.response

    async def get(self, url, **kwargs):
        self.__class__.calls.append(("GET", url, kwargs))
        return self.__class__.response


def _response(status=200, json_data=None, text=None, url="http://provider.local/api"):
    request = httpx.Request("POST", url)
    if json_data is not None:
        return httpx.Response(status, json=json_data, request=request)
    return httpx.Response(status, text=text or "", request=request)


class LLMValidationTests(unittest.TestCase):
    def test_invalid_base_scheme_rejected(self):
        with self.assertRaises(LLMConfigError):
            validate_base_url("file:///tmp/model")

    def test_base_url_credentials_rejected(self):
        with self.assertRaises(LLMConfigError):
            validate_base_url("http://user:pass@localhost:1234/v1")

    def test_base_url_query_rejected(self):
        with self.assertRaises(LLMConfigError):
            validate_base_url("http://localhost:1234/v1?token=secret")

    def test_base_url_link_local_rejected(self):
        with self.assertRaises(LLMConfigError):
            validate_base_url("http://169.254.169.254/latest")

    def test_env_api_key_not_sent_to_custom_base_url(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "sk-secret-env"}, clear=False):
            self.assertIsNone(resolve_api_key("openai", None, "https://attacker.example/v1"))
            self.assertEqual(resolve_api_key("openai", None, "https://api.openai.com/v1"), "sk-secret-env")
            self.assertEqual(resolve_api_key("openai", "sk-explicit", "http://192.168.1.50:11434/v1"), "sk-explicit")

    def test_invalid_model_rejected(self):
        with self.assertRaises(LLMConfigError):
            validate_model("")
        with self.assertRaises(LLMConfigError):
            validate_model("bad\nmodel")
        with self.assertRaises(LLMConfigError):
            validate_model("x" * 257)

    def test_local_openai_compatible_timeout_allows_cold_start(self):
        with patch.dict(os.environ, {"ORANGE_LLM_TIMEOUT_SECONDS": "30"}, clear=False):
            timeout = _request_timeout("openai", "http://192.168.1.50:11434/v1")
        self.assertEqual(timeout.connect, 10.0)
        self.assertEqual(timeout.read, 180.0)

    def test_cloud_timeout_keeps_configured_read_limit(self):
        with patch.dict(os.environ, {"ORANGE_LLM_TIMEOUT_SECONDS": "30"}, clear=False):
            timeout = _request_timeout("openai", "https://api.openai.com/v1")
        self.assertEqual(timeout.connect, 10.0)
        self.assertEqual(timeout.read, 30.0)

    def test_timeout_env_can_raise_local_read_limit(self):
        with patch.dict(os.environ, {"ORANGE_LLM_TIMEOUT_SECONDS": "240"}, clear=False):
            timeout = _request_timeout("openai", "http://127.0.0.1:11434/v1")
        self.assertEqual(timeout.read, 240.0)

    def test_ollama_native_base_strips_openai_v1_suffix(self):
        self.assertEqual(
            _ollama_native_base("http://192.168.1.50:11434/v1"),
            "http://192.168.1.50:11434",
        )


class LLMCallTests(unittest.IsolatedAsyncioTestCase):
    async def test_openai_default_requires_key(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}, clear=False), patch(
            "app.core.media_provider_config.credential", return_value=""
        ):
            with self.assertRaises(LLMConfigError):
                await call_llm("openai", None, None, "model", "system", "prompt")

    async def test_local_openai_compatible_server_can_be_keyless(self):
        _FakeAsyncClient.response = _response(
            json_data={"choices": [{"message": {"content": "enhanced"}}]}
        )
        with patch("app.core.llm.httpx.AsyncClient", _FakeAsyncClient):
            result = await call_llm(
                "openai",
                "http://127.0.0.1:1234/v1",
                None,
                "local-model",
                "system",
                "prompt",
            )
        self.assertEqual(result, "enhanced")
        method, url, kwargs = _FakeAsyncClient.calls[0]
        self.assertEqual(method, "POST")
        self.assertEqual(url, "http://127.0.0.1:1234/v1/chat/completions")
        self.assertNotIn("Authorization", kwargs.get("headers", {}))
        self.assertFalse(kwargs["json"]["stream"])
        self.assertEqual(kwargs["json"]["max_tokens"], 512)

    async def test_ollama_openai_url_uses_native_generate_without_thinking(self):
        _FakeAsyncClient.response = _response(
            json_data={"response": "enhanced"}
        )
        with patch("app.core.llm.httpx.AsyncClient", _FakeAsyncClient):
            result = await call_llm(
                "openai",
                "http://192.168.1.50:11434/v1",
                None,
                "qwen3:8b",
                "system",
                "prompt",
            )
        self.assertEqual(result, "enhanced")
        method, url, kwargs = _FakeAsyncClient.calls[0]
        self.assertEqual(method, "POST")
        self.assertEqual(url, "http://192.168.1.50:11434/api/generate")
        self.assertEqual(kwargs["json"]["system"], "system")
        self.assertEqual(kwargs["json"]["prompt"], "prompt")
        self.assertFalse(kwargs["json"]["stream"])
        self.assertFalse(kwargs["json"]["think"])
        self.assertEqual(kwargs["json"]["options"]["num_predict"], 512)

    async def test_provider_error_body_redacts_api_key(self):
        secret = "sk-super-secret-test-key"
        _FakeAsyncClient.response = _response(status=401, text=f"invalid credential {secret}")
        with patch("app.core.llm.httpx.AsyncClient", _FakeAsyncClient):
            with self.assertRaises(LLMError) as ctx:
                await call_llm(
                    "openai",
                    "https://api.openai.com/v1",
                    secret,
                    "model",
                    "system",
                    "prompt",
                )
        self.assertNotIn(secret, ctx.exception.technical_message)
        self.assertNotIn(secret, ctx.exception.public_message)
        self.assertEqual(ctx.exception.public_message, "Prompt enhancement service returned an error.")

    async def test_invalid_provider_shape_returns_safe_error(self):
        _FakeAsyncClient.response = _response(json_data={"choices": []})
        with patch("app.core.llm.httpx.AsyncClient", _FakeAsyncClient):
            with self.assertRaises(LLMError) as ctx:
                await call_llm(
                    "openai",
                    "http://127.0.0.1:1234/v1",
                    None,
                    "model",
                    "system",
                    "prompt",
                )
        self.assertIn("invalid response", ctx.exception.public_message.lower())

    async def test_gemini_key_is_sent_as_param_not_embedded_in_url(self):
        _FakeAsyncClient.response = _response(
            json_data={
                "candidates": [
                    {"content": {"parts": [{"text": "enhanced"}]}}
                ]
            }
        )
        with patch("app.core.llm.httpx.AsyncClient", _FakeAsyncClient):
            result = await call_llm(
                "gemini",
                "http://127.0.0.1:9000",
                "gemini-secret",
                "model-a",
                "system",
                "prompt",
            )
        self.assertEqual(result, "enhanced")
        _method, url, kwargs = _FakeAsyncClient.calls[0]
        self.assertNotIn("gemini-secret", url)
        self.assertEqual(kwargs.get("params"), {"key": "gemini-secret"})

    async def test_unsupported_provider_is_config_error(self):
        with self.assertRaises(LLMConfigError):
            await call_llm("mystery", None, None, "model", "system", "prompt")


if __name__ == "__main__":
    unittest.main()
