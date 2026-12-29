import io
import logging
import os
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse
from wsgiref.util import setup_testing_defaults

from app import application
from backend.analytics import (
    detect_product,
    detect_topic,
    group_qa_records,
)
from backend.analytics import build_dashboard_data as build_analytics_data
from backend.config import load_env_file
from backend.errors import InbentaAPIError
from backend.inbenta import (
    _request_json,
    fetch_events,
    sign_reporting_request,
)


def call_wsgi(path, method="GET"):
    parsed_url = urlparse(path)
    environ = {}
    setup_testing_defaults(environ)
    environ["REQUEST_METHOD"] = method
    environ["PATH_INFO"] = parsed_url.path
    environ["QUERY_STRING"] = parsed_url.query
    response = {}

    def start_response(status, headers):
        response["status"] = status
        response["headers"] = dict(headers)

    response["body"] = b"".join(application(environ, start_response))
    return response


class ClassificationTests(unittest.TestCase):
    def test_product_detection_is_case_insensitive(self):
        self.assertEqual(detect_product("Can I use DOVATO during pregnancy?"), "Dovato")

    def test_specific_products_match_before_shorter_product_names(self):
        self.assertEqual(detect_product("Triumeq PD expiration date"), "Triumeq PD")
        self.assertEqual(detect_product("What is Tivicay PD storage?"), "Tivicay PD")

    def test_detects_vocabria(self):
        self.assertEqual(detect_product("Tell me about Vocabria"), "Vocabria")

    def test_unknown_product_is_other(self):
        self.assertEqual(detect_product("What is this medicine?"), "Other")

    def test_detects_pregnancy_and_storage_topics(self):
        self.assertEqual(detect_topic("Can this be used during pregnancy?"), "Pregnancy")
        self.assertEqual(detect_topic("What is the storage temperature?"), "Storage & Stability")

    def test_pregnancy_has_priority_over_safety(self):
        self.assertEqual(
            detect_topic("Is Dovato safe during pregnancy?"),
            "Pregnancy",
        )

    def test_unknown_topic_is_other(self):
        self.assertEqual(detect_topic("Tell me about this medicine"), "Other")


class EnvFileTests(unittest.TestCase):
    def test_loads_values_and_preserves_existing_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / ".env"
            env_path.write_text(
                'INBENTA_API_KEY="local-key"\n'
                "INBENTA_SECRET=local-secret\n"
                "INBENTA_SIGNATURE='local-signature';\n",
                encoding="utf-8",
            )
            with patch.dict(os.environ, {"INBENTA_API_KEY": "process-key"}, clear=True):
                load_env_file(env_path)
                self.assertEqual(os.environ["INBENTA_API_KEY"], "process-key")
                self.assertEqual(os.environ["INBENTA_SECRET"], "local-secret")
                self.assertEqual(os.environ["INBENTA_SIGNATURE"], "local-signature")


class SignatureTests(unittest.TestCase):
    def test_signing_matches_inbenta_v1_signature_vector(self):
        url = (
            "https://api-reporting-us.inbenta.io/prod/v1/events/sessions"
            "?env=production,development"
            "&properties=session_id,log_id,date,key,value,source,env,user_question"
            "&offset=0&length=1000"
        )

        headers = sign_reporting_request(
            url, "GET", "test-signature-key", timestamp="1548669124"
        )

        self.assertEqual(
            headers,
            {
                "x-inbenta-signature": (
                    "6891425d07ad8d0e3774c81caccd1289b99c7abb598f0d06e99e511ed6e83c39"
                ),
                "x-inbenta-signature-version": "v1",
                "x-inbenta-timestamp": "1548669124",
            },
        )


