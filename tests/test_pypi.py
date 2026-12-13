"""Exercise the entire PyPI reader against in-memory HTTPS responses."""

from __future__ import annotations

import hashlib
import io
import json
import unittest
from email.message import Message
from http.client import HTTPException
from unittest.mock import Mock, patch

from wheelaccord import pypi
from wheelaccord.model import Artifact, InputError

PIN = "Demo.Pkg==1.0"
FILENAME = "demo_pkg-1.0.0-cp311-cp311-win_amd64.whl"
OTHER = "demo_pkg-1.0.0-cp312-cp312-manylinux_2_28_aarch64.whl"
CONTENT = b"Metadata-Version: 2.3\nName: demo-pkg\nVersion: 1.0.0\n"
INDEX_URL = "https://pypi.org/simple/demo-pkg/"
INDEX_TYPE = "application/vnd.pypi.simple.v1+json"
ORIGIN = "https://files.pythonhosted.org/packages/ab/cd/1234/"


def wheel(filename=FILENAME, content=CONTENT):
    return {
        "filename": filename,
        "url": ORIGIN + filename,
        "core-metadata": {"sha256": hashlib.sha256(content).hexdigest()},
    }


def index(*files):
    return {"name": "Demo_Pkg", "meta": {"api-version": "1.4"}, "files": files}


class Response(io.BytesIO):
    def __init__(self, body, status=200, content_type="application/octet-stream"):
        super().__init__(body)
        self.status = status
        self.length = len(body)
        self.headers = Message()
        self.headers["Content-Type"] = content_type


