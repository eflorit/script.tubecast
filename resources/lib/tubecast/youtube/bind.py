# -*- coding: utf-8 -*-
"""Parameter handling for YouTube's lounge "browser channel" (bind) protocol.

The lounge API is an undocumented variant of Google's old BrowserChannel
protocol.  Every request carries a fairly large set of query parameters and a
few of them *must* be maintained correctly across the lifetime of a session:

``RID``
    Request id.  It starts at a random value and has to be incremented for
    every request that sends data.  The server uses it to de-duplicate
    requests, so reusing a single value (as older versions of this addon did)
    makes the server silently drop everything after the first message.

``AID``
    Id of the last command received from the server.  It is echoed back so the
    server knows which commands we have already seen and which ones it has to
    replay.  A fresh session reports ``3`` before anything has been received,
    which is why the id of the last *handled* command is tracked separately:
    the first bind response carries commands 0-3 and they must not be mistaken
    for replays.

``SID`` / ``gsessionid``
    Session identifiers handed out by the server in the ``c`` and ``S``
    commands of the initial bind response.

``zx``
    Cache buster, regenerated for every single request.

``screenIdSecret``
    Since December 2026 the lounge service hands out a secret together with
    the screen id and rejects any bind that does not present it with
    ``403 Invalid or missing screen id secret``.
"""

import json
import random
import uuid

# Capabilities advertised by current receivers.  An empty string (what this
# addon used to send) makes the lounge server treat us as a legacy screen.
CAPABILITIES = "dsp,mic,dpa,ntb"

# Theme of the YouTube client.  "cl" is the regular YouTube app, "m" is
# YouTube Music.
THEME_YOUTUBE = "cl"
THEME_YOUTUBE_MUSIC = "m"

RID_MIN = 41000
RID_MAX = 49999

# The server replays commands starting from this id on a fresh session.
INITIAL_AID = 3


def default_device_info():  # type: () -> dict
    """The ``deviceInfo`` blob current receivers announce themselves with."""
    return {
        "brand": "Generic",
        "model": "SmartTV",
        "year": 0,
        "os": "Windows",
        "osVersion": "10.0",
        "chipset": "",
        "clientName": "TVHTML5",
        "dialAdditionalDataSupportLevel": "unsupported",
        "mdxDialServerType": "MDX_DIAL_SERVER_TYPE_UNKNOWN",
    }


def generate_zx():  # type: () -> str
    return uuid.uuid4().hex[:12]


class BindParams(object):
    """Mutable container for the bind query parameters of one lounge session."""

    def __init__(self, device_id, screen_name, screen_app,
                 theme=THEME_YOUTUBE, device_info=None):
        # type: (str, str, str, str, dict) -> None
        self.device_id = device_id
        self.screen_name = screen_name
        self.screen_app = screen_app
        self.theme = theme
        self.device_info = device_info if device_info is not None else default_device_info()

        self.lounge_id_token = None  # type: Optional[str]
        self.screen_id_secret = None  # type: Optional[str]
        self.sid = None  # type: Optional[str]
        self.gsessionid = None  # type: Optional[str]
        self.rid = 0
        # Id of the last command actually handled; -1 means "nothing yet".
        self.last_received = -1
        # Offset of the next outgoing message.
        self.ofs = 0

        self.reset()

    def reset(self):  # type: () -> None
        """Forget everything that belongs to a single session.

        Called before (re-)establishing a session, e.g. after the lounge token
        expired.
        """
        self.lounge_id_token = None
        self.sid = None
        self.gsessionid = None
        self.rid = random.randint(RID_MIN, RID_MAX)
        self.last_received = -1
        self.ofs = 0

    @property
    def established(self):  # type: () -> bool
        return bool(self.sid and self.gsessionid)

    @property
    def aid(self):  # type: () -> int
        """The value to report to the server."""
        return max(INITIAL_AID, self.last_received)

    def note_received_aid(self, aid):  # type: (int) -> None
        """Remember the highest command id received from the server."""
        if aid > self.last_received:
            self.last_received = aid

    def seen(self, code):  # type: (int) -> bool
        """Whether a command id has already been handled.

        The server replays commands after a reconnect, so this guards against
        running them twice.
        """
        return code <= self.last_received

    def next_rid(self):  # type: () -> int
        """Consume the current request id and move to the next one."""
        rid = self.rid
        self.rid += 1
        return rid

    def next_ofs(self):  # type: () -> int
        self.ofs += 1
        return self.ofs

    def _common(self):  # type: () -> dict
        params = {
            "device": "LOUNGE_SCREEN",
            "id": self.device_id,
            "obfuscatedGaiaId": "",
            "name": self.screen_name,
            "app": self.screen_app,
            "theme": self.theme,
            "capabilities": CAPABILITIES,
            "cst": "m",
            "mdxVersion": "2",
            "loungeIdToken": self.lounge_id_token or "",
            "VER": "8",
            "v": "2",
            "zx": generate_zx(),
            "t": "1",
        }

        if self.screen_id_secret:
            params["screenIdSecret"] = self.screen_id_secret
            params["enforce_screen_id_secret_validation"] = "true"

        return params

    def _device_info_param(self):  # type: () -> str
        return json.dumps(self.device_info, separators=(",", ":"))

    def init_session(self):  # type: () -> dict
        """Query parameters for the bind request that opens a session."""
        params = self._common()
        params["deviceInfo"] = self._device_info_param()
        params["RID"] = str(self.next_rid())
        params["CVER"] = "1"
        return params

    def send_message(self):  # type: () -> dict
        """Query parameters for a request that sends commands to the server."""
        params = self._common()
        params["deviceInfo"] = self._device_info_param()
        params["SID"] = self.sid or ""
        params["gsessionid"] = self.gsessionid or ""
        params["RID"] = str(self.next_rid())
        params["AID"] = str(self.aid)
        return params

    def rpc(self):  # type: () -> dict
        """Query parameters for the long polling request."""
        params = self._common()
        params["RID"] = "rpc"
        params["SID"] = self.sid or ""
        params["gsessionid"] = self.gsessionid or ""
        params["CI"] = "0"
        params["AID"] = str(self.aid)
        params["TYPE"] = "xmlhttp"
        return params