class GroupQATests(unittest.TestCase):
    def test_only_genai_answer_events_are_grouped_and_duplicates_removed(self):
        events = [
            {
                "session_id": "s1",
                "log_id": "l1",
                "key": "SEARCH",
                "user_question": "not a GenAI record",
                "value": "search result",
                "env": "development",
            },
            {
                "session_id": "s1",
                "log_id": "l1",
                "key": "GENERATIVE_AI_ANSWER",
                "user_question": "What is Apretude?",
                "value": "An answer",
                "date": "2026-12-21T10:00:00Z",
                "env": "development",
            },
            {
                "session_id": "s1",
                "log_id": "l1",
                "key": "GENERATIVE_AI_ANSWER",
                "user_question": "What is Apretude?",
                "value": "An answer",
                "date": "2026-12-21T10:00:00Z",
                "env": "development",
            },
            {
                "session_id": "s1",
                "log_id": "l2",
                "key": "INVALID_GENERATIVE_AI_ANSWER",
                "user_question": "Is Dovato safe during pregnancy?",
                "value": "Fallback response",
                "date": "2026-12-21T11:00:00Z",
                "env": "development",
            },
        ]

        sessions = group_qa_records(events)

        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0]["session_id"], "s1")
        self.assertEqual(sessions[0]["env"], "development")
        self.assertEqual(len(sessions[0]["queries"]), 2)
        self.assertEqual(
            sessions[0]["queries"][1]["key"], "INVALID_GENERATIVE_AI_ANSWER"
        )
        self.assertEqual(sessions[0]["queries"][0]["product"], "Apretude")
        self.assertEqual(sessions[0]["queries"][1]["product"], "Dovato")
        self.assertEqual(sessions[0]["queries"][1]["topic"], "Pregnancy")

    def test_missing_session_or_log_id_is_reported(self):
        with self.assertRaises(InbentaAPIError):
            group_qa_records(
                [
                    {
                        "key": "GENERATIVE_AI_ANSWER",
                        "session_id": "s1",
                        "user_question": "Question",
                        "value": "Answer",
                    }
                ]
            )


class AnalyticsTests(unittest.TestCase):
    def test_counts_only_deduplicated_genai_queries(self):
        records = [
            {
                "session_id": "s1",
                "log_id": "l1",
                "key": "GENERATIVE_AI_ANSWER",
                "user_question": "Dovato safe during pregnancy?",
                "value": "Answer",
                "env": "development",
            },
            {
                "session_id": "s1",
                "log_id": "l1",
                "key": "GENERATIVE_AI_ANSWER",
                "user_question": "Dovato safe during pregnancy?",
                "value": "Duplicate",
                "env": "development",
            },
            {
                "session_id": "s1",
                "log_id": "l2",
                "key": "INVALID_GENERATIVE_AI_ANSWER",
                "user_question": "DOVATO storage temperature",
                "value": "Fallback",
                "env": "development",
            },
            {
                "session_id": "s1",
                "log_id": "l3",
                "key": "SEARCH",
                "user_question": "Apretude pregnancy",
                "value": "Search event",
                "env": "development",
            },
        ]

        with (
            patch("backend.analytics.get_access_token", return_value="test-token"),
            patch("backend.analytics.fetch_events", return_value=records),
        ):
            data = build_analytics_data("development")

        self.assertEqual(data["total_queries"], 2)
        self.assertEqual(data["product_counts"], {"Dovato": 2})
        self.assertEqual(
            data["topic_counts"],
            {"Pregnancy": 1, "Storage & Stability": 1},
        )


