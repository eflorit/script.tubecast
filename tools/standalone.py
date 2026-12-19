#!/usr/bin/env python3
"""Run TubeCast outside Kodi, with everything logged to the terminal.

Useful when "it just hangs on Connecting" and the Kodi log says nothing: this
runs the exact same DIAL server, SSDP responder and lounge client, but prints
every request and every command instead of hiding them behind Kodi's debug
logging.  Playback is not performed -- the URL Kodi would have been asked to
play is printed instead.

    python3 tools/standalone.py                 # discovery, cast from the app
    python3 tools/standalone.py --pair          # manual pairing code
    python3 tools/standalone.py --check         # one-shot connectivity check

Run it on a machine on the same network as the phone, then cast to it.
"""
import argparse
import logging
import os
import signal
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "fakekodi"))
sys.path.insert(0, ROOT)


def setup_logging(verbose):
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)-12s %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stdout,
    )
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def local_ip():
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def check():
    """Verify we can reach the lounge API at all."""
    from resources.lib.tubecast.youtube.lounge import LoungeSession

    log = logging.getLogger("check")
    session = LoungeSession("check-device-id", "TubeCast check", "kodi-tubecast",
                            on_command=lambda cmd: log.info("command: %s", cmd))
    try:
        session._begin()
    except Exception:
        log.exception("FAILED: could not establish a lounge session")
        return 1

    log.info("OK: screen id %s, session established", session.screen_id)
    session.stop()
    return 0


def pair():
    from resources.lib.tubecast.kodicast import generate_uuid
    from resources.lib.tubecast.youtube.app import YoutubeCastV1

    log = logging.getLogger("pair")
    generate_uuid()
    app = YoutubeCastV1()
    code = app.pair()
    if not code:
        log.error("could not obtain a pairing code")
        return 1

    log.info("=" * 60)
    log.info("Enter this code in the YouTube app under")
    log.info("Settings -> Watch on TV -> Link with TV code:")
    log.info("    %s", code)
    log.info("=" * 60)

    import xbmc
    xbmc.Monitor().waitForAbort(-1)
    app.stop()
    return 0


def serve():
    import xbmc
    from resources.lib import service

    log = logging.getLogger("standalone")
    log.info("TubeCast standalone -- advertising as %r on %s",
             xbmc.FRIENDLY_NAME, local_ip())
    log.info("Cast to it from the YouTube app; press Ctrl-C to stop.")
    service.run()
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pair", action="store_true",
                        help="print a manual pairing code instead of using discovery")
    parser.add_argument("--check", action="store_true",
                        help="check that the YouTube lounge API is reachable, then exit")
    parser.add_argument("--name", default=None, help="name to advertise on the network")
    parser.add_argument("-q", "--quiet", action="store_true", help="hide debug output")
    args = parser.parse_args()

    setup_logging(not args.quiet)

    import xbmc
    if args.name:
        xbmc.FRIENDLY_NAME = args.name

    def on_signal(signum, frame):
        logging.getLogger("standalone").info("stopping...")
        xbmc.request_abort()

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)

    if args.check:
        return check()
    if args.pair:
        return pair()
    return serve()


if __name__ == "__main__":
    sys.exit(main())
