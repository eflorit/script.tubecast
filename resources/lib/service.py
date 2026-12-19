# -*- coding: utf-8 -*-
import xbmc

from resources.lib.kodi import kodilogging
from resources.lib.kodi.utils import get_setting_as_bool
from resources.lib.tubecast.chromecast import Chromecast
from resources.lib.tubecast.dial import app as dial_app
from resources.lib.tubecast.kodicast import Kodicast, generate_uuid
from resources.lib.tubecast.ssdp import SSDPserver

logger = kodilogging.get_logger("service")
monitor = xbmc.Monitor()


def run():
    generate_uuid()
    logger.info("TubeCast starting (device %r)", Kodicast.friendlyName)

    # Start the DIAL HTTP server.
    chromecast = Chromecast(monitor)
    chromecast_addr = chromecast.start()
    logger.info("DIAL server listening on port %s", chromecast_addr[1])

    # Open the lounge session straight away.  Doing this up front -- rather
    # than inside the DIAL launch request as earlier versions did -- means the
    # screen is already registered with YouTube when the phone taps "Cast", so
    # the launch request only has to register the pairing code.
    youtube_app = dial_app.youtube_app
    youtube_app.start()

    ssdp_server = None
    if get_setting_as_bool('enable-ssdp'):
        ssdp_server = SSDPserver()
        ssdp_server.start(chromecast_addr, interfaces=Kodicast.interfaces)

    while not monitor.abortRequested():
        monitor.waitForAbort(1)

    logger.info("TubeCast shutting down")
    if ssdp_server is not None:
        ssdp_server.shutdown()

    youtube_app.stop()
    chromecast.abort()
