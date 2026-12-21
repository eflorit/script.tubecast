# -*- coding: utf-8 -*-
"""Session handling in the lounge client."""
import time

import pytest
import requests

from resources.lib.tubecast.youtube.lounge import LoungeSession
from resources.lib.tubecast.youtube.utils import Command


class FakeResponse(object):
    def __init__(self, status_code=200, text=""):
        self.status_code = status_code
        self.text = text


@pytest.fixture
def session():
    received = []
    lounge = LoungeSession("device-id", "Kodi", "kodi-tubecast",
                           on_command=received.append)
    lounge.received = received
    return lounge


def test_dispatch_picks_up_the_session_ids(session):
    session._dispatch(Command(0, "c", ("sid-value", "", 8)))
    session._dispatch(Command(1, "S", "gsession-value"))

    assert session.params.sid == "sid-value"
    assert session.params.gsessionid == "gsession-value"
    assert session.params.established
    # Protocol level commands are not forwarded.
    assert session.received == []


def test_dispatch_forwards_commands_and_tracks_aid(session):
    session._dispatch(Command(0, "c", ("sid", "", 8)))
    session._dispatch(Command(1, "S", "gsession"))
    session._dispatch(Command(5, "getNowPlaying", None))

    assert session.received == [Command(5, "getNowPlaying", None)]
    assert session.params.aid == 5


def test_replayed_commands_are_ignored(session):
    session._dispatch(Command(0, "c", ("sid", "", 8)))
    session._dispatch(Command(1, "S", "gsession"))
    session._dispatch(Command(9, "pause", None))
    session.received.clear()

    # After a reconnect the server replays everything from AID onwards.
    session._dispatch(Command(9, "pause", None))
    session._dispatch(Command(7, "pause", None))
    assert session.received == []

    session._dispatch(Command(10, "pause", None))
    assert len(session.received) == 1


def test_noop_keepalives_are_swallowed(session):
    session._dispatch(Command(0, "c", ("sid", "", 8)))
    session._dispatch(Command(1, "S", "gsession"))
    session._dispatch(Command(4, "noop", None))
    assert session.received == []


def test_a_failing_handler_does_not_kill_the_session(session):
    def boom(cmd):
        raise RuntimeError("boom")

    session.on_command = boom
    session._dispatch(Command(0, "c", ("sid", "", 8)))
    session._dispatch(Command(1, "S", "gsession"))
    session._dispatch(Command(5, "pause", None))  # must not raise
    assert session.params.aid == 5


def _establish(session):
    session._dispatch(Command(0, "c", ("sid", "", 8)))
    session._dispatch(Command(1, "S", "gsession"))
    session._established.set()


def test_send_is_skipped_without_a_session(session):
    assert session.send("nowPlaying", {"state": "1"}) is False


def test_send_posts_the_message(session, monkeypatch):
    _establish(session)
    calls = []

    def fake_post(url, data=None, **kwargs):
        calls.append((url, data))
        return FakeResponse(200)

    monkeypatch.setattr(session.session, "post", fake_post)
    assert session.send("onStateChange", {"state": "1", "currentTime": "5"}) is True

    url, data = calls[0]
    assert data["req0__sc"] == "onStateChange"
    assert data["req0_state"] == "1"
    assert data["req0_currentTime"] == "5"
    assert data["count"] == "1"
    assert data["ofs"] == "1"


def test_send_retries_connection_errors(session, monkeypatch):
    _establish(session)
    attempts = []

    def fake_post(url, data=None, **kwargs):
        attempts.append(url)
        if len(attempts) < 3:
            raise requests.ConnectionError("nope")
        return FakeResponse(200)

    monkeypatch.setattr(session.session, "post", fake_post)
    assert session.send("nowPlaying") is True
    assert len(attempts) == 3


def test_an_expired_session_is_dropped_so_it_gets_rebuilt(session, monkeypatch):
    """A rejected SID has to invalidate the session, not just fail the send."""
    _establish(session)
    monkeypatch.setattr(session.session, "post",
                        lambda url, data=None, **kwargs: FakeResponse(400, "Unknown SID"))

    assert session.send("nowPlaying") is False
    assert session.established is False


def test_every_send_uses_a_fresh_request_id(session, monkeypatch):
    _establish(session)
    rids = []

    def fake_post(url, data=None, **kwargs):
        rids.append(url.split("RID=")[1].split("&")[0])
        return FakeResponse(200)

    monkeypatch.setattr(session.session, "post", fake_post)
    for _ in range(3):
        session.send("nowPlaying")

    assert len(set(rids)) == 3


