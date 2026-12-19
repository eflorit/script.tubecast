# -*- coding: utf-8 -*-
"""Tests for the DIAL documents and the launch request handling."""
from xml.etree import ElementTree

from resources.lib.tubecast.youtube import templates
from resources.lib.tubecast.youtube.app import parse_launch_body

DIAL_NS = "{urn:dial-multiscreen-org:schemas:dial}"
UPNP_NS = "{urn:schemas-upnp-org:device-1-0}"


# --------------------------------------------------------------------------
# launch body parsing
# --------------------------------------------------------------------------

def test_launch_body_text_plain():
    """DIAL sends the launch body as text/plain, not as a form.

    Reading it with bottle's request.forms (which only handles form encoded
    bodies) yielded nothing, so no pairing code was registered and the phone
    waited on "Connecting" forever.
    """
    body = b'pairingCode=abc-123&theme=cl'
    data = parse_launch_body(body, 'text/plain;charset="utf-8"', None)
    assert data == {"pairingCode": "abc-123", "theme": "cl"}


def test_launch_body_form_encoded():
    body = b'pairingCode=abc-123&theme=cl'
    data = parse_launch_body(body, 'application/x-www-form-urlencoded', None)
    assert data["pairingCode"] == "abc-123"


def test_launch_body_percent_encoded():
    body = b'pairingCode=a%2Bb%3Dc&theme=cl'
    assert parse_launch_body(body, 'text/plain', None)["pairingCode"] == "a+b=c"


def test_launch_body_unknown_content_type_is_still_parsed():
    body = b'pairingCode=abc-123'
    assert parse_launch_body(body, 'application/octet-stream', None)["pairingCode"] == "abc-123"


def test_launch_body_empty():
    assert parse_launch_body(b'', 'text/plain', None) == {}


def test_launch_body_falls_back_to_parsed_forms():
    class Forms(dict):
        pass

    forms = Forms(pairingCode="from-forms")
    assert parse_launch_body(b'', 'text/plain', forms)["pairingCode"] == "from-forms"


# --------------------------------------------------------------------------
# XML documents
# --------------------------------------------------------------------------

def test_device_description_uses_the_dial_device_type():
    xml = templates.device_description("http://10.0.0.5:8008", "Kodi (living room)", "uuid-1")
    root = ElementTree.fromstring(xml)

    device = root.find(UPNP_NS + "device")
    # The old document said "urn:schemas-upnp-org:device:dail:1": wrong
    # namespace and a typo.
    assert device.find(UPNP_NS + "deviceType").text == "urn:dial-multiscreen-org:device:dial:1"
    assert device.find(UPNP_NS + "friendlyName").text == "Kodi (living room)"
    assert device.find(UPNP_NS + "UDN").text == "uuid:uuid-1"

    service = device.find(UPNP_NS + "serviceList").find(UPNP_NS + "service")
    assert service.find(UPNP_NS + "serviceType").text == "urn:dial-multiscreen-org:service:dial:1"


def test_device_description_escapes_the_friendly_name():
    xml = templates.device_description("http://h", 'Kodi & "friends" <lounge>', "uuid-1")
    root = ElementTree.fromstring(xml)
    name = root.find(UPNP_NS + "device").find(UPNP_NS + "friendlyName").text
    assert name == 'Kodi & "friends" <lounge>'


def test_app_description_stopped():
    root = ElementTree.fromstring(templates.app_description("stopped", screen_id="sid"))
    assert root.find(DIAL_NS + "name").text == "YouTube"
    assert root.find(DIAL_NS + "state").text == "stopped"
    assert root.find(DIAL_NS + "link") is None


def test_app_description_running_exposes_the_screen_id():
    xml = templates.app_description("running", pid="run", screen_id="sid", device_id="did")
    root = ElementTree.fromstring(xml)

    assert root.find(DIAL_NS + "state").text == "running"
    assert root.find(DIAL_NS + "link").attrib == {"rel": "run", "href": "run"}

    additional = root.find(DIAL_NS + "additionalData")
    assert additional is not None
    assert additional.find(DIAL_NS + "screenId").text == "sid"
    assert additional.find(DIAL_NS + "deviceId").text == "did"


def test_app_description_without_a_screen_id_has_no_additional_data():
    root = ElementTree.fromstring(templates.app_description("stopped"))
    assert root.find(DIAL_NS + "additionalData") is None
