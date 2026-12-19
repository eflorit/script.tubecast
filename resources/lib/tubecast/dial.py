# -*- coding: utf-8 -*-
"""The DIAL (Discovery And Launch) HTTP server."""

from bottle import Bottle, request, response

from resources.lib.kodi import kodilogging
from resources.lib.tubecast.kodicast import Kodicast
from resources.lib.tubecast.youtube import templates
from resources.lib.tubecast.youtube.app import YoutubeCastV1

logger = kodilogging.get_logger("dial")


class DIALApp(Bottle):
    def __init__(self):
        super(DIALApp, self).__init__()
        # Register the YouTube application in the DIAL server.
        self.youtube_app = YoutubeCastV1(self)


app = DIALApp()


def _base_url():
    return "http://{}".format(request.get_header('host'))


@app.route('/ssdp/device-desc.xml', 'GET')
def service_desc():
    """Device description document pointed at by the SSDP LOCATION header."""
    base_url = _base_url()
    response.set_header('Access-Control-Allow-Origin', '*')
    response.set_header('Access-Control-Allow-Methods', 'GET, POST, DELETE, OPTIONS')
    response.set_header('Access-Control-Expose-Headers', 'Location')
    response.set_header('Application-URL', '{}/apps'.format(base_url))
    response.set_header('Content-Type', 'application/xml; charset=utf-8')
    logger.info("device description requested by %s", request.remote_addr)
    return templates.device_description(
        url_base=base_url,
        friendly_name=Kodicast.friendlyName,
        uuid=Kodicast.uuid,
    )


@app.route('/ssdp/device-desc.xml', 'OPTIONS')
def service_desc_options():
    response.set_header('Access-Control-Allow-Origin', '*')
    response.set_header('Access-Control-Allow-Methods', 'GET, POST, DELETE, OPTIONS')
    response.set_header('Application-URL', '{}/apps'.format(_base_url()))
    response.status = 204
    return ""


@app.route('/apps', 'GET')
def apps_index():
    """DIAL clients may probe the application URL itself."""
    response.status = 204
    return ""


@app.error(404)
def error404(error):
    """Default error message, overriding bottle's HTML page."""
    logger.info("404 for %s %s", request.method, request.path)
    return 'Only Youtube is supported'
