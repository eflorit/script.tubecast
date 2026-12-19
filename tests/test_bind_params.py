# -*- coding: utf-8 -*-
"""The bind parameters are what the lounge server uses to track a session."""
import json

from resources.lib.tubecast.youtube.bind import (CAPABILITIES, INITIAL_AID,
                                                 RID_MAX, RID_MIN, BindParams)


def make_params():
    return BindParams("device-id", "Kodi (living room)", "kodi-tubecast")


def test_rid_starts_random_and_increments():
    params = make_params()
    assert RID_MIN <= params.rid <= RID_MAX

    first = int(params.init_session()["RID"])
    second = int(params.send_message()["RID"])
    third = int(params.send_message()["RID"])

    # A fixed RID makes the server treat every message as a duplicate of the
    # first one, which is what the previous hardcoded "1337" did.
    assert second == first + 1
    assert third == second + 1


def test_aid_tracks_the_highest_received_command():
    params = make_params()
    assert params.aid == INITIAL_AID

    params.note_received_aid(7)
    assert params.rpc()["AID"] == "7"

    # Out of order / replayed commands must not rewind the counter.
    params.note_received_aid(4)
    assert params.rpc()["AID"] == "7"


def test_init_session_params():
    params = make_params()
    params.lounge_id_token = "token"
    query = params.init_session()

    assert query["device"] == "LOUNGE_SCREEN"
    assert query["capabilities"] == CAPABILITIES
    assert query["mdxVersion"] == "2"
    assert query["CVER"] == "1"
    assert query["loungeIdToken"] == "token"
    assert query["theme"] == "cl"
    # deviceInfo is required by current lounge servers.
    assert json.loads(query["deviceInfo"])["clientName"] == "TVHTML5"
    # No session identifiers exist yet.
    assert "SID" not in query
    assert "gsessionid" not in query


def test_rpc_params_carry_the_session():
    params = make_params()
    params.lounge_id_token = "token"
    params.sid = "sid"
    params.gsessionid = "gsession"
    params.note_received_aid(11)

    query = params.rpc()
    assert query["RID"] == "rpc"
    assert query["SID"] == "sid"
    assert query["gsessionid"] == "gsession"
    assert query["AID"] == "11"
    assert query["TYPE"] == "xmlhttp"
    assert query["CI"] == "0"
    # deviceInfo and CVER belong to the init request only.
    assert "deviceInfo" not in query
    assert "CVER" not in query


def test_zx_changes_per_request():
    params = make_params()
    assert params.rpc()["zx"] != params.rpc()["zx"]


def test_established_and_reset():
    params = make_params()
    assert not params.established

    params.sid = "sid"
    params.gsessionid = "gsession"
    params.lounge_id_token = "token"
    params.note_received_aid(42)
    assert params.established

    params.reset()
    assert not params.established
    assert params.lounge_id_token is None
    assert params.aid == INITIAL_AID


def test_ofs_increments():
    params = make_params()
    assert [params.next_ofs() for _ in range(3)] == [1, 2, 3]


def test_initial_bind_commands_are_not_mistaken_for_replays():
    """The first bind response carries commands 0-3.

    AID is reported as 3 on a fresh session, so deduplicating against it
    swallowed loungeStatus and the first getNowPlaying.
    """
    params = make_params()

    assert not params.seen(0)
    assert not params.seen(2)
    assert not params.seen(3)
    assert params.rpc()["AID"] == "3"

    params.note_received_aid(3)
    assert params.seen(3)
    assert not params.seen(4)


def test_seen_after_a_reconnect():
    params = make_params()
    params.note_received_aid(42)
    assert params.seen(42)

    params.reset()
    assert not params.seen(42)