class PaginationTests(unittest.TestCase):
    def test_fetches_all_pages_with_requested_environment_properties_and_offsets(self):
        pages = [
            {
                "results": [{"key": "SEARCH", "session_id": "s1"}],
                "total_count": 3,
                "offset": 0,
                "length": 1,
            },
            {
                "results": [{"key": "GENERATIVE_AI_ANSWER", "session_id": "s2"}],
                "total_count": 3,
                "offset": 1,
                "length": 1,
            },
            {
                "results": [{"key": "START", "session_id": "s3"}],
                "total_count": 3,
                "offset": 2,
                "length": 1,
            },
        ]
        requests = []

        def fake_request(method, url, headers, body, operation):
            requests.append((method, url, headers, body, operation))
            return pages[len(requests) - 1]

        events = fetch_events(
            ("production", "development"),
            "test-token",
            "test-api-key",
            "test-signature-key",
            fake_request,
        )

        self.assertEqual(len(events), 3)
        self.assertEqual(len(requests), 3)
        request_queries = [parse_qs(urlparse(request[1]).query) for request in requests]
        self.assertEqual(
            [(query["env"][0], query["offset"][0]) for query in request_queries],
            [
                ("production,development", "0"),
                ("production,development", "1"),
                ("production,development", "2"),
            ],
        )
        self.assertIn("env=production,development", requests[0][1])
        for request in requests:
            query = parse_qs(urlparse(request[1]).query)
            self.assertEqual(
                query["properties"],
                ["session_id,log_id,date,key,value,source,env,user_question"],
            )
            self.assertEqual(query["length"], ["1000"])
            self.assertEqual(
                request[2].get("properties"),
                None,
            )
            self.assertEqual(request[2]["Authorization"], "Bearer test-token")
            self.assertEqual(request[2]["x-inbenta-key"], "test-api-key")
            self.assertEqual(request[2]["x-inbenta-signature-version"], "v1")
            self.assertEqual(len(request[2]["x-inbenta-signature"]), 64)
            expected_signature = sign_reporting_request(
                request[1],
                "GET",
                "test-signature-key",
                request[2]["x-inbenta-timestamp"],
            )
            self.assertEqual(
                request[2]["x-inbenta-signature"],
                expected_signature["x-inbenta-signature"],
            )

    def test_empty_page_before_total_count_is_an_error(self):
        def fake_request(method, url, headers, body, operation):
            return {"results": [], "total_count": 4, "offset": 0, "length": 1000}

        with self.assertRaises(InbentaAPIError):
            fetch_events(
                ("production",),
                "test-token",
                "test-api-key",
                "test-signature-key",
                fake_request,
            )


class DashboardRouteTests(unittest.TestCase):
    def test_combined_environment_route_returns_http_200(self):
        response_data = {
            "environment": "all",
            "sessions": [],
            "total_sessions": 0,
            "total_queries": 0,
        }
        with patch("app.build_dashboard_data", return_value=response_data) as build:
            response = call_wsgi("/api/dashboard?env=development,production")

        self.assertEqual(response["status"], "200 OK")
        self.assertEqual(
            response["body"],
            b'{"environment": "all", "sessions": [], "total_sessions": 0, "total_queries": 0}',
        )
        build.assert_called_once_with("development,production")

    def test_static_logo_is_available_through_wsgi(self):
        response = call_wsgi("/static/alphalogo.png")

        self.assertEqual(response["status"], "200 OK")
        self.assertEqual(response["headers"]["Content-Type"], "image/png")
        self.assertTrue(response["body"].startswith(b"\x89PNG"))

    def test_non_get_method_is_rejected(self):
        response = call_wsgi("/", method="POST")

        self.assertEqual(response["status"], "405 Method Not Allowed")
        self.assertEqual(response["headers"]["Allow"], "GET")


class ErrorLoggingTests(unittest.TestCase):
    def test_http_error_body_is_logged_without_credentials(self):
        response_body = (
            b'{"error":"unauthorized","secret":"test-secret",'
            b'"accessToken":"test-token"}'
        )
        http_error = HTTPError(
            "https://example.invalid/sessions",
            401,
            "Unauthorized",
            {},
            io.BytesIO(response_body),
        )
        request_headers = {
            "Authorization": "Bearer test-token",
            "x-inbenta-key": "test-key",
            "x-inbenta-signature": "test-signature",
        }
        with (
            patch("backend.inbenta.urlopen", side_effect=http_error),
            patch.dict(
                os.environ,
                {
                    "INBENTA_API_KEY": "test-key",
                    "INBENTA_SECRET": "test-secret",
                    "INBENTA_SIGNATURE": "test-signature-key",
                },
            ),
            self.assertLogs("backend.inbenta", level=logging.ERROR) as captured,
        ):
            with self.assertRaisesRegex(InbentaAPIError, "HTTP 401"):
                _request_json(
                    "GET",
                    "https://example.invalid/sessions",
                    request_headers,
                    None,
                    "sessions",
                )

        log_output = "\n".join(captured.output)
        self.assertIn("unauthorized", log_output)
        for secret in ("test-key", "test-secret", "test-token", "test-signature"):
            self.assertNotIn(secret, log_output)


if __name__ == "__main__":
    unittest.main()
