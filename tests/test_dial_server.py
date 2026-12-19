# -*- coding: utf-8 -*-
"""Drive the real bottle application over WSGI."""
import io
from xml.etree import ElementTree

import pytest

from tests.conftest import FakeLoungeSession

DIAL_NS = "{urn:dial-multiscreen-org:schemas:dial}"


class Response(object):
    def __init__(self, status, headers, body):
        self.status = status
        self.status_code = int(status.split()[0])
        self.headers = {key.lower(): value for key, value in headers}
        self.body = body

    def xml(self):
        return ElementTree.fromstring(self.body)


def request(wsgi_app, method, path, body=b"", content_type=None, host="10.0.0.5:8008"):
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "QUERY_STRING": "",
        "SERVER_NAME": "10.0.0.5",
        "SERVER_PORT": "8008",
        "SERVER_PROTOCOL": "HTTP/1.1",
        "HTTP_HOST": host,
        "REMOTE_ADDR": "10.0.0.9",
        "wsgi.input": io.BytesIO(body),
        "wsgi.errors": io.StringIO(),
        "wsgi.url_scheme": "http",
        "CONTENT_LENGTH": str(len(body)),
    }
    if content_type is not None:
        environ["CONTENT_TYPE"] = content_type

    captured = {}

    def start_response(status, headers, exc_info=None):
        captured["status"] = status
        captured["headers"] = headers

    chunks = wsgi_app(environ, start_response)
    payload = b"".join(
        chunk if isinstance(chunk, bytes) else chunk.encode("utf-8") for chunk in chunks)
    return Response(captured["status"], captured["headers"], payload.decode("utf-8"))


@pytest.fixture
def dial():
    from resources.lib.tubecast.dial import app

    youtube = app.youtube_app
    youtube.session = FakeLoungeSession()
    youtube.has_client = False
    youtube.pid = None
    yield app, youtube


def test_device_description_advertises_the_application_url(dial):
    app, _ = dial
    response = request(app, "GET", "/ssdp/device-desc.xml")

    assert response.status_code == 200
    assert response.headers["application-url"] == "http://10.0.0.5:8008/apps"
    assert response.headers["content-type"].startswith("application/xml")
    response.xml()  # must be well formed


def test_app_state_before_and_after_a_client_connects(dial):
    app, youtube = dial

    root = request(app, "GET", "/apps/YouTube").xml()
    assert root.find(DIAL_NS + "state").text == "stopped"

    youtube.has_client = True
    youtube.pid = "run"
    root = request(app, "GET", "/apps/YouTube").xml()
    assert root.find(DIAL_NS + "state").text == "running"
    assert root.find(DIAL_NS + "additionalData").find(DIAL_NS + "screenId").text == "screen-id-123"


def test_launch_registers_the_pairing_code(dial):
    """The end-to-end path that used to silently do nothing."""
    app, youtube = dial

    response = request(app, "POST", "/apps/YouTube",
                       body=b"pairingCode=abc-123&theme=cl",
                       content_type='text/plain;charset="utf-8"')

    assert response.status_code == 201
    assert youtube.session.registered_codes == ["abc-123"]
    assert response.headers["location"] == "http://10.0.0.5:8008/apps/YouTube/run"


def test_relaunch_while_running_returns_200(dial):
    app, youtube = dial
    youtube.has_client = True

    response = request(app, "POST", "/apps/YouTube",
                       body=b"pairingCode=abc-123", content_type="text/plain")
    assert response.status_code == 200


def test_launch_without_a_pairing_code_is_rejected(dial):
    app, youtube = dial

    response = request(app, "POST", "/apps/YouTube", body=b"theme=cl",
                       content_type="text/plain")
    assert response.status_code == 400
    assert youtube.session.registered_codes == []


def test_launch_fails_cleanly_when_there_is_no_lounge_session(dial):
    app, youtube = dial
    youtube.session.established = False

    response = request(app, "POST", "/apps/YouTube",
                       body=b"pairingCode=abc-123", content_type="text/plain")
    assert response.status_code == 503


def test_launch_reports_a_failed_registration(dial):
    app, youtube = dial
    youtube.session.register_result = False

    response = request(app, "POST", "/apps/YouTube",
                       body=b"pairingCode=abc-123", content_type="text/plain")
    assert response.status_code == 503


def test_stop_disconnects(dial):
    app, youtube = dial
    youtube.has_client = True
    youtube.pid = "run"

    response = request(app, "DELETE", "/apps/YouTube/run")
    assert response.status_code == 200
    assert youtube.has_client is False

    # And the state document goes back to "stopped".
    root = request(app, "GET", "/apps/YouTube").xml()
    assert root.find(DIAL_NS + "state").text == "stopped"


def test_stop_by_pid(dial):
    app, youtube = dial
    youtube.has_client = True

    assert request(app, "DELETE", "/apps/YouTube/some-pid").status_code == 200
    assert youtube.has_client is False


def test_cors_preflight(dial):
    app, _ = dial
    response = request(app, "OPTIONS", "/apps/YouTube")
    assert response.status_code == 204
    assert response.headers["access-control-allow-origin"] == "*"
    assert "POST" in response.headers["access-control-allow-methods"]


def test_unknown_app_is_a_404(dial):
    app, _ = dial
    assert request(app, "GET", "/apps/Netflix").status_code == 404
