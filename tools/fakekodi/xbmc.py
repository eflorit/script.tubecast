"""Just enough of the xbmc module to run TubeCast outside Kodi."""
import json
import logging
import threading

LOGDEBUG = 0
LOGINFO = 1
LOGWARNING = 2
LOGERROR = 3
LOGFATAL = 4
LOGNONE = 5

_LEVELS = {
    LOGDEBUG: logging.DEBUG,
    LOGINFO: logging.INFO,
    LOGWARNING: logging.WARNING,
    LOGERROR: logging.ERROR,
    LOGFATAL: logging.CRITICAL,
    LOGNONE: logging.NOTSET,
}

_log = logging.getLogger("kodi")
_abort = threading.Event()

FRIENDLY_NAME = "Kodi (standalone)"
_volume = {"volume": 50}


def request_abort():
    _abort.set()


def log(msg, level=LOGDEBUG):
    _log.log(_LEVELS.get(level, logging.DEBUG), "%s", msg)


def getInfoLabel(label):
    if label == "System.FriendlyName":
        return FRIENDLY_NAME
    return ""


def getCondVisibility(condition):
    return False


def executeJSONRPC(request):
    params = json.loads(request)
    method = params.get("method")

    if method == "Application.GetProperties":
        result = {"volume": _volume["volume"]}
    elif method == "Application.SetVolume":
        _volume["volume"] = params["params"]["volume"]
        result = _volume["volume"]
    else:
        result = {}

    return json.dumps({"jsonrpc": "2.0", "id": params.get("id"), "result": result})


class Monitor(object):
    def abortRequested(self):
        return _abort.is_set()

    def waitForAbort(self, timeout=-1):
        # Kodi treats a timeout <= 0 as "no timeout" and blocks until abort.
        if timeout is None or timeout <= 0:
            _abort.wait()
        else:
            _abort.wait(timeout)
        return _abort.is_set()

    def onNotification(self, sender, method, data):
        pass


class Player(object):
    """Reports what Kodi would have been asked to do."""

    def __init__(self, *args, **kwargs):
        self._playing = False
        self._url = None
        self._time = 0.0
        self._total = 0.0

    def play(self, item=None, *args, **kwargs):
        _log.info("PLAYER: would play %s", item)
        self._url = item
        self._playing = True
        self._time = 0.0
        self._total = 0.0

    def stop(self):
        _log.info("PLAYER: stop")
        self._playing = False

    def pause(self):
        _log.info("PLAYER: pause/resume toggle")

    def seekTime(self, seek_time):
        _log.info("PLAYER: seek to %s", seek_time)
        self._time = seek_time

    def isPlaying(self):
        return self._playing

    def getTime(self):
        return self._time

    def getTotalTime(self):
        return self._total
