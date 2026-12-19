# -*- coding: utf-8 -*-
import contextlib
import operator
import random
import re
import socket
import struct
import threading
import time

from email.utils import formatdate

from resources.lib.kodi import kodilogging
from resources.lib.kodi.utils import get_setting_as_bool
from resources.lib.tubecast.kodicast import Kodicast

from socketserver import DatagramRequestHandler, ThreadingUDPServer


logger = kodilogging.get_logger("ssdp")


def get_interface_address(if_name):
    import fcntl  # late import as this is only supported on Unix platforms.
    sciocgifaddr = 0x8915
    with contextlib.closing(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) as s:
        return fcntl.ioctl(s.fileno(), sciocgifaddr, struct.pack(b'256s', if_name[:15]))[20:24]


class ControlMixin(object):

    def __init__(self, handler, poll_interval):
        self._thread = None
        self.poll_interval = poll_interval
        self._handler = handler

    def start(self):
        self._thread = t = threading.Thread(name=type(self).__name__,
                                            target=self.serve_forever,
                                            args=(self.poll_interval,))
        t.setDaemon(True)
        t.start()

    def stop(self):
        self.shutdown()
        self._thread.join()
        self._thread = None


class MulticastServer(ControlMixin, ThreadingUDPServer):

    allow_reuse_address = True

    def __init__(self, addr, handler, chromecast_addr, poll_interval=0.5, bind_and_activate=True, interfaces=None):
        ThreadingUDPServer.__init__(self, ('', addr[1]),
                                    handler,
                                    bind_and_activate)
        ControlMixin.__init__(self, handler, poll_interval)
        self.chromecast_addr = chromecast_addr
        self._multicast_address = addr
        self._listen_interfaces = interfaces
        self.set_loopback_mode(1)  # localhost
        self.set_ttl(2)  # localhost and local network
        self.handle_membership(socket.IP_ADD_MEMBERSHIP)

    def set_loopback_mode(self, mode):
        mode = struct.pack("b", operator.truth(mode))
        self.socket.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP,
                               mode)

    def server_bind(self):
        try:
            if hasattr(socket, "SO_REUSEADDR"):
                self.socket.setsockopt(
                    socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        except Exception as e:
            logger.error(e)
        try:
            if hasattr(socket, "SO_REUSEPORT"):
                self.socket.setsockopt(
                    socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        except Exception as e:
            logger.error(e)
        ThreadingUDPServer.server_bind(self)

    def handle_membership(self, cmd):
        if self._listen_interfaces is None:
            mreq = struct.pack(
                str("4sI"), socket.inet_aton(self._multicast_address[0]),
                socket.INADDR_ANY)
            self.socket.setsockopt(socket.IPPROTO_IP,
                                   cmd, mreq)
        else:
            for interface in self._listen_interfaces:
                try:
                    if_addr = socket.inet_aton(interface)
                except socket.error:
                    if_addr = get_interface_address(interface)
                mreq = socket.inet_aton(self._multicast_address[0]) + if_addr
                self.socket.setsockopt(socket.IPPROTO_IP,
                                       cmd, mreq)

    def set_ttl(self, ttl):
        ttl = struct.pack("B", ttl)
        self.socket.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, ttl)

    def server_close(self):
        try:
            self.handle_membership(socket.IP_DROP_MEMBERSHIP)
        except Exception as e:
            logger.error(e)

        # Without this the multicast socket stays bound to port 1900 and
        # restarting the addon fails with "Address already in use".
        ThreadingUDPServer.server_close(self)


# Search targets we answer to.  DIAL clients use the service/device urn,
# generic UPnP controllers use "ssdp:all" or "upnp:rootdevice".
DIAL_SERVICE_TYPE = "urn:dial-multiscreen-org:service:dial:1"
DIAL_DEVICE_TYPE = "urn:dial-multiscreen-org:device:dial:1"
ROOT_DEVICE = "upnp:rootdevice"
SSDP_ALL = "ssdp:all"

ANSWERED_SEARCH_TARGETS = (DIAL_SERVICE_TYPE, DIAL_DEVICE_TYPE, ROOT_DEVICE, SSDP_ALL)

ST_PATTERN = re.compile(r"^ST[ \t]*:[ \t]*(.+?)[ \t\r]*$",
                        re.IGNORECASE | re.MULTILINE)
MX_PATTERN = re.compile(r"^MX[ \t]*:[ \t]*(\d+)[ \t\r]*$",
                        re.IGNORECASE | re.MULTILINE)


class SSDPHandler(DatagramRequestHandler):

    # The DIAL specification requires CACHE-CONTROL, LOCATION, ST, USN and
    # BOOTID.UPNP.ORG.  The USN of a service response has to be
    # "uuid:<udn>::<search target>" -- a bare uuid, which this addon used to
    # send, is not valid and stricter clients drop the response.
    header = (
        "HTTP/1.1 200 OK\r\n"
        "CACHE-CONTROL: max-age=1800\r\n"
        "DATE: {date}\r\n"
        "EXT: \r\n"
        "LOCATION: http://{ip}:{port}/ssdp/device-desc.xml\r\n"
        "SERVER: Linux/1.0 UPnP/1.0 TubeCast/1.0\r\n"
        "ST: {st}\r\n"
        "USN: uuid:{uuid}::{st}\r\n"
        "BOOTID.UPNP.ORG: 1\r\n"
        "CONFIGID.UPNP.ORG: 1\r\n"
        "\r\n"
    )

    def handle(self):
        data = self.request[0].strip()
        self.datagram_received(data, self.client_address)

    def reply(self, data, address):
        sock = self.request[1]
        sock.sendto(bytes(data, 'utf-8'), address)

    @staticmethod
    def get_remote_ip(address):
        # Work out which of our addresses the client can reach us on.
        with contextlib.closing(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) as s:
            s.connect(address)
            return s.getsockname()[0]

    @staticmethod
    def _search_targets(message):
        """Search targets to answer for an M-SEARCH, most specific first."""
        match = ST_PATTERN.search(message)
        if not match:
            return ()

        search_target = match.group(1)
        if search_target not in ANSWERED_SEARCH_TARGETS:
            return ()

        if search_target == SSDP_ALL:
            # Answer once per target we actually implement.
            return (DIAL_SERVICE_TYPE, DIAL_DEVICE_TYPE, ROOT_DEVICE)

        return (search_target,)

    def datagram_received(self, datagram, address):
        debug = get_setting_as_bool('debug-ssdp')
        if debug:
            logger.debug('Datagram received. Address:{}; Content:{}'.format(address, datagram))

        try:
            message = datagram.decode('utf-8', 'replace')
        except Exception:
            return

        if not message.startswith('M-SEARCH'):
            return

        search_targets = self._search_targets(message)
        if not search_targets:
            if debug:
                logger.debug('Ignoring M-SEARCH for an unsupported search target')
            return

        # MX is the maximum number of seconds the client wants us to spread
        # responses over.  Answering instantly is allowed and is what we want
        # here, but a tiny jitter avoids flooding the client.
        mx_match = MX_PATTERN.search(message)
        if mx_match:
            try:
                delay = min(float(mx_match.group(1)), 2.0) * random.random()
            except ValueError:
                delay = 0
            if delay:
                time.sleep(delay)

        _, port = self.server.chromecast_addr
        ip = self.get_remote_ip(address)
        date = formatdate(timeval=None, localtime=False, usegmt=True)

        for search_target in search_targets:
            data = self.header.format(
                ip=ip,
                port=port,
                uuid=Kodicast.uuid,
                st=search_target,
                date=date,
            )
            if debug:
                logger.debug('Answering M-SEARCH for %s', search_target)
            self.reply(data, address)


class SSDPserver(object):
    SSDP_ADDR = '239.255.255.250'
    SSDP_PORT = 1900

    def start(self, chromecast_addr, interfaces=None):
        logger.info('Starting SSDP server')
        self.server = MulticastServer((self.SSDP_ADDR, self.SSDP_PORT), SSDPHandler,
                                      chromecast_addr=chromecast_addr,
                                      interfaces=interfaces)
        self.server.start()

    def shutdown(self):
        logger.info('Stopping SSDP server')
        self.server.server_close()
        self.server.stop()
