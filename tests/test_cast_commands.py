# -*- coding: utf-8 -*-
"""Commands coming from the phone, and the state reported back."""
import pytest

from resources.lib.tubecast.youtube.player import STATUS_LOADING, STATUS_STOPPED
from resources.lib.tubecast.youtube.utils import Command


@pytest.fixture
def app(youtube_app):
    from resources.lib.tubecast.youtube.player import CastPlayer

    youtube_app.player = CastPlayer(cast=youtube_app)
    youtube_app.has_client = True
    return youtube_app


def cmd(name, data=None):
    return Command(1, name, data)


SET_PLAYLIST = {
    "listId": "RDlist",
    "videoIds": "aaa,bbb,ccc",
    "currentIndex": "0",
    "currentTime": "0",
    "ctt": "token",
}


def test_set_playlist_starts_playback(app):
    app.handle_cmd(cmd("setPlaylist", SET_PLAYLIST))

    assert app.state.playlist == ["aaa", "bbb", "ccc"]
    assert app.state.video_id == "aaa"
    assert app.player.played == [
        "plugin://plugin.video.youtube/play/?video_id=aaa&seek=0.0"]


def test_next_and_previous_walk_the_playlist(app):
    app.handle_cmd(cmd("setPlaylist", SET_PLAYLIST))

    app.handle_cmd(cmd("next"))
    assert app.state.video_id == "bbb"

    app.handle_cmd(cmd("next"))
    assert app.state.video_id == "ccc"

    # Already at the end: nothing happens.
    played = len(app.player.played)
    app.handle_cmd(cmd("next"))
    assert app.state.video_id == "ccc"
    assert len(app.player.played) == played

    app.handle_cmd(cmd("previous"))
    assert app.state.video_id == "bbb"


def test_update_playlist_clearing_the_queue_stops_playback(app):
    app.handle_cmd(cmd("setPlaylist", SET_PLAYLIST))
    assert app.player.isPlaying()

    app.handle_cmd(cmd("updatePlaylist", {"videoIds": ""}))
    assert not app.state.has_playlist
    assert not app.player.isPlaying()


def test_update_playlist_clamps_the_index(app):
    app.handle_cmd(cmd("setPlaylist", SET_PLAYLIST))
    app.handle_cmd(cmd("next"))
    app.handle_cmd(cmd("next"))  # index 2

    app.handle_cmd(cmd("updatePlaylist", {"videoIds": "aaa,bbb"}))
    assert app.state.playlist_index == 1


def test_seek_reports_loading_then_seeks(app):
    app.handle_cmd(cmd("setPlaylist", SET_PLAYLIST))
    app.player._total_time = 300.0
    app.session.sent.clear()

    app.handle_cmd(cmd("seekTo", {"newTime": "42.7"}))

    payload = app.session.payload("onStateChange")
    assert payload["state"] == str(STATUS_LOADING)
    assert payload["currentTime"] == "43"
    assert app.player.getTime() == 43


def test_malformed_seek_is_ignored(app):
    app.handle_cmd(cmd("setPlaylist", SET_PLAYLIST))
    app.session.sent.clear()
    app.handle_cmd(cmd("seekTo", {"newTime": "not-a-number"}))
    assert app.session.sent == []


def test_set_volume_applies_and_echoes(app, mocker):
    mocker.patch("resources.lib.tubecast.youtube.kodibrigde.get_kodi_volume",
                 return_value=30)
    set_volume = mocker.patch(
        "resources.lib.tubecast.youtube.kodibrigde.set_kodi_volume")

    app.handle_cmd(cmd("setVolume", {"volume": "55", "delta": "25"}))

    set_volume.assert_called_once_with(55)
    assert app.session.payload("onVolumeChanged")["volume"] == "55"


def test_set_volume_to_the_current_value_does_not_touch_kodi(app, mocker):
    mocker.patch("resources.lib.tubecast.youtube.kodibrigde.get_kodi_volume",
                 return_value=30)
    set_volume = mocker.patch(
        "resources.lib.tubecast.youtube.kodibrigde.set_kodi_volume")

    app.handle_cmd(cmd("setVolume", {"volume": "30"}))
    set_volume.assert_not_called()


