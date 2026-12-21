# -*- coding: utf-8 -*-
"""The YouTube DIAL application and the glue between lounge and Kodi."""

import base64
import os
import threading

from bottle import request, response

import xbmc

from urllib.parse import parse_qs

from resources.lib.kodi import kodilogging
from resources.lib.kodi.utils import get_device_id, get_setting_as_bool
from resources.lib.tubecast.kodicast import Kodicast
from resources.lib.tubecast.youtube import kodibrigde, templates
from resources.lib.tubecast.youtube.lounge import LoungeSession
from resources.lib.tubecast.youtube.player import (CastPlayer, STATUS_LOADING,
                                                   STATUS_STOPPED)
from resources.lib.tubecast.youtube.volume import VolumeMonitor

logger = kodilogging.get_logger("youtube")
monitor = xbmc.Monitor()

SCREEN_APP = "kodi-tubecast"

# How long the DIAL launch request may wait for the lounge session to come up.
LAUNCH_TIMEOUT = 20


def generate_cpn():  # type: () -> str
    """A "client playback nonce"; the phone expects one per playback."""
    return base64.urlsafe_b64encode(os.urandom(12)).decode("ascii")[:16]


def parse_launch_body(body, content_type, forms):
    # type: (bytes, str, Any) -> dict
    """Decode the body of a DIAL launch request.

    The DIAL specification says the launch body is sent as
    ``text/plain;charset="utf-8"`` holding a query string.  Older YouTube
    clients used ``application/x-www-form-urlencoded`` instead.

    This used to be read with bottle's ``request.forms``, which only parses
    form encoded bodies: a ``text/plain`` launch -- what current YouTube
    clients send -- produced an empty mapping, so no pairing code was ever
    registered and the phone sat on "Connecting" forever.  Both encodings are
    accepted here, and the content type is not trusted.
    """
    data = {}

    if body:
        if isinstance(body, bytes):
            body = body.decode("utf-8", "replace")

        for key, values in parse_qs(body, keep_blank_values=True).items():
            if values:
                data[key] = values[0]

    if not data and forms is not None:
        # Fall back to whatever bottle managed to parse.
        try:
            data = {key: forms.get(key) for key in forms.keys()}
        except Exception:
            logger.debug("could not read the parsed form body", exc_info=True)

    return data


class CastState(object):
    """The playlist the phone wants us to play."""

    def __init__(self):
        self.ctt = None  # type: Optional[str]
        self.playlist_id = None  # type: Optional[str]
        self.playlist = None  # type: Optional[List[str]]
        self.playlist_index = None  # type: Optional[int]
        self.cpn = generate_cpn()

    @property
    def video_id(self):  # type: () -> Optional[str]
        if not self.has_playlist:
            return None

        return self.playlist[self.playlist_index]

    @property
    def has_playlist(self):  # type: () -> bool
        return bool(self.playlist)

    def handle_set_playlist(self, data):
        if "ctt" in data:
            self.ctt = data["ctt"]

        self.playlist_id = data.get("listId")
        self.playlist = [v for v in (data.get("videoIds") or "").split(",") if v]

        try:
            index = int(data.get("currentIndex") or 0)
        except (TypeError, ValueError):
            index = 0

        # The phone occasionally sends an index past the end of the list it
        # sent with it; an unclamped value makes video_id raise for the rest
        # of the session.
        self.playlist_index = max(0, min(index, len(self.playlist) - 1)) if self.playlist else None
        self.cpn = generate_cpn()

    def handle_update_playlist(self, data):
        video_ids = data.get("videoIds")
        if not video_ids:
            self.playlist = None
            self.playlist_index = None
            return

        self.playlist = video_ids.split(",")
        if self.playlist_index is not None and self.playlist_index >= len(self.playlist):
            self.playlist_index = len(self.playlist) - 1

    def _change_playlist_index(self, change):  # type: (int) -> bool
        if not self.has_playlist:
            return False

        next_index = self.playlist_index + change
        if not 0 <= next_index < len(self.playlist):
            return False

        self.playlist_index = next_index
        self.cpn = generate_cpn()
        return True

    def playlist_next(self):  # type: () -> bool
        return self._change_playlist_index(1)

    def playlist_prev(self):  # type: () -> bool
        return self._change_playlist_index(-1)

    @property
    def has_next(self):  # type: () -> bool
        return self.has_playlist and self.playlist_index + 1 < len(self.playlist)

    @property
    def has_previous(self):  # type: () -> bool
        return self.has_playlist and self.playlist_index > 0

    def create_state_data(self):  # type: () -> dict
        if not self.has_playlist:
            return {}

        data = {"videoId": self.video_id,
                "listId": self.playlist_id or "",
                "currentIndex": str(self.playlist_index)}
        if self.ctt:
            data["ctt"] = self.ctt
        return data


