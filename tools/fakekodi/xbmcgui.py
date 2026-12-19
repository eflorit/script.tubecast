import logging

_log = logging.getLogger("kodi.gui")


class Dialog(object):
    def notification(self, header, message, icon=None, time=0, sound=True):
        _log.info("NOTIFICATION: %s - %s", header, message)

    def yesno(self, heading, message, nolabel=None, yeslabel=None):
        return True

    def ok(self, heading, message):
        return True


class DialogProgress(object):
    def create(self, heading, message=""):
        _log.info("PROGRESS: %s - %s", heading, message)

    def update(self, percent, message=""):
        _log.info("PROGRESS: %s", message)

    def close(self):
        pass

    def iscanceled(self):
        return False
