import logging

from mock import Mock

LOGFATAL = logging.CRITICAL
LOGERROR = logging.ERROR
LOGWARNING = logging.WARNING
LOGINFO = logging.INFO
LOGDEBUG = logging.DEBUG
LOGNONE = logging.NOTSET


def log(msg, level=LOGDEBUG):
    logging.log(level, msg)


executeJSONRPC = Mock()

getInfoLabel = Mock()
getCondVisibility = Mock(return_value=False)

_MONITOR = None


class Monitor(object):
    def __new__(cls, *args, **kwargs):
        global _MONITOR
        if _MONITOR is None:
            _MONITOR = super(Monitor, cls).__new__(cls)
        return _MONITOR

    _abort_requested = False
    _notifications = []

    def abortRequested(self):
        return self._abort_requested

    def waitForAbort(self, timeout=-1):
        return self._abort_requested

    def onNotification(self, sender, method, data):
        self._notifications.append((sender, method, data))


class Player(object):
    """Minimal stand-in for xbmc.Player.

    Records what was played so tests can assert on it.
    """

    def __init__(self, *args, **kwargs):
        self._playing = False
        self._time = 0.0
        self._total_time = 0.0
        self.played = []

    def play(self, item=None, *args, **kwargs):
        self.played.append(item)
        self._playing = True

    def stop(self):
        self._playing = False

    def pause(self):
        pass

    def isPlaying(self):
        return self._playing

    def getTime(self):
        return self._time

    def getTotalTime(self):
        return self._total_time

    def seekTime(self, seek_time):
        self._time = seek_time