class YoutubeCastV1(object):
    """The ``YouTube`` DIAL app, backed by a long lived lounge session."""

    def __init__(self, dial=None):
        self.screen_name = get_device_id()
        self.screen_app = SCREEN_APP
        # A device id that is stable across restarts, and -- unlike the
        # hardcoded one this addon used to ship -- unique per installation.
        self.device_id = Kodicast.uuid or self.screen_name

        self.state = CastState()
        self.player = None  # type: Optional[CastPlayer]
        self.volume_monitor = None  # type: Optional[VolumeMonitor]

        self.has_client = False
        self.connected_client = None
        self.pid = None  # type: Optional[str]

        self.session = LoungeSession(
            device_id=self.device_id,
            screen_name=self.screen_name,
            screen_app=self.screen_app,
            on_command=self.handle_cmd,
            should_stop=self._should_stop,
        )

        self._lock = threading.Lock()

        if dial is not None:
            self._setup_routes(dial)

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------

    @staticmethod
    def _should_stop():  # type: () -> bool
        return monitor.abortRequested()

    def start(self):  # type: () -> None
        logger.info("starting the youtube cast app as %r", self.screen_name)
        self.player = CastPlayer(cast=self)
        self.volume_monitor = VolumeMonitor(self)
        self.session.start()

    def stop(self):  # type: () -> None
        logger.info("stopping the youtube cast app")
        if self.has_client:
            # Best effort only: Kodi gives us little time to shut down, so do
            # not retry this one.
            self.session.send("loungeScreenDisconnected", retries=1)

        self.session.stop()
        self.has_client = False
        self.connected_client = None
        self.player = None
        self.volume_monitor = None

    @property
    def screen_id(self):  # type: () -> Optional[str]
        return self.session.screen_id

    # ------------------------------------------------------------------
    # DIAL
    # ------------------------------------------------------------------

    def _setup_routes(self, dial):
        dial.route('/apps/YouTube', 'GET', self._state_listener)
        dial.route('/apps/YouTube', 'POST', self._register_listener)
        dial.route('/apps/YouTube', 'OPTIONS', self._options)
        dial.route('/apps/YouTube/run', 'DELETE', self._remove_listener)
        dial.route('/apps/YouTube/run', 'OPTIONS', self._options)
        # The launch response points the client at /apps/YouTube/<pid>.
        dial.route('/apps/YouTube/<pid>', 'DELETE', self._remove_listener)
        dial.route('/apps/YouTube/<pid>', 'OPTIONS', self._options)

    @staticmethod
    def _cors_headers():
        response.set_header('Access-Control-Allow-Origin', '*')
        response.set_header('Access-Control-Allow-Methods', 'GET, POST, DELETE, OPTIONS')
        response.set_header('Access-Control-Allow-Headers', 'Content-Type')
        response.set_header('Access-Control-Expose-Headers', 'Location')

    def _options(self, pid=None):
        self._cors_headers()
        response.status = 204
        return ""

    def _state_listener(self):
        self._cors_headers()
        response.set_header('Content-Type', 'application/xml; charset=utf-8')
        response.set_header('Cache-control', 'no-cache, must-revalidate, no-store')

        state = "running" if self.has_client else "stopped"
        logger.info("DIAL app state requested: %s", state)
        return templates.app_description(
            state,
            pid=self.pid if self.has_client else None,
            screen_id=self.screen_id,
            device_id=self.device_id,
        )

    def _register_listener(self, pid=None):
        """Handle the DIAL launch request sent when the phone taps "Cast"."""
        self._cors_headers()

        was_running = self.has_client
        body = request.body.read() if request.body is not None else b""
        data = parse_launch_body(body, request.get_header('Content-Type'), request.forms)
        pairing_code = data.get("pairingCode")

        logger.info("DIAL launch requested (fields: %s)", sorted(data))

        if not pairing_code:
            # Nothing we can do with this launch, but answering with an error
            # makes the phone give up immediately rather than retry.
            logger.warning("DIAL launch did not carry a pairing code; body=%r", body[:200])
            response.status = 400
            return ""

        if not self.session.established:
            logger.info("waiting for the lounge session before pairing")
            # Do not sit out a reconnect back-off while the phone waits.
            self.session.request_reconnect()

        if not self.session.wait_until_established(LAUNCH_TIMEOUT):
            logger.error("no lounge session after %ss, cannot pair", LAUNCH_TIMEOUT)
            response.status = 503
            return ""

        if not self.session.register_pairing_code(pairing_code):
            response.status = 503
            return ""

        self.pid = self.pid or "run"
        response.set_header(
            'LOCATION',
            'http://{}/apps/YouTube/{}'.format(request.get_header('host'), self.pid))
        response.status = 200 if was_running else 201
        return ""

    def _remove_listener(self, pid=None):
        self._cors_headers()
        logger.info("DIAL stop requested")
        self._disconnect()
        response.status = 200
        return ""

    def _disconnect(self):
        if self._is_playing():
            self.player.stop()

        self.has_client = False
        self.connected_client = None
        self.pid = None
        self.state = CastState()

    # ------------------------------------------------------------------
    # pairing
    # ------------------------------------------------------------------

    def pair(self):  # type: () -> Optional[str]
        """Manual pairing: start a session and return a code to type in."""
        self.start()
        if not self.session.wait_until_established(LAUNCH_TIMEOUT):
            logger.error("could not establish a lounge session for manual pairing")
            return None

        return self.session.request_pairing_code()

    # ------------------------------------------------------------------
    # commands coming from the phone
    # ------------------------------------------------------------------

    def handle_cmd(self, cmd):  # type: (Command) -> None
        debug_cmds = get_setting_as_bool('debug-cmd')
        if debug_cmds:
            logger.debug("CMD: %s", cmd)

        _, name, data = cmd
        handler = getattr(self, "_cmd_" + name, None)
        if handler is None:
            if debug_cmds:
                logger.debug("unhandled command: %r", name)
            return

        handler(data)

    def _cmd_remoteConnected(self, data):
        logger.info("remote connected: %s", data.get("name") if data else data)
        self.has_client = True
        self.pid = self.pid or "run"

        # This is Kodi, not the YouTube app: never autoplay the next video on
        # our own.
        self.session.send("onAutoplayModeChanged", {"autoplayMode": "DISABLED"})

        if data and self.connected_client != data:
            self.connected_client = data
            kodibrigde.remote_connected(data.get("name", ""))

    def _cmd_remoteDisconnected(self, data):
        logger.info("remote disconnected: %s", data.get("name") if data else data)
        name = data.get("name", "") if data else ""
        self._disconnect()
        kodibrigde.remote_disconnected(name)

    def _cmd_setAutoplayMode(self, data):
        # Kodi decides what to play next, not YouTube.
        self.session.send("onAutoplayModeChanged", {"autoplayMode": "DISABLED"})

    def _cmd_loungeStatus(self, data):
        logger.debug("lounge status: %s", data)

    def _cmd_getNowPlaying(self, data):
        self.report_now_playing()

    def _cmd_getVolume(self, data):
        self.report_volume(kodibrigde.get_kodi_volume())

    def _cmd_getSubtitlesTrack(self, data):
        self.session.send("onSubtitlesTrackChanged",
                          {"videoId": self.state.video_id or ""})

    def _cmd_setPlaylist(self, data):
        logger.info("setPlaylist: %s videos", len((data.get("videoIds") or "").split(",")))
        self.state.handle_set_playlist(data)
        if not self.state.has_playlist or self.player is None:
            return

        play_url = kodibrigde.get_youtube_plugin_path(
            self.state.video_id, seek=data.get("currentTime", 0))
        self.player.play_from_youtube(play_url)

    def _cmd_updatePlaylist(self, data):
        logger.debug("updatePlaylist: %s", data)
        self.state.handle_update_playlist(data)
        if not self.state.has_playlist and self._is_playing():
            self.player.stop()

    def _cmd_next(self, data):
        if self.state.playlist_next():
            self._play_current()

    def _cmd_previous(self, data):
        if self.state.playlist_prev():
            self._play_current()

    def _cmd_pause(self, data):
        if self.player is not None and self.player.playing:
            self.player.pause()

    def _cmd_play(self, data):
        if self.player is None:
            return

        is_playing = self.player.isPlaying()
        if is_playing and not self.player.playing:
            self.player.pause()  # toggles back to playing
        elif not is_playing and self.state.has_playlist:
            self._play_current()

    def _cmd_stopVideo(self, data):
        if self._is_playing():
            self.player.stop()

    def _cmd_seekTo(self, data):
        try:
            new_time = round(float(data["newTime"]))
        except (KeyError, TypeError, ValueError):
            logger.warning("ignoring malformed seekTo: %s", data)
            return

        if self._is_playing():
            self.report_state_change(STATUS_LOADING, new_time, self.player.getTotalTime())
            self.player.seekTime(new_time)

    def _cmd_setVolume(self, data):
        try:
            new_volume = int(float(data["volume"]))
        except (KeyError, TypeError, ValueError):
            logger.warning("ignoring malformed setVolume: %s", data)
            return

        if new_volume != kodibrigde.get_kodi_volume():
            kodibrigde.set_kodi_volume(new_volume)

        self.report_volume(new_volume)

    def _is_playing(self):  # type: () -> bool
        return self.player is not None and self.player.isPlaying()

    def _play_current(self):
        if self.player is None or not self.state.has_playlist:
            return

        self.player.play_from_youtube(
            kodibrigde.get_youtube_plugin_path(self.state.video_id))

    # ------------------------------------------------------------------
    # state reported back to the phone
    # ------------------------------------------------------------------

    def _playback_payload(self):  # type: () -> dict
        current_time = 0
        duration = 0
        if self.player is not None and self.player.isPlaying():
            try:
                current_time = int(self.player.getTime())
                duration = int(self.player.getTotalTime())
            except Exception:
                logger.debug("could not read the playback position", exc_info=True)

        return {"currentTime": str(current_time),
                "duration": str(duration),
                "loadedTime": str(duration),
                "seekableStartTime": "0",
                "seekableEndTime": str(duration),
                "cpn": self.state.cpn}

    def report_now_playing(self):
        data = self.state.create_state_data()
        data.update(self._playback_payload())
        status = self.player.status_code if self.player is not None else STATUS_STOPPED
        data["state"] = str(status)
        logger.debug("reporting nowPlaying (state %s)", status)
        self.session.send("nowPlaying", data)
        self.report_has_previous_next()

    def report_has_previous_next(self):
        self.session.send("onHasPreviousNextChanged",
                          {"hasPrevious": "true" if self.state.has_previous else "false",
                           "hasNext": "true" if self.state.has_next else "false"})

    def report_playback_stopped(self):
        self.report_state_change(STATUS_STOPPED, 0, 0)

    def report_playback_ended(self):
        self.report_state_change(STATUS_STOPPED, 0, 0)
        if self.state.playlist_next():
            self._play_current()
        else:
            self.report_now_playing()

    def report_volume(self, volume):  # type: (int) -> None
        self.session.send("onVolumeChanged",
                          {"volume": str(volume), "muted": "false"})

    def report_state_change(self, status_code, current_time, duration):
        # type: (int, int, int) -> None
        payload = {"currentTime": str(int(current_time)),
                   "duration": str(int(duration)),
                   "loadedTime": str(int(duration)),
                   "seekableStartTime": "0",
                   "seekableEndTime": str(int(duration)),
                   "state": str(status_code),
                   "cpn": self.state.cpn}
        self.session.send("onStateChange", payload)
