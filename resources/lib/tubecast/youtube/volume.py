# -*- coding: utf-8 -*-
import json

import xbmc

from resources.lib.kodi import kodilogging

logger = kodilogging.get_logger("volume")


class VolumeMonitor(xbmc.Monitor):
    """Forwards Kodi volume changes to the connected phone."""

    def __init__(self, cast):
        super(VolumeMonitor, self).__init__()
        self.cast = cast
        self.kodi_volume = None

    def onNotification(self, sender, method, data):
        if method != "Application.OnVolumeChanged" or not self.cast.has_client:
            return

        try:
            new_volume = json.loads(data)["volume"]
        except (ValueError, KeyError, TypeError):
            logger.debug("could not read the volume from %r", data)
            return

        if self.kodi_volume != new_volume:
            self.kodi_volume = new_volume
            self.cast.report_volume(new_volume)