class PyPITests(unittest.TestCase):
    def setUp(self):
        self.responses = {}
        self.urls = []
        connection = patch.object(pypi, "HTTPSConnection", side_effect=self.connect)
        self.addCleanup(connection.stop)
        self.https = connection.start()

    def connect(self, host, timeout):
        self.assertGreater(timeout, 0)
        self.assertLessEqual(timeout, 15)
        conn = Mock()

        def request(method, path, headers):
            url = f"https://{host}{path}"
            self.assertEqual(method, "GET")
            if url == INDEX_URL:
                self.assertEqual(headers["Accept"], INDEX_TYPE)
            else:
                self.assertTrue(url.endswith(".whl.metadata"))
            self.urls.append(url)
            conn.getresponse.return_value = self.responses[url]

        conn.request.side_effect = request
        return conn

    def serve(self, data):
        self.responses[INDEX_URL] = Response(json.dumps(data).encode(), content_type=INDEX_TYPE)

    def test_exact_pin_and_one_request_per_metadata_digest(self):
        self.serve(
            index(
                wheel(OTHER),
                {"filename": "demo_pkg-1.0.0.tar.gz"},
                {"filename": FILENAME.replace("1.0.0", "1.0.0rc1")},
                {"filename": FILENAME.replace("1.0.0", "1.0.0+local")},
                {"filename": "demo_pkg-0.5-broken.whl"},
                {"filename": OTHER, "yanked": ""},
                {"filename": FILENAME, "yanked": "wrong ABI"},
                {"filename": OTHER, "yanked": True},
                {**wheel(), "yanked": False},
            )
        )
        self.responses[ORIGIN + FILENAME + ".metadata"] = Response(CONTENT)
        self.assertEqual(
            pypi.fetch_release(PIN),
            [Artifact(f, CONTENT, ORIGIN + f) for f in (FILENAME, OTHER)],
        )
        self.assertEqual(self.urls, [INDEX_URL, ORIGIN + FILENAME + ".metadata"])
        for response in self.responses.values():
            self.assertTrue(response.closed)

    def test_distinct_metadata_and_legacy_digest_key(self):
        legacy = wheel()
        legacy["dist-info-metadata"] = legacy.pop("core-metadata")
        different = CONTENT + b"Provides-Extra: fast\n"
        self.serve(index(wheel(OTHER, different), legacy))
        self.responses[ORIGIN + FILENAME + ".metadata"] = Response(CONTENT)
        self.responses[ORIGIN + OTHER + ".metadata"] = Response(different)
        self.assertEqual(
            pypi.fetch_release(PIN),
            [
                Artifact(FILENAME, CONTENT, ORIGIN + FILENAME),
                Artifact(OTHER, different, ORIGIN + OTHER),
            ],
        )

    def test_legacy_pypi_data_prefix_is_supported(self):
        legacy = wheel()
        legacy["data-dist-info-metadata"] = legacy.pop("core-metadata")
        self.serve(index(legacy))
        self.responses[ORIGIN + FILENAME + ".metadata"] = Response(CONTENT)
        self.assertEqual(pypi.fetch_release(PIN)[0].metadata, CONTENT)

    def test_encoded_epoch_url_is_verified_and_preserved(self):
        filename = FILENAME.replace("1.0.0", "2!1.0")
        url = ORIGIN + filename.replace("!", "%21")
        self.serve(index({**wheel(filename), "url": url}))
        self.responses[url + ".metadata"] = Response(CONTENT)
        self.assertEqual(pypi.fetch_release("demo-pkg==2!1"), [Artifact(filename, CONTENT, url)])

    def test_only_unique_bytes_count_towards_the_release_limit(self):
        data = CONTENT + b"x" * 65536
        self.serve(index(wheel(FILENAME, data), wheel(OTHER, data)))
        self.responses[ORIGIN + FILENAME + ".metadata"] = Response(data)
        with (
            patch.object(pypi, "MAX_METADATA_BYTES", len(data)),
            patch.object(pypi, "_MAX_UNIQUE_BYTES", len(data)),
        ):
            self.assertEqual([a.metadata for a in pypi.fetch_release(PIN)], [data, data])

            self.serve(index(wheel(FILENAME, data), wheel(OTHER)))
            self.responses[ORIGIN + FILENAME + ".metadata"] = Response(data)
            self.responses[ORIGIN + OTHER + ".metadata"] = Response(CONTENT)
            with self.assertRaisesRegex(InputError, "per-release"):
                pypi.fetch_release(PIN)

    def test_invalid_pin_never_starts_network(self):
        for pin in (
            "demo",
            "demo==",
            "demo==1.*",
            "demo~=2",
            "demo>=1",
            "demo===1",
            "demo==invalid",
            "demo==1; os_name",
            "demo[dev]==2",
            "demo/../../==1",
            "-demo==1",
            "demo==1\n",
        ):
            with self.subTest(pin=pin), self.assertRaises(InputError):
                pypi.fetch_release(pin)
        self.https.assert_not_called()

    def test_malformed_or_empty_release_never_produces_partial_results(self):
        for data in (
            [],
            {"files": None},
            {**index(wheel()), "meta": None},
            {**index(wheel()), "meta": {"api-version": "2.0"}},
            {**index(wheel()), "name": "other-project"},
            index(wheel(), None),
            index(wheel(), {}),
            index(wheel(), wheel()),
            index(wheel(), wheel("wrong-1.0-cp311-cp311-win_amd64.whl")),
            index(wheel(), wheel("demo_pkg-1.0-invalid.whl")),
            index(wheel(), wheel("demo_pkg-unparseable-cp311-none-any.whl")),
            index(wheel(), wheel("demo_pkg-" + "9" * 513 + "-cp311-none-any.whl")),
            index(wheel(), {**wheel(OTHER), "yanked": 1}),
            index({**wheel(), "yanked": True}),
            index({"filename": "demo_pkg-1.tar.gz"}),
            index(wheel(FILENAME.replace("1.0.0", "2.0"))),
        ):
            with self.subTest(data=data), self.assertRaises(InputError):
                self.serve(data)
                pypi.fetch_release(PIN)
        self.assertEqual(set(self.urls), {INDEX_URL})

    def test_unverifiable_metadata_is_never_replaced_by_a_wheel_download(self):
        for value in (
            None,
            True,
            False,
            {},
            {"sha256": 3},
            {"sha256": "x" * 64},
            {"md5": "f" * 32},
        ):
            with self.subTest(value=value), self.assertRaisesRegex(InputError, "SHA-256"):
                self.serve(
                    index(
                        wheel(),
                        {
                            **wheel(OTHER),
                            "core-metadata": value,
                            "dist-info-metadata": wheel()["core-metadata"],
                            "hashes": wheel()["core-metadata"],
                        },
                    )
                )
                pypi.fetch_release(PIN)
        self.assertEqual(set(self.urls), {INDEX_URL})

    def test_rejects_invalid_links_even_for_reused_hashes(self):
        for url in (
            None,
            ORIGIN + FILENAME,
            "http://files.pythonhosted.org/packages/" + OTHER,
            "https://files.pythonhosted.org.example.org/packages/" + OTHER,
            "https://files.pythonhosted.org@example.org/packages/" + OTHER,
            ORIGIN + "../" + OTHER,
            ORIGIN + "%2e%2e/" + OTHER,
            ORIGIN + OTHER + "?a",
            ORIGIN + OTHER + "#b",
            ORIGIN + "\r\n" + OTHER,
            ORIGIN + "%2f" + OTHER,
        ):
            with self.subTest(url=url), self.assertRaisesRegex(InputError, "URL"):
                self.serve(index(wheel(), {**wheel(OTHER), "url": url}))
                pypi.fetch_release(PIN)
        self.assertEqual(set(self.urls), {INDEX_URL})

    def test_corrupt_sidecar_cancels_release(self):
        self.serve(index(wheel(), wheel(OTHER, b"different")))
        for name in (FILENAME, OTHER):
            self.responses[ORIGIN + name + ".metadata"] = Response(CONTENT)
        with self.assertRaisesRegex(InputError, "SHA-256"):
            pypi.fetch_release(PIN)

    def test_non_json_truncated_and_bad_status_responses(self):
        truncated = Response(b"{}", content_type=INDEX_TYPE)
        truncated.length = 5
        for response, reason in (
            (Response(b"{}", status=301), "HTTP 301"),
            (Response(b"{}", status=429), "HTTP 429"),
            (Response(b"{}", content_type="text/html"), "Expected"),
            (Response(b"{", content_type=INDEX_TYPE), "Invalid"),
            (Response(b"\xff", content_type=INDEX_TYPE), "Invalid"),
            (truncated, "Truncated"),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(InputError, reason):
                self.responses[INDEX_URL] = response
                pypi.fetch_release(PIN)
        self.assertEqual(self.urls, [INDEX_URL] * 6)

    def test_sidecar_redirect_rejected(self):
        self.serve(index(wheel()))
        redirect = Response(b"", status=302)
        redirect.headers["Location"] = "https://example.org/redirect"
        self.responses[ORIGIN + FILENAME + ".metadata"] = redirect
        with self.assertRaisesRegex(InputError, "HTTP 302"):
            pypi.fetch_release(PIN)
        self.assertEqual(len(self.urls), 2)

    def test_network_errors_are_actionable_and_connections_close(self):
        for error in (HTTPException("bad response"), TimeoutError("timeout")):
            with self.subTest(error=error):
                connection = Mock()
                connection.request.side_effect = error
                self.https.side_effect = [connection]
                with self.assertRaisesRegex(InputError, str(error)):
                    pypi.fetch_release(PIN)
                connection.close.assert_called_once()

    def test_deadline_checked_while_streaming(self):
        self.serve(index(wheel()))
        with patch.object(pypi, "monotonic", side_effect=[0, 1, 2, 500]):
            with self.assertRaisesRegex(InputError, "timed out"):
                pypi.fetch_release(PIN)
        self.assertTrue(self.responses[INDEX_URL].closed)

    def test_response_and_release_limits(self):
        for bound in ("_MAX_INDEX_BYTES", "MAX_METADATA_BYTES", "_MAX_UNIQUE_BYTES", "MAX_WHEELS"):
            with self.subTest(bound=bound), patch.object(pypi, bound, 1):
                self.serve(index(wheel(), wheel(OTHER)))
                self.responses[ORIGIN + FILENAME + ".metadata"] = Response(CONTENT)
                with self.assertRaisesRegex(InputError, "exceeds"):
                    pypi.fetch_release(PIN)