def test_the_session_opens_as_soon_as_both_ids_arrive(session, monkeypatch):
    """The bind response usually asks for the state in the same breath.

    Marking the session established only after the whole response had been
    processed meant that first reply was dropped.
    """
    sent = []
    monkeypatch.setattr(session.session, "post",
                        lambda url, data=None, **kwargs: sent.append(data) or FakeResponse(200))

    def on_command(cmd):
        if cmd.name == "getNowPlaying":
            session.send("nowPlaying", {"state": "4"})

    session.on_command = on_command

    # Exactly the shape of a real bind response.
    session._dispatch(Command(0, "c", ("sid", "", 8)))
    session._dispatch(Command(1, "S", "gsession"))
    assert session.established

    session._dispatch(Command(3, "getNowPlaying", None))
    assert [d["req0__sc"] for d in sent] == ["nowPlaying"]


def test_screen_id_response_json_with_secret():
    from resources.lib.tubecast.youtube.lounge import LoungeSession

    body = '{"screenId":"abc","screenIdSecret":"c2VjcmV0"}'
    assert LoungeSession._parse_screen_id(body) == ("abc", "c2VjcmV0")


def test_screen_id_response_plain_text_is_still_accepted():
    from resources.lib.tubecast.youtube.lounge import LoungeSession

    assert LoungeSession._parse_screen_id("vc3ir2kbagc4oju42h1th6prhp\n") == (
        "vc3ir2kbagc4oju42h1th6prhp", None)


def test_screen_id_response_empty():
    from resources.lib.tubecast.youtube.lounge import LoungeSession

    assert LoungeSession._parse_screen_id("") == (None, None)


def test_the_screen_id_secret_is_sent_with_every_bind_request(session):
    """Without it the lounge service answers 403 and the phone never connects."""
    session.params.screen_id_secret = "the-secret"

    for query in (session.params.init_session(),
                  session.params.send_message(),
                  session.params.rpc()):
        assert query["screenIdSecret"] == "the-secret"
        assert query["enforce_screen_id_secret_validation"] == "true"


def test_no_secret_means_no_secret_params(session):
    session.params.screen_id_secret = None
    assert "screenIdSecret" not in session.params.init_session()


# --------------------------------------------------------------------------
# session resilience
# --------------------------------------------------------------------------

def test_a_transient_network_error_keeps_the_screen_id(session, monkeypatch):
    """Regenerating the screen id un-pairs every phone.

    It must happen only when YouTube actually refuses the credentials, never
    because the network blipped.
    """
    session.screen_id = "stored-screen-id"
    session.screen_id_secret = "stored-secret"

    generated = []
    monkeypatch.setattr(session, "_generate_screen_id",
                        lambda: generated.append(1))
    monkeypatch.setattr(session, "_get_lounge_token",
                        lambda: (_ for _ in ()).throw(requests.ConnectionError("wifi")))

    with pytest.raises(requests.ConnectionError):
        session._begin()

    assert generated == []
    assert session.screen_id == "stored-screen-id"


def test_refused_credentials_are_replaced(session, monkeypatch):
    from resources.lib.tubecast.youtube.lounge import LoungeAuthError

    session.screen_id = "stale-screen-id"
    calls = []

    def regenerate():
        calls.append(1)
        session.screen_id = "fresh-screen-id"
        session.screen_id_secret = "fresh-secret"

    monkeypatch.setattr(session, "_generate_screen_id", regenerate)

    tokens = []
    monkeypatch.setattr(session, "_get_lounge_token", lambda: tokens.append(1) or "token")

    binds = []

    def fake_bind():
        binds.append(1)
        if len(binds) == 1:
            raise LoungeAuthError("Invalid or missing screen id secret")
        session.params.sid = "sid"
        session.params.gsessionid = "gsession"

    monkeypatch.setattr(session, "_bind", fake_bind)

    session._begin()

    assert calls == [1]
    assert session.screen_id == "fresh-screen-id"
    assert session.params.screen_id_secret == "fresh-secret"
    assert session.established


def test_an_auth_failure_on_bind_is_classified_as_such(session, monkeypatch):
    from resources.lib.tubecast.youtube.lounge import LoungeAuthError

    session.params.lounge_id_token = "token"
    monkeypatch.setattr(
        session.session, "post",
        lambda url, data=None, **kwargs: FakeResponse(
            403, "Invalid or missing screen id secret."))

    with pytest.raises(LoungeAuthError):
        session._bind()


def test_wait_returns_immediately_once_stopped(session):
    import time

    session._stop.set()
    started = time.monotonic()
    assert session._wait(30) is True
    assert time.monotonic() - started < 1


def test_wait_also_watches_the_kodi_abort_flag(session):
    import time

    session._should_stop = lambda: True  # Kodi is shutting down
    started = time.monotonic()
    assert session._wait(30) is True
    assert time.monotonic() - started < 2


