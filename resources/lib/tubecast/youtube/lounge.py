# -*- coding: utf-8 -*-
"""Client for YouTube's lounge API (the "screen"/receiver side).

This module owns everything that talks to ``www.youtube.com``:

* obtaining a screen id and a lounge token,
* opening a bind session and keeping it alive,
* long polling for commands sent by the phone,
* sending state updates back to the phone,
* pairing (both the DIAL ``pairingCode`` flow and the manual code flow).

It deliberately knows nothing about Kodi or about playback; received commands
are handed to a callback.
"""

import json
import socket
import threading
import time

import requests

from urllib.parse import urlencode

from resources.lib.kodi import kodilogging, store
from resources.lib.kodi.utils import get_setting_as_bool
from resources.lib.tubecast.youtube.bind import BindParams, THEME_YOUTUBE
from resources.lib.tubecast.youtube.utils import CommandParser

logger = kodilogging.get_logger("lounge")

BASE_URL = "https://www.youtube.com"

URL_GENERATE_SCREEN_ID = BASE_URL + "/api/lounge/pairing/generate_screen_id"
# Since December 2026 the lounge service issues a secret alongside the screen
# id and rejects binds that do not present it.  Asking for one is opt-in.
SCREEN_ID_PARAMS = {"enable_screen_id_secret_generation": "true"}
URL_GET_LOUNGE_TOKEN_BATCH = BASE_URL + "/api/lounge/pairing/get_lounge_token_batch"
URL_REGISTER_PAIRING_CODE = BASE_URL + "/api/lounge/pairing/register_pairing_code"
URL_GET_PAIRING_CODE = BASE_URL + "/api/lounge/pairing/get_pairing_code?ctx=pair"
URL_BIND = BASE_URL + "/api/lounge/bc/bind"

# Requests to youtube.com should never hang forever: the long poll gets a
# generous timeout, everything else has to be quick because the DIAL launch
# request of the phone is waiting on it.
REQUEST_TIMEOUT = 10
LONGPOLL_TIMEOUT = (10, 120)

MAX_SEND_RETRIES = 3

# Back-off (in seconds) between attempts to re-establish a broken session.
RECONNECT_DELAYS = (1, 2, 5, 10, 30)

# A long poll that lasted at least this long counts as a working session, so
# re-opening it is routine rather than a failed reconnect.
MIN_HEALTHY_LISTEN = 5

# How long stop() waits for the session thread to wind down.
STOP_JOIN_TIMEOUT = 10


class LoungeError(Exception):
    """Raised when the lounge API does something we cannot recover from here."""


class LoungeAuthError(LoungeError):
    """The lounge API rejected our screen credentials.

    Distinct from a transport failure: only a rejection justifies throwing the
    stored screen id away, since regenerating it un-pairs every phone.
    """


# Statuses that mean "these credentials are not acceptable" rather than
# "the network is having a bad day".
AUTH_FAILURE_STATUSES = (400, 401, 403, 404, 410)


def _verify_ssl():  # type: () -> bool
    return get_setting_as_bool("verify-ssl")


