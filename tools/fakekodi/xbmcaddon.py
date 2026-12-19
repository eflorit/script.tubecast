"""Settings come from the environment: TUBECAST_<SETTING_IN_CAPS>."""
import os

DEFAULTS = {
    "enable-ssdp": "true",
    "verify-ssl": "true",
    "kodi-advertise": "Kodi-TV",
    "playback-addon": "Youtube",
    "debug-ssdp": "true",
    "debug-cmd": "true",
    "debug-http": "true",
}

INFO = {
    "id": "script.tubecast",
    "name": "TubeCast",
    "icon": "",
    "version": "standalone",
    # Screen credentials are persisted here, as they would be in Kodi's
    # userdata directory.
    "profile": os.path.join(os.path.expanduser("~"), ".tubecast-standalone"),
}


class Addon(object):
    def getAddonInfo(self, key):
        return INFO.get(key, "")

    def getLocalizedString(self, string_id):
        return "<string %s>" % string_id

    def getSetting(self, key):
        env_key = "TUBECAST_" + key.replace("-", "_").upper()
        return os.environ.get(env_key, DEFAULTS.get(key, ""))

    def setSetting(self, key, value):
        pass

    def openSettings(self):
        pass
