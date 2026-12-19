# -*- coding: utf-8 -*-
import json
import logging
import re
from collections import namedtuple

from resources.lib.kodi import kodilogging
from resources.lib.kodi.utils import get_setting_as_bool

logger = kodilogging.get_logger()

Command = namedtuple("Command", ("code", "name", "data"))


class CommandParseError(Exception):
    """Raised when the payload of a command cannot be decoded."""


def _parse_data(raw_data):
    """Decode the payload of a command.

    The payload is the comma separated remainder of a ``["name", ...]`` array,
    so it is turned back into a JSON array before decoding.  A single value is
    unwrapped, several values become a tuple.

    JSON is used rather than :func:`ast.literal_eval` because the lounge server
    sends genuine JSON: ``true``, ``false`` and ``null`` are not Python
    literals and used to make the parser throw the whole command away.
    """
    try:
        values = json.loads("[{}]".format(raw_data))
    except ValueError as exc:
        raise CommandParseError(raw_data) from exc

    if len(values) == 1:
        return values[0]

    return tuple(values)


def _command_from_match(match):
    code = int(match.group("code"))
    name = match.group("cmd")
    raw_data = match.group("data")
    if raw_data:
        data = _parse_data(raw_data)
    else:
        data = None

    return Command(code, name, data)


CMD_PATTERN = re.compile(r"\[(?P<code>\d+),\[\"(?P<cmd>.+?)\"(?:,(?P<data>.*?))?\]\]")


class CommandParser:
    """Buffering stream parser for YouTube Cast commands.

    Warnings: This class isn't thread-safe!
    """

    def __init__(self, buf=None):
        self.pending = ""

        if buf:
            self.write(buf)

    def __iter__(self):
        return self._parse_pending()

    def _parse_pending(self):
        if not self.pending:
            return

        debug_cmds = logger.isEnabledFor(logging.DEBUG) and get_setting_as_bool("debug-cmd")

        end_index = 0
        try:
            for match in CMD_PATTERN.finditer(self.pending):
                if debug_cmds:
                    skipped = self.pending[end_index:match.start()]
                    if skipped:
                        logger.debug("command parser skipped: %r", skipped)

                end_index = match.end()
                try:
                    cmd = _command_from_match(match)
                except CommandParseError:
                    logger.exception("unable to parse command %r", match.group(0))
                else:
                    yield cmd
        finally:
            self.pending = self.pending[end_index:]

    def write(self, s):  # type: (str) -> None
        for line in s.splitlines():
            self.pending += line

    def get_commands(self):  # type: () -> Tuple[Command, ...]
        return tuple(self)


def get_video_list(data):
    videos = []
    if "videos" in list(data.keys()):
        videos = data["videos"]
    return videos