class LoungeSession(object):
    """A single, long lived connection to the lounge service."""

    def __init__(self, device_id, screen_name, screen_app, on_command,
                 should_stop=None, theme=THEME_YOUTUBE):
        # type: (str, str, str, Callable, Callable, str) -> None
        self.params = BindParams(device_id, screen_name, screen_app, theme=theme)
        self.on_command = on_command
        # ``should_stop()`` reports whether the addon is shutting down.  It
        # must not block: this used to be a sleep callable and was handed a
        # timeout of 0 to poll it, but Kodi's Monitor.waitForAbort treats 0 as
        # "no timeout" and blocked the session thread until Kodi exited.
        self._should_stop = should_stop if should_stop is not None else (lambda: False)

        self.session = requests.Session()
        self.screen_id = None  # type: Optional[str]
        self.screen_id_secret = None  # type: Optional[str]
        self._load_screen()

        self._stop = threading.Event()
        # Set to cut a reconnect back-off short when something needs the
        # session right now, e.g. an incoming DIAL launch.
        self._retry_now = threading.Event()
        self._thread = None  # type: Optional[threading.Thread]
        self._established = threading.Event()
        self._response = None  # type: Optional[requests.Response]
        self._send_lock = threading.Lock()

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------

    def start(self):  # type: () -> None
        """Start the background thread that owns the session."""
        if self._thread is not None and self._thread.is_alive():
            return

        self._stop.clear()
        self._thread = threading.Thread(name="LoungeSession", target=self._run)
        self._thread.daemon = True
        self._thread.start()

    def stop(self):  # type: () -> None
        self._stop.set()
        self._abort_longpoll()

        thread = self._thread
        if thread is None or thread is threading.current_thread():
            self._thread = None
            return

        thread.join(timeout=STOP_JOIN_TIMEOUT)
        if thread.is_alive():
            # Keep the reference: a later start() must not spawn a second
            # thread onto the same BindParams, where the two would fight over
            # RID, AID and the session ids.
            logger.warning("the lounge thread did not stop in time")
        else:
            self._thread = None

    def request_reconnect(self):  # type: () -> None
        """Cut any reconnect back-off short.

        Called when something is actively waiting for the session, so a cast
        attempt does not have to sit through a 30 second back-off.
        """
        self._retry_now.set()

    def wait_until_established(self, timeout=30):  # type: (float) -> bool
        """Block until the session is usable.

        The DIAL launch handler needs this: it cannot register a pairing code
        before we have a screen id and a lounge token.
        """
        return self._established.wait(timeout)

    @property
    def established(self):  # type: () -> bool
        return self._established.is_set()

    # ------------------------------------------------------------------
    # session setup
    # ------------------------------------------------------------------

    def _load_screen(self):  # type: () -> None
        """Reuse the screen credentials of a previous run, if there are any.

        Keeping the screen id stable means phones that paired once stay paired
        across Kodi restarts.
        """
        data = store.load()
        screen = data.get("screen") or {}
        if screen.get("id"):
            self.screen_id = screen["id"]
            self.screen_id_secret = screen.get("secret")
            logger.info("reusing the stored screen id")

    def _save_screen(self):  # type: () -> None
        data = store.load()
        data["screen"] = {"id": self.screen_id, "secret": self.screen_id_secret}
        store.save(data)

    def _generate_screen_id(self):  # type: () -> None
        """Ask for a new screen id and, with it, a screen id secret."""
        response = self.session.get(URL_GENERATE_SCREEN_ID,
                                    params=SCREEN_ID_PARAMS,
                                    timeout=REQUEST_TIMEOUT,
                                    verify=_verify_ssl())
        response.raise_for_status()

        screen_id, secret = self._parse_screen_id(response.text)
        if not screen_id:
            raise LoungeError("youtube returned an empty screen id")

        self.screen_id = screen_id
        self.screen_id_secret = secret
        self._save_screen()

        logger.info("obtained a new screen id (secret: %s)",
                    "yes" if secret else "no")
        logger.debug("screen id: %s", screen_id)

    @staticmethod
    def _parse_screen_id(body):  # type: (str) -> Tuple[Optional[str], Optional[str]]
        """Read the screen id response.

        With ``enable_screen_id_secret_generation`` the endpoint answers with
        JSON holding ``screenId`` and ``screenIdSecret``.  Servers that do not
        know the flag still answer with the bare id as plain text, so both
        shapes are accepted.
        """
        body = (body or "").strip()
        if not body:
            return None, None

        if body.startswith("{"):
            try:
                data = json.loads(body)
            except ValueError:
                logger.warning("could not decode the screen id response")
                return None, None

            return data.get("screenId"), data.get("screenIdSecret")

        return body, None

    def _get_lounge_token(self):  # type: () -> str
        response = self.session.post(URL_GET_LOUNGE_TOKEN_BATCH,
                                     data={"screen_ids": self.screen_id},
                                     timeout=REQUEST_TIMEOUT,
                                     verify=_verify_ssl())
        if response.status_code in AUTH_FAILURE_STATUSES:
            raise LoungeAuthError("lounge token refused with HTTP {}: {!r}".format(
                response.status_code, response.text[:200]))

        response.raise_for_status()
        try:
            screen = response.json()["screens"][0]
            token = screen["loungeToken"]
        except (ValueError, KeyError, IndexError) as exc:
            raise LoungeError("unexpected lounge token response: %r" % (response.text[:200],)) from exc

        logger.info("obtained lounge token")
        return token

    def _bind(self):  # type: () -> None
        """Open the session and consume the commands of the bind response."""
        url = "{}?{}".format(URL_BIND, urlencode(self.params.init_session()))
        response = self.session.post(url, data={"count": "0"},
                                     timeout=REQUEST_TIMEOUT,
                                     verify=_verify_ssl())
        if response.status_code in AUTH_FAILURE_STATUSES:
            raise LoungeAuthError("bind refused with HTTP {}: {!r}".format(
                response.status_code, response.text[:200]))

        if response.status_code != 200:
            raise LoungeError("bind failed with HTTP {}: {!r}".format(
                response.status_code, response.text[:200]))

        if get_setting_as_bool("debug-http"):
            logger.debug("bind response: %r", response.text)

        for cmd in CommandParser(response.text):
            self._dispatch(cmd)

        if not self.params.established:
            raise LoungeError("bind response did not contain a session id")

        self._established.set()

    def _begin(self):  # type: () -> None
        """Establish a brand new session (screen id, token, bind)."""
        self.params.reset()
        self._established.clear()

        if not self.screen_id:
            self._generate_screen_id()

        self.params.screen_id_secret = self.screen_id_secret

        try:
            self.params.lounge_id_token = self._get_lounge_token()
            self._bind()
        except LoungeAuthError:
            # The credentials were refused -- a stale screen id, or one stored
            # before the screen id secret became mandatory.  Only now is it
            # worth throwing them away; doing it for a transient network error
            # would un-pair every phone over a momentary wifi drop.
            logger.warning("screen credentials refused, requesting new ones",
                           exc_info=True)
            self.params.reset()
            self.screen_id = None
            self._generate_screen_id()
            self.params.screen_id_secret = self.screen_id_secret
            self.params.lounge_id_token = self._get_lounge_token()
            self._bind()
        self._established.set()
        logger.info("lounge session established")

    # ------------------------------------------------------------------
    # the long poll
    # ------------------------------------------------------------------

    def _run(self):  # type: () -> None
        attempt = 0
        while not self._stop.is_set():
            self._retry_now.clear()
            started = time.monotonic()
            try:
                if not self.established:
                    self._begin()

                self._listen()
            except Exception:
                if self._stop.is_set():
                    break

                logger.exception("lounge session error, will reconnect")
                self._established.clear()
            else:
                if self._stop.is_set():
                    break

            # The server ends the long poll regularly and we simply open a new
            # one.  Only a cycle that ended almost immediately counts as a
            # failure: without this, a session that keeps closing at once
            # would hammer youtube.com in a tight loop.
            if time.monotonic() - started >= MIN_HEALTHY_LISTEN:
                attempt = 0
                continue

            delay = RECONNECT_DELAYS[min(attempt, len(RECONNECT_DELAYS) - 1)]
            attempt += 1
            logger.debug("reconnecting in %ss", delay)
            if self._wait(delay):
                break

        self._established.clear()
        logger.info("lounge session stopped")

    def _wait(self, seconds):  # type: (float) -> bool
        """Sleep, waking early when there is a reason to.

        Returns True when the session thread should stop.  Three things can
        end the wait: ``stop()`` on this session, Kodi shutting down, and a
        request to reconnect immediately.
        """
        deadline = time.monotonic() + seconds
        while True:
            if self._stop.is_set() or self._should_stop():
                return True

            if self._retry_now.is_set():
                return False

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False

            # Short slices so the checks above stay responsive.
            if self._stop.wait(min(remaining, 0.5)):
                return True

        return True

    def _listen(self):  # type: () -> None
        url = "{}?{}".format(URL_BIND, urlencode(self.params.rpc()))
        logger.debug("listening for commands")

        debug_http = get_setting_as_bool("debug-http")
        parser = CommandParser()

        with self.session.get(url, stream=True,
                              timeout=LONGPOLL_TIMEOUT,
                              verify=_verify_ssl()) as response:
            if response.status_code in AUTH_FAILURE_STATUSES:
                raise LoungeAuthError("long poll refused with HTTP {}".format(
                    response.status_code))

            if response.status_code != 200:
                raise LoungeError("long poll failed with HTTP {}".format(response.status_code))

            # Only published once we are about to block on it, and always
            # cleared again: _abort_longpoll closes the socket behind this
            # reference, and doing that to a finished request risks tearing
            # down whatever has since inherited the file descriptor.
            self._response = response
            try:
                for chunk in response.iter_content(chunk_size=None):
                    if self._stop.is_set():
                        return

                    if debug_http:
                        logger.debug("received chunk %r", chunk)

                    parser.write(chunk.decode("utf-8", "replace"))
                    for cmd in parser.get_commands():
                        self._dispatch(cmd)
            except requests.exceptions.ChunkedEncodingError:
                # Raised when we tear the socket down ourselves.
                if not self._stop.is_set():
                    raise
            finally:
                self._response = None

    def _abort_longpoll(self):  # type: () -> None
        response = self._response
        if response is None:
            return

        try:
            if not response.raw.closed:
                sock = socket.fromfd(response.raw.fileno(),
                                     socket.AF_INET, socket.SOCK_STREAM)
                sock.shutdown(socket.SHUT_RDWR)
                sock.close()
        except Exception:
            logger.debug("could not abort the long poll", exc_info=True)

    def _mark_established(self):  # type: () -> None
        """Open the session for sending as soon as both ids have arrived.

        The bind response that carries them usually also carries a
        ``getNowPlaying``; answering it has to be possible straight away.
        """
        if self.params.established:
            self._established.set()

    def _dispatch(self, cmd):  # type: (Command) -> None
        code, name, data = cmd

        if self.params.seen(code):
            # Already handled; the server replays commands after a reconnect.
            logger.debug("ignoring already handled command %s (%s)", code, name)
            return

        self.params.note_received_aid(code)

        if name == "c":
            self.params.sid = data[0] if isinstance(data, (list, tuple)) else data
            logger.debug("session id received")
            self._mark_established()
            return

        if name == "S":
            self.params.gsessionid = data
            logger.debug("gsession id received")
            self._mark_established()
            return

        if name == "noop":
            return

        try:
            self.on_command(cmd)
        except Exception:
            logger.exception("error handling command %s", name)

    # ------------------------------------------------------------------
    # sending
    # ------------------------------------------------------------------

    def send(self, name, payload=None, retries=MAX_SEND_RETRIES):
        # type: (str, dict, int) -> bool
        """Send one command to the connected phone(s)."""
        if not self.established:
            logger.debug("not sending %s: no session", name)
            return False

        payload = payload or {}
        debug_http = get_setting_as_bool("debug-http")

        for attempt in range(max(1, retries)):
            if self._stop.is_set():
                return False

            # ofs, RID and the request itself are one unit: the server rejects
            # a message whose offset is lower than that of an earlier request
            # id, so two concurrent senders must not interleave here.  There
            # are several (the playback reporting loop, the volume monitor and
            # replies from the listener thread).
            with self._send_lock:
                post_data = {"count": "1",
                             "ofs": str(self.params.next_ofs()),
                             "req0__sc": name}
                for key, value in payload.items():
                    post_data["req0_" + key] = value

                url = "{}?{}".format(URL_BIND, urlencode(self.params.send_message()))

                if debug_http:
                    logger.debug("sending %s: %r", name, post_data)

                try:
                    response = self.session.post(url, data=post_data,
                                                 timeout=REQUEST_TIMEOUT,
                                                 verify=_verify_ssl())
                except requests.RequestException as exc:
                    logger.info("failed to send %s (attempt %s/%s): %s",
                                name, attempt + 1, retries, exc)
                    continue

            if response.status_code == 200:
                return True

            logger.info("sending %s failed with HTTP %s", name, response.status_code)
            if response.status_code in AUTH_FAILURE_STATUSES:
                # "Unknown SID" and friends: the session is gone.  Drop it and
                # let the listener thread build a new one.
                logger.warning("lounge session rejected (HTTP %s), reconnecting",
                               response.status_code)
                self._established.clear()
                self._abort_longpoll()
                return False

        logger.warning("giving up on sending %s", name)
        return False

    # ------------------------------------------------------------------
    # pairing
    # ------------------------------------------------------------------

    def _secret_params(self):  # type: () -> dict
        if not self.screen_id_secret:
            return {}

        return {"screenIdSecret": self.screen_id_secret,
                "enforce_screen_id_secret_validation": "true"}

    def register_pairing_code(self, pairing_code):  # type: (str) -> bool
        """Claim a ``pairingCode`` handed to us through a DIAL launch."""
        if not self.screen_id:
            logger.warning("cannot register a pairing code without a screen id")
            return False

        response = self.session.post(
            URL_REGISTER_PAIRING_CODE,
            data={
                "access_type": "permanent",
                "app": self.params.screen_app,
                "pairing_code": pairing_code,
                "screen_id": self.screen_id,
                "screen_name": self.params.screen_name,
                "device_id": self.params.device_id,
            },
            params=self._secret_params(),
            timeout=REQUEST_TIMEOUT,
            verify=_verify_ssl(),
        )
        if response.status_code != 200:
            logger.error("registering the pairing code failed with HTTP %s: %r",
                         response.status_code, response.text[:200])
            return False

        logger.info("pairing code registered")
        return True

    def request_pairing_code(self):  # type: () -> str
        """Ask for a manual pairing code ("Watch on TV" in the phone app)."""
        response = self.session.post(
            URL_GET_PAIRING_CODE,
            data={
                "access_type": "permanent",
                "app": self.params.screen_app,
                "lounge_token": self.params.lounge_id_token,
                "screen_id": self.screen_id,
                "screen_name": self.params.screen_name,
                "device_id": self.params.device_id,
            },
            params=self._secret_params(),
            timeout=REQUEST_TIMEOUT,
            verify=_verify_ssl(),
        )
        response.raise_for_status()
        code = response.text.strip()
        return "-".join(code[i:i + 3] for i in range(0, len(code), 3))
