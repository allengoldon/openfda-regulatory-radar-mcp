import gzip
import io
import json
import unittest
import urllib.error
import urllib.request

from src.fetcher import (
    FetchError,
    HttpNotFoundError,
    SSRFBlockedError,
    SafeHttpFetcher,
    _decode_bounded_response,
    redact_url_secrets,
    validate_official_api_url,
)


def _public_dns(_host: str, _port: int):
    return ["104.16.100.50"]


def _private_dns(_host: str, _port: int):
    return ["127.0.0.1"]


def _metadata_dns(_host: str, _port: int):
    return ["169.254.169.254"]


class _FakeResponse:
    def __init__(self, url: str, body: bytes, headers=None):
        self._url = url
        self._body = body
        self.headers = headers or {}

    def geturl(self) -> str:
        return self._url

    def read(self, n: int = -1) -> bytes:
        return self._body[:n] if n >= 0 else self._body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class FetcherTests(unittest.TestCase):
    def test_valid_openfda_url_passes(self) -> None:
        url = "https://api.fda.gov/device/recall.json?limit=5"
        self.assertEqual(
            validate_official_api_url(url, dns_resolver=_public_dns),
            url,
        )

    def test_non_allowlisted_host_and_bad_schemes_blocked(self) -> None:
        for bad_url in (
            "http://api.fda.gov/device/recall.json",
            "https://evil.example.com/device/recall.json",
            "https://localhost/device/recall.json",
            "https://127.0.0.1/device/recall.json",
            "https://0x7f000001/device/recall.json",
            "https://2130706433/device/recall.json",
            "https://api.fda.gov:8443/device/recall.json",
            "https://user:pass@api.fda.gov/device/recall.json",
            "file:///etc/passwd",
        ):
            with self.assertRaises(SSRFBlockedError, msg=bad_url):
                validate_official_api_url(bad_url, dns_resolver=_public_dns)

    def test_private_and_imds_dns_blocked(self) -> None:
        url = "https://api.fda.gov/device/510k.json?limit=1"
        with self.assertRaises(SSRFBlockedError):
            validate_official_api_url(url, dns_resolver=_private_dns)
        with self.assertRaises(SSRFBlockedError):
            validate_official_api_url(url, dns_resolver=_metadata_dns)

    def test_redirect_to_disallowed_host_blocked(self) -> None:
        class _RedirectOpener:
            def open(self, _req, timeout=20):
                return _FakeResponse(
                    "https://169.254.169.254/latest/meta-data/",
                    b"{}",
                )

        fetcher = SafeHttpFetcher(
            dns_resolver=_public_dns,
            opener_factory=lambda: _RedirectOpener(),
        )
        with self.assertRaises(SSRFBlockedError):
            fetcher.get_json("https://api.fda.gov/device/recall.json?limit=1")

    def test_gzip_bomb_ceiling_enforced(self) -> None:
        payload = gzip.compress(b"A" * 5000)
        with self.assertRaises(FetchError):
            _decode_bounded_response(payload, "gzip", max_bytes=1024)

    def test_404_raises_http_not_found_and_redacts_api_key(self) -> None:
        class _NotFoundOpener:
            def open(self, req, timeout=20):
                raise urllib.error.HTTPError(
                    req.full_url,
                    404,
                    "Not Found",
                    hdrs=None,
                    fp=io.BytesIO(b'{"error": {"code": "NOT_FOUND"}}'),
                )

        fetcher = SafeHttpFetcher(
            dns_resolver=_public_dns,
            opener_factory=lambda: _NotFoundOpener(),
            sleep_fn=lambda _s: None,
        )
        secret_url = "https://api.fda.gov/device/recall.json?limit=1&api_key=MY_SECRET_KEY_123"
        with self.assertRaises(HttpNotFoundError) as ctx:
            fetcher.get_json(secret_url)
        self.assertNotIn("MY_SECRET_KEY_123", str(ctx.exception))
        self.assertIn("[REDACTED]", str(ctx.exception))
        self.assertEqual(
            redact_url_secrets(secret_url),
            "https://api.fda.gov/device/recall.json?limit=1&api_key=[REDACTED]",
        )

    def test_successful_json_fetch(self) -> None:
        class _OkOpener:
            def open(self, req, timeout=20):
                return _FakeResponse(
                    req.full_url,
                    json.dumps({"meta": {"results": {"total": 1}}, "results": []}).encode("utf-8"),
                )

        fetcher = SafeHttpFetcher(
            dns_resolver=_public_dns,
            opener_factory=lambda: _OkOpener(),
        )
        data = fetcher.get_json("https://api.fda.gov/drug/enforcement.json?limit=1")
        self.assertEqual(data["meta"]["results"]["total"], 1)


if __name__ == "__main__":
    unittest.main()