def test_wait_never_blocks_on_the_abort_check(session):
    """Regression: the abort check must not be a blocking call.

    This was a sleep callable polled with a timeout of 0, but Kodi's
    Monitor.waitForAbort reads 0 as "no timeout" and blocks until Kodi exits.
    The session thread wedged on its first reconnect back-off: no session, no
    log output, and every later cast stuck on "Connecting".
    """
    import xbmc

    session._should_stop = xbmc.Monitor().abortRequested
    started = time.monotonic()
    assert session._wait(0.2) is False
    assert time.monotonic() - started < 2


def test_a_reconnect_can_be_requested_immediately(session):
    import threading
    import time

    done = threading.Event()
    result = []

    def wait():
        result.append(session._wait(30))
        done.set()

    threading.Thread(target=wait, daemon=True).start()
    time.sleep(0.1)
    session.request_reconnect()

    assert done.wait(3), "request_reconnect did not cut the back-off short"
    assert result == [False]


def test_stop_keeps_the_thread_reference_if_it_will_not_die(session, monkeypatch):
    """start() must not create a second thread onto the same BindParams."""
    import threading

    import resources.lib.tubecast.youtube.lounge as lounge
    monkeypatch.setattr(lounge, "STOP_JOIN_TIMEOUT", 0.1)

    blocked = threading.Event()
    session._thread = threading.Thread(target=blocked.wait, daemon=True)
    session._thread.start()
    original = session._thread

    session._stop.set()
    thread = session._thread
    thread.join(timeout=0)  # still alive

    session.stop()
    try:
        assert session._thread is original
        session.start()
        assert session._thread is original  # no second thread
    finally:
        blocked.set()


def test_ofs_and_rid_stay_in_step_under_concurrency(session, monkeypatch):
    """A lower ofs on a later RID makes the server drop the message."""
    import threading

    observed = []

    def fake_post(url, data=None, **kwargs):
        observed.append((int(url.split("RID=")[1].split("&")[0]), int(data["ofs"])))
        return FakeResponse(200)

    _establish(session)
    monkeypatch.setattr(session.session, "post", fake_post)

    threads = [threading.Thread(target=session.send, args=("nowPlaying",))
               for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    by_rid = sorted(observed)
    assert [ofs for _, ofs in by_rid] == sorted(ofs for _, ofs in by_rid)


def test_a_long_poll_that_ends_at_once_does_not_become_a_busy_loop(session, monkeypatch):
    """A session that keeps closing immediately must back off, not spin.

    Without this the thread re-opened the long poll millions of times a
    second, flooding youtube.com and pegging a core.
    """
    import threading
    import time

    import resources.lib.tubecast.youtube.lounge as lounge
    monkeypatch.setattr(lounge, "RECONNECT_DELAYS", (0.05,))

    listens = []
    monkeypatch.setattr(session, "_begin", lambda: session._established.set())
    monkeypatch.setattr(session, "_listen", lambda: listens.append(time.monotonic()))

    thread = threading.Thread(target=session._run, daemon=True)
    thread.start()
    time.sleep(0.5)
    session._stop.set()
    thread.join(timeout=5)

    # ~10 expected at a 50ms back-off; the bug produced millions.
    assert 1 <= len(listens) <= 40, len(listens)


def test_the_session_recovers_after_repeated_failures(session, monkeypatch):
    """The whole point of the back-off: it must come back, not give up."""
    import threading

    import resources.lib.tubecast.youtube.lounge as lounge
    monkeypatch.setattr(lounge, "RECONNECT_DELAYS", (0.05,))

    attempts = []

    def flaky_begin():
        attempts.append(1)
        if len(attempts) < 3:
            raise requests.ConnectionError("network down")
        session._established.set()

    monkeypatch.setattr(session, "_begin", flaky_begin)
    monkeypatch.setattr(session, "_listen", lambda: time.sleep(0.05))

    thread = threading.Thread(target=session._run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 5
        while not session.established and time.monotonic() < deadline:
            time.sleep(0.02)

        assert session.established, "session never recovered"
        assert len(attempts) >= 3
    finally:
        session._stop.set()
        thread.join(timeout=5)


def test_a_wedged_abort_check_cannot_stall_recovery(session, monkeypatch):
    """End to end guard for the real-world failure.

    With the Kodi-accurate mock, a should_stop that blocks would hang the
    session thread here exactly as it did on the user's box.
    """
    import threading

    import xbmc
    import resources.lib.tubecast.youtube.lounge as lounge
    monkeypatch.setattr(lounge, "RECONNECT_DELAYS", (0.05,))

    session._should_stop = xbmc.Monitor().abortRequested

    calls = []

    def begin():
        calls.append(1)
        if len(calls) < 2:
            raise requests.ConnectionError("blip")
        session._established.set()

    monkeypatch.setattr(session, "_begin", begin)
    monkeypatch.setattr(session, "_listen", lambda: time.sleep(0.05))

    thread = threading.Thread(target=session._run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 5
        while not session.established and time.monotonic() < deadline:
            time.sleep(0.02)

        assert session.established
    finally:
        session._stop.set()
        thread.join(timeout=5)
