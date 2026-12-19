# -*- coding: utf-8 -*-
"""A tiny JSON store in the addon's profile directory.

Used to remember the screen credentials across restarts so that phones which
paired once stay paired.  Every failure is non-fatal: if the file cannot be
read or written the addon simply behaves as it did before and generates fresh
credentials.
"""

import json
import os

import xbmcaddon

from resources.lib.kodi import kodilogging

logger = kodilogging.get_logger("store")

FILENAME = "tubecast.json"


def _profile_dir():  # type: () -> Optional[str]
    try:
        profile = xbmcaddon.Addon().getAddonInfo("profile")
        if not profile:
            return None

        try:
            import xbmcvfs
            profile = xbmcvfs.translatePath(profile)
        except (ImportError, AttributeError):
            pass

        return profile
    except Exception:
        logger.debug("could not determine the profile directory", exc_info=True)
        return None


def _path():  # type: () -> Optional[str]
    profile = _profile_dir()
    if not profile:
        return None

    return os.path.join(profile, FILENAME)


def load():  # type: () -> dict
    path = _path()
    if not path or not os.path.exists(path):
        return {}

    try:
        with open(path, "r") as handle:
            data = json.load(handle)
    except Exception:
        logger.warning("could not read %s, ignoring it", path, exc_info=True)
        return {}

    return data if isinstance(data, dict) else {}


def save(data):  # type: (dict) -> None
    path = _path()
    if not path:
        return

    try:
        directory = os.path.dirname(path)
        if directory and not os.path.isdir(directory):
            os.makedirs(directory)

        with open(path, "w") as handle:
            json.dump(data, handle)
    except Exception:
        logger.warning("could not write %s", path, exc_info=True)
