# TubeCast

![License](http://img.shields.io/:license-mit-blue.svg?style=flat)

![fanart](https://github.com/eflorit/script.tubecast/blob/matrix/resources/img/fanart.jpg?raw=true)

### What is TubeCast?

TubeCast is a Kodi addon that lets the YouTube mobile application (Android and iOS) cast to Kodi: pick a video on your phone, tap *Cast*, and it plays through Kodi's YouTube addon while your phone acts as the remote. You can play, pause, seek, skip, queue videos and control the device volume, as you would with a Chromecast.

It implements the screen (receiver) side of the DIAL protocol and of YouTube's lounge API. It is deeply inspired by [Leapcast](https://github.com/dz0ny/leapcast) and [GoTubecast](https://github.com/CBiX/gotubecast).

### What it is not

TubeCast is not a full Chromecast implementation **nor will it ever be**. It speaks only enough of the protocol to act as a YouTube screen, and it depends on undocumented endpoints that Google changes without notice.

### Features

* *Device discovery* — the addon answers SSDP multicast queries as a DIAL device, so Kodi appears as a cast target in the YouTube app when the phone is on the same network. It responds to `urn:dial-multiscreen-org:service:dial:1`, `urn:dial-multiscreen-org:device:dial:1`, `upnp:rootdevice` and `ssdp:all`.

* *Manual pairing* — discovery can be turned off in the settings in favour of a pairing code, which also works when the two devices are not on the same network. Run the addon to generate a code and enter it in the YouTube app under *Settings → Watch on TV*.

* *Persistent pairing* — the screen identity is stored in `tubecast.json` in the addon's userdata directory, so a phone that has paired once finds Kodi again after a restart without re-pairing.

* *Self-healing sessions* — lounge sessions are opened when the service starts and rebuilt automatically when they expire or the network drops, with a back-off. A cast arriving while a reconnect is pending wakes it immediately rather than waiting the back-off out.

* *Playback control* — play, pause, stop, seek, next, previous, and queue updates from the phone, with playback state reported back so the phone's scrubber and buttons stay in sync.

* *Volume control* — volume changes on the phone are applied to Kodi, and volume changes in Kodi are reported back to the phone.

* *Either YouTube addon* — plays through [plugin.video.youtube](https://github.com/anxdpanic/plugin.video.youtube) or [Tubed](https://github.com/anxdpanic/plugin.video.tubed), selectable in the settings.

### Requirements

* Kodi 19 (Matrix) or newer.
* `plugin.video.youtube` or `plugin.video.tubed` installed and working — TubeCast only tells it what to play.
* The phone and Kodi on the same network (unless you use manual pairing), with multicast allowed between them. Access point client isolation blocks discovery.

### Installation

> **Versions 1.5.0 and earlier no longer work.** In December 2026 YouTube's lounge API began requiring a *screen id secret*, and rejects any receiver that does not send one with `403 Invalid or missing screen id secret`. Kodi still appears in the cast list, but the phone hangs on *Connecting* forever. Install 1.6.0 or newer.

Clone this branch into Kodi's `addons` directory and restart Kodi:

```sh
# native install
git clone -b fix/cast-v1-screen-id-secret \
    https://github.com/eflorit/script.tubecast.git \
    ~/.kodi/addons/script.tubecast

# flatpak (tv.kodi.Kodi)
git clone -b fix/cast-v1-screen-id-secret \
    https://github.com/eflorit/script.tubecast.git \
    ~/.var/app/tv.kodi.Kodi/data/addons/script.tubecast
```

Kodi's add-on directory differs per packaging — flatpak, snap and native installs each put it somewhere else — so check with `find ~ -maxdepth 7 -type d -name addons` if neither path above exists. Quit Kodi before swapping the directory: it rewrites add-on state on exit and will undo the change.

The dependencies (`script.module.bottle`, `script.module.requests`) come from the official Kodi repository. The simplest way to get them is to install TubeCast from the repository first, then replace the directory with this branch.

### Settings

| Setting | Purpose |
| --- | --- |
| Enable service discovery (SSDP) | Answer SSDP queries. Turn off to use manual pairing only. |
| Verify SSL connections | Validate YouTube's certificate. Leave on unless you are debugging through a proxy. |
| Kodi advertisement name (fallback) | Name to advertise when `System.FriendlyName` is unavailable. |
| Playback addon | Whether to play through the YouTube addon or Tubed. |
| Debug SSDP datagrams | Log every SSDP query and reply. |
| Debug youtube cmds | Log every command received from the phone. |
| Debug HTTP requests | Log lounge API request and response bodies. |

### Troubleshooting

The important events are logged at *info* level, so Kodi's debug logging is **not** needed to see whether the addon is healthy. A working startup looks like this:

```
TubeCast starting (device 'Kodi')
DIAL server listening on port 54321
obtained a new screen id (secret: yes)
lounge session established
```

`secret: yes` confirms the screen id secret is in play. Casting then logs `DIAL launch requested` → `pairing code registered` → `remote connected`.

If the phone hangs on *Connecting*:

* **No TubeCast lines at all** — the addon is not running, or an older copy is being loaded from a different directory.
* **The log goes silent after having worked** — the session died and is not coming back. Errors are logged, so silence is the interesting signal.
* **`no lounge session after 20s, cannot pair`** — discovery and the launch request worked, but the connection to YouTube did not. Check network access to `www.youtube.com`.
* **Nothing appears in the cast list, but the log shows a session** — discovery, not the addon. Check the firewall (UDP 1900 plus the DIAL port from the log) and that the access point is not isolating clients.

### Development

Run the test suite:

```sh
pip install -r test-requirements.txt
pytest
```

The tests stub Kodi, so no Kodi installation is needed. The stubs deliberately mirror Kodi's quirks — `Monitor.waitForAbort` treats a timeout of `0` as *no timeout* and blocks, for instance — because code that works against a friendlier mock can still hang in the real thing.

To exercise the whole stack outside Kodi:

```sh
python3 tools/standalone.py --check   # is the YouTube lounge API reachable?
python3 tools/standalone.py           # run the addon, logging everything
python3 tools/standalone.py --pair    # print a manual pairing code
```

`tools/standalone.py` runs the real DIAL server, SSDP responder and lounge client against a stubbed Kodi, printing every request, every command from the phone and the URL Kodi would have been asked to play. Run it on a machine on the same network as the phone and cast to it. It is excluded from the packaged addon.

### Errors and issues

For problems with this fork, open an [issue here](https://github.com/eflorit/script.tubecast/issues). For the addon in general, support is provided via the forum thread in [Kodi's Forums](https://forum.kodi.tv/showthread.php?tid=329153) or on the [upstream repository](https://github.com/enen92/script.tubecast). If you obtained this addon from third party communities ask them for help.

### Translations

You can help translating this addon at [Kodi's weblate](https://kodi.weblate.cloud/projects/kodi-add-ons-scripts/script-tubecast/)

### Notes

- The lounge protocol is undocumented and Google changes it without warning. December 2026's screen id secret is the most recent example and broke every receiver that did not send one. If casting breaks again, `tools/standalone.py --check` is the quickest way to see what the API is now complaining about.
- Deleting `tubecast.json` from the addon's userdata directory forces a fresh screen registration. Phones that paired before will have to pair again.
- TubeCast uses the `System.FriendlyName` infolabel for the name advertised to the YouTube application. On some systems this value is not available, and the `Kodi advertisement name (fallback)` setting is used instead.

### License

The addon borrows a part of the code (SSDP) from Leapcast, hence it is licensed as MIT.