def test_get_now_playing_includes_the_playlist(app):
    app.handle_cmd(cmd("setPlaylist", SET_PLAYLIST))
    app.player._total_time = 120.0
    app.session.sent.clear()

    app.handle_cmd(cmd("getNowPlaying"))

    payload = app.session.payload("nowPlaying")
    assert payload["videoId"] == "aaa"
    assert payload["listId"] == "RDlist"
    assert payload["currentIndex"] == "0"
    assert payload["ctt"] == "token"
    assert payload["duration"] == "120"
    assert payload["cpn"]


def test_has_previous_next_is_reported(app):
    app.handle_cmd(cmd("setPlaylist", SET_PLAYLIST))
    app.session.sent.clear()
    app.handle_cmd(cmd("getNowPlaying"))

    payload = app.session.payload("onHasPreviousNextChanged")
    assert payload == {"hasPrevious": "false", "hasNext": "true"}


def test_remote_connected_disables_autoplay(app, mocker):
    mocker.patch("resources.lib.tubecast.youtube.kodibrigde.remote_connected")
    app.has_client = False

    app.handle_cmd(cmd("remoteConnected", {"name": "Pixel"}))

    assert app.has_client
    assert app.session.payload("onAutoplayModeChanged") == {"autoplayMode": "DISABLED"}


def test_remote_disconnected_resets_everything(app, mocker):
    mocker.patch("resources.lib.tubecast.youtube.kodibrigde.remote_disconnected")
    app.handle_cmd(cmd("setPlaylist", SET_PLAYLIST))

    app.handle_cmd(cmd("remoteDisconnected", {"name": "Pixel"}))

    assert not app.has_client
    assert not app.state.has_playlist
    assert not app.player.isPlaying()


def test_playback_ended_advances_the_playlist(app):
    app.handle_cmd(cmd("setPlaylist", SET_PLAYLIST))
    app.session.sent.clear()

    app.report_playback_ended()

    assert app.state.video_id == "bbb"
    assert app.session.payload("onStateChange")["state"] == str(STATUS_STOPPED)


def test_playback_ended_on_the_last_video_just_reports(app):
    app.handle_cmd(cmd("setPlaylist", {"listId": "l", "videoIds": "only",
                                       "currentIndex": "0"}))
    app.session.sent.clear()

    app.report_playback_ended()

    assert "nowPlaying" in app.session.names()


def test_unknown_commands_are_ignored(app):
    app.handle_cmd(cmd("someFutureCommand", {"a": "b"}))
    assert app.session.sent == []


def test_each_video_gets_a_new_cpn(app):
    app.handle_cmd(cmd("setPlaylist", SET_PLAYLIST))
    first = app.state.cpn
    app.handle_cmd(cmd("next"))
    assert app.state.cpn != first


def test_an_out_of_range_current_index_is_clamped(app):
    """An index past the end of the list used to poison the whole session.

    video_id raised IndexError from then on, so nowPlaying could never be
    answered again.
    """
    app.handle_cmd(cmd("setPlaylist", {"listId": "l", "videoIds": "aaa",
                                       "currentIndex": "3"}))

    assert app.state.playlist_index == 0
    assert app.state.video_id == "aaa"

    app.session.sent.clear()
    app.handle_cmd(cmd("getNowPlaying"))
    assert app.session.payload("nowPlaying")["videoId"] == "aaa"


def test_an_empty_playlist_leaves_no_index(app):
    app.handle_cmd(cmd("setPlaylist", {"listId": "l", "videoIds": "",
                                       "currentIndex": "0"}))
    assert not app.state.has_playlist
    assert app.state.video_id is None


def test_commands_arriving_after_shutdown_do_not_crash(app):
    """stop() clears the player while the listener may still deliver."""
    app.player = None

    for name, data in (("setPlaylist", SET_PLAYLIST), ("play", None),
                       ("pause", None), ("stopVideo", None), ("next", None),
                       ("previous", None), ("seekTo", {"newTime": "10"}),
                       ("updatePlaylist", {"videoIds": ""})):
        app.handle_cmd(cmd(name, data))  # must not raise


def test_now_playing_without_a_player(app):
    app.player = None
    app.handle_cmd(cmd("getNowPlaying"))
    assert app.session.payload("nowPlaying")["state"] == str(STATUS_STOPPED)
