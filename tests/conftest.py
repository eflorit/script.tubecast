import os.path
import sys

import pytest


def pytest_configure():
    sys.path.insert(0, os.path.abspath("tests/xbmc_mock"))

    import xbmc
    import xbmcaddon

    xbmc.getInfoLabel.side_effect = lambda label: (
        "Kodi (test)" if label == "System.FriendlyName" else "")

    addon = xbmcaddon.Addon()
    addon.getAddonInfo.side_effect = lambda key: {
        "id": "script.tubecast",
        "name": "TubeCast",
        "icon": "icon.png",
    }.get(key, "")
    addon.getLocalizedString.side_effect = lambda string_id: "string-%s" % string_id
    # Every setting is off by default; individual tests override this.
    addon.getSetting.side_effect = lambda key: {
        "kodi-advertise": "Kodi-TV",
        "playback-addon": "Youtube",
    }.get(key, "false")

    # Kodicast.uuid is read when the DIAL app is constructed at import time.
    from resources.lib.tubecast.kodicast import generate_uuid
    generate_uuid()


@pytest.fixture
def youtube_app():
    """A YoutubeCastV1 whose lounge session is replaced by a fake."""
    from resources.lib.tubecast.youtube.app import YoutubeCastV1

    app = YoutubeCastV1()
    app.session = FakeLoungeSession()
    return app


class FakeLoungeSession(object):
    """Records outgoing messages instead of talking to YouTube."""

    def __init__(self, established=True, screen_id="screen-id-123"):
        self.established = established
        self.screen_id = screen_id
        self.sent = []
        self.registered_codes = []
        self.register_result = True
        self.reconnect_requested = False

    def wait_until_established(self, timeout=None):
        return self.established

    def request_reconnect(self):
        self.reconnect_requested = True

    def send(self, name, payload=None, retries=None):
        self.sent.append((name, payload or {}))
        return True

    def register_pairing_code(self, code):
        self.registered_codes.append(code)
        return self.register_result

    def request_pairing_code(self):
        return "123-456-789-012"

    def start(self):
        pass

    def stop(self):
        pass

    def names(self):
        return [name for name, _ in self.sent]

    def payload(self, name):
        for sent_name, payload in self.sent:
            if sent_name == name:
                return payload
        raise AssertionError("%s was never sent (sent: %s)" % (name, self.names()))
