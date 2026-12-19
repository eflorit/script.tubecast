# -*- coding: utf-8 -*-
import time

from .app import YoutubeCastV1

from resources.lib.kodi.utils import get_string, notification

from xbmc import Monitor

from xbmcgui import DialogProgress

PAIRING_TIMEOUT = 60


def generate_pairing_code():
    monitor = Monitor()
    progress = DialogProgress()
    progress.create(get_string(32000), get_string(32001))

    cast = YoutubeCastV1()
    try:
        pairing_code = cast.pair()
        if not pairing_code:
            progress.close()
            notification(message=get_string(32019))
            return

        i = 0
        progress.update(i, message="{} {}".format(get_string(32002), pairing_code))

        start_time = time.time()
        while (not monitor.abortRequested() and not cast.has_client
               and not progress.iscanceled()
               and (time.time() - start_time) <= PAIRING_TIMEOUT):
            i += 10
            if i > 100:
                i = 0

            progress.update(i, message="{} {}".format(get_string(32002), pairing_code))
            monitor.waitForAbort(2)
    finally:
        progress.close()
        if not cast.has_client:
            cast.stop()
