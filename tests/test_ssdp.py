# -*- coding: utf-8 -*-
"""Which M-SEARCH requests we answer, and with what."""
from resources.lib.tubecast.ssdp import (DIAL_DEVICE_TYPE, DIAL_SERVICE_TYPE,
                                         ROOT_DEVICE, SSDPHandler)


def msearch(search_target, mx=None):
    lines = ["M-SEARCH * HTTP/1.1",
             "HOST: 239.255.255.250:1900",
             'MAN: "ssdp:discover"',
             "ST: {}".format(search_target)]
    if mx is not None:
        lines.append("MX: {}".format(mx))
    return "\r\n".join(lines) + "\r\n\r\n"


def test_dial_service_search_is_answered():
    assert SSDPHandler._search_targets(msearch(DIAL_SERVICE_TYPE)) == (DIAL_SERVICE_TYPE,)


def test_dial_device_search_is_answered():
    assert SSDPHandler._search_targets(msearch(DIAL_DEVICE_TYPE)) == (DIAL_DEVICE_TYPE,)


def test_root_device_search_is_answered():
    assert SSDPHandler._search_targets(msearch(ROOT_DEVICE)) == (ROOT_DEVICE,)


def test_ssdp_all_gets_one_answer_per_target():
    """"ssdp:all" was advertised as supported but never actually answered."""
    targets = SSDPHandler._search_targets(msearch("ssdp:all"))
    assert targets == (DIAL_SERVICE_TYPE, DIAL_DEVICE_TYPE, ROOT_DEVICE)


def test_unrelated_searches_are_ignored():
    assert SSDPHandler._search_targets(msearch("urn:schemas-upnp-org:device:MediaRenderer:1")) == ()


def test_lowercase_header_names_are_accepted():
    message = msearch(DIAL_SERVICE_TYPE).replace("ST:", "st:")
    assert SSDPHandler._search_targets(message) == (DIAL_SERVICE_TYPE,)


def test_extra_whitespace_is_tolerated():
    message = msearch(DIAL_SERVICE_TYPE).replace(
        "ST: {}".format(DIAL_SERVICE_TYPE), "ST:   {}  ".format(DIAL_SERVICE_TYPE))
    assert SSDPHandler._search_targets(message) == (DIAL_SERVICE_TYPE,)


def test_a_search_without_a_target_is_ignored():
    assert SSDPHandler._search_targets("M-SEARCH * HTTP/1.1\r\n\r\n") == ()


def test_the_response_template_is_a_valid_usn():
    rendered = SSDPHandler.header.format(
        ip="10.0.0.5", port=8008, uuid="uuid-1",
        st=DIAL_SERVICE_TYPE, date="Fri, 19 Dec 2025 00:00:00 GMT")

    # UPnP requires "uuid:<udn>::<st>" for a service response; the addon used
    # to send a bare "uuid:<udn>".
    assert "USN: uuid:uuid-1::{}\r\n".format(DIAL_SERVICE_TYPE) in rendered
    assert "ST: {}\r\n".format(DIAL_SERVICE_TYPE) in rendered
    assert "LOCATION: http://10.0.0.5:8008/ssdp/device-desc.xml\r\n" in rendered
    assert rendered.startswith("HTTP/1.1 200 OK\r\n")
    assert rendered.endswith("\r\n\r\n")
