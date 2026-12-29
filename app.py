import json
import logging
import os
from http import HTTPStatus
from socketserver import ThreadingMixIn
from urllib.parse import parse_qs
from wsgiref.simple_server import WSGIServer, make_server

from backend.analytics import build_dashboard_data
from backend.config import ENVIRONMENTS, ROOT
from backend.errors import InbentaAPIError


STATIC_FILES = {
    "/": ("static/index.html", "text/html; charset=utf-8"),
    "/static/alphalogo.png": ("static/alphalogo.png", "image/png"),
    "/static/styles.css": ("static/styles.css", "text/css; charset=utf-8"),
    "/static/app.js": ("static/app.js", "text/javascript; charset=utf-8"),
}


def _response(start_response, status_code, content_type, body, extra_headers=()):
    headers = [
        ("Content-Type", content_type),
        ("Content-Length", str(len(body))),
        ("Cache-Control", "no-store"),
        ("X-Content-Type-Options", "nosniff"),
        *extra_headers,
    ]
    status = f"{status_code} {HTTPStatus(status_code).phrase}"
    start_response(status, headers)
    return [body]


def application(environ, start_response):
    if environ.get("REQUEST_METHOD", "GET").upper() != "GET":
        return _response(
            start_response,
            405,
            "text/plain; charset=utf-8",
            b"Method not allowed",
            [("Allow", "GET")],
        )

    path = environ.get("PATH_INFO", "/")
    if path == "/api/dashboard":
        query = parse_qs(environ.get("QUERY_STRING", ""))
        environment = query.get(
            "env",
            query.get("environment", [",".join(ENVIRONMENTS)]),
        )[0]
        try:
            data = build_dashboard_data(environment)
        except ValueError as exc:
            return _response(
                start_response,
                400,
                "application/json; charset=utf-8",
                json.dumps({"error": str(exc)}).encode("utf-8"),
            )
        except InbentaAPIError as exc:
            return _response(
                start_response,
                502,
                "application/json; charset=utf-8",
                json.dumps({"error": str(exc)}).encode("utf-8"),
            )

        return _response(
            start_response,
            200,
            "application/json; charset=utf-8",
            json.dumps(data).encode("utf-8"),
        )

    static_file = STATIC_FILES.get(path)
    if static_file:
        relative_path, content_type = static_file
        body = (ROOT / relative_path).read_bytes()
        return _response(start_response, 200, content_type, body)

    return _response(
        start_response,
        404,
        "text/plain; charset=utf-8",
        b"Not found",
    )


class ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    server = make_server(
        host,
        port,
        application,
        server_class=ThreadingWSGIServer,
    )
    print(f"GenAI dashboard available at http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping GenAI dashboard.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
