# -*- coding: utf-8 -*-
"""XML documents served by the DIAL endpoints.

The documents follow the DIAL 2.1 specification.  Previous versions of this
addon got a few details wrong (most notably the device type, which read
``urn:schemas-upnp-org:device:dail:1`` -- wrong namespace *and* a typo) and
omitted the service list entirely, which makes stricter DIAL clients discard
the device.
"""

from xml.sax.saxutils import escape, quoteattr

DIAL_DEVICE_TYPE = "urn:dial-multiscreen-org:device:dial:1"
DIAL_SERVICE_TYPE = "urn:dial-multiscreen-org:service:dial:1"
DIAL_SERVICE_ID = "urn:dial-multiscreen-org:serviceId:dial"

DEVICE_DESCRIPTION = '''<?xml version="1.0" encoding="UTF-8"?>
<root xmlns="urn:schemas-upnp-org:device-1-0">
  <specVersion>
    <major>1</major>
    <minor>0</minor>
  </specVersion>
  <URLBase>{url_base}</URLBase>
  <device>
    <deviceType>{device_type}</deviceType>
    <friendlyName>{friendly_name}</friendlyName>
    <manufacturer>Kodi</manufacturer>
    <manufacturerURL>https://kodi.tv/</manufacturerURL>
    <modelDescription>TubeCast</modelDescription>
    <modelName>TubeCast</modelName>
    <modelNumber>1</modelNumber>
    <modelURL>https://github.com/enen92/script.tubecast</modelURL>
    <serialNumber>{uuid}</serialNumber>
    <UDN>uuid:{uuid}</UDN>
    <serviceList>
      <service>
        <serviceType>{service_type}</serviceType>
        <serviceId>{service_id}</serviceId>
        <controlURL>/ssdp/notfound</controlURL>
        <eventSubURL>/ssdp/notfound</eventSubURL>
        <SCPDURL>/ssdp/notfound</SCPDURL>
      </service>
    </serviceList>
  </device>
</root>
'''


def device_description(url_base, friendly_name, uuid):
    # type: (str, str, str) -> str
    return DEVICE_DESCRIPTION.format(
        url_base=escape(url_base),
        device_type=DIAL_DEVICE_TYPE,
        friendly_name=escape(friendly_name),
        uuid=escape(uuid),
        service_type=DIAL_SERVICE_TYPE,
        service_id=DIAL_SERVICE_ID,
    )


def app_description(state, pid=None, screen_id=None, device_id=None, allow_stop=True):
    # type: (str, str, str, str, bool) -> str
    """The ``GET /apps/YouTube`` document.

    ``additionalData`` carries the screen id.  Senders that support it (the
    YouTube app itself, ``ytcast``, ...) use it to talk to the lounge service
    directly instead of going through a pairing code, so it is always included
    once we know the id.
    """
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<service xmlns="urn:dial-multiscreen-org:schemas:dial" dialVer="2.1">',
             '  <name>YouTube</name>',
             '  <options allowStop="{}"/>'.format("true" if allow_stop else "false"),
             '  <state>{}</state>'.format(escape(state))]

    if pid:
        lines.append('  <link rel="run" href={}/>'.format(quoteattr(pid)))

    if screen_id:
        lines.append('  <additionalData>')
        lines.append('    <screenId>{}</screenId>'.format(escape(screen_id)))
        if device_id:
            lines.append('    <deviceId>{}</deviceId>'.format(escape(device_id)))
        lines.append('  </additionalData>')

    lines.append('</service>')
    return "\n".join(lines) + "\n"
