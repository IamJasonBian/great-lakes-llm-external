# ios-dist: over-the-air iOS installs over Tailscale

Build a dev-signed (or Ad Hoc) iOS app on a build machine, publish it to a tailnet-only install store,
and Taildrop the store's link to a phone. No cable, no `devicectl`, no disk image.

```
BUILD MACHINE ──build + rsync──► STORE  (Go server behind tailscale serve :8443/ota)
   │                                ▲      │
   │ Taildrop link                  │ ACK  │ page + app.ipa
   ▼                                │      ▼
 IPHONE ────────────────────────────┴──────┘
```

| Path | What |
|---|---|
| `taildrop/taildrop.sh` | Build, package (`app.ipa`, `icon.png`, `meta.json`), publish to the store over rsync, Taildrop the link |
| `taildrop/server/` | The store (Go, stdlib only): install page, per-tap manifests, install-attempt tracking, launch ACKs, on-site phone registration, deploy history. `go test ./...` |
| `taildrop/ascreg/` | Registers phone UDIDs with your App Store Connect team via the ASC API |
| `taildrop/register-watch.sh` | On the build machine: rebuild every app in `apps.conf` when a new phone registers |
| `taildrop/client/TaildropAck.swift` | Drop-in for apps: reports launches so the store can mark installs `installed` |

## Setup

**Store host** (any always-on Mac on the tailnet):

```sh
cd taildrop/server && go build -o ~/taildrop/server . && cp run.sh ~/taildrop/
TD_BASE=https://<store>.<tailnet>.ts.net:8443/ota nohup ~/taildrop/run.sh >> ~/taildrop/server.log 2>&1 &
tailscale serve --bg --https=8443 --set-path /ota http://127.0.0.1:8799
```

For boot-time start, fill in `server/com.greatlakes.taildrop.plist.example` and install it as a LaunchDaemon.

**Build machine**: Xcode, Go, `xcodegen` (if your projects use it), ImageMagick (fallback icons), the Tailscale
CLI, and an App Store Connect API key in `~/.appstoreconnect/` (`issuer_id` + `private_keys/AuthKey_<kid>.p8`).

```sh
export TD_SERVER=<ssh-alias-of-store> TD_HOST=<store>.<tailnet>.ts.net
taildrop/taildrop.sh <tailnet-phone> <project-dir> <scheme> <bundle-id> [xcodebuild args...]
taildrop/taildrop.sh - <project-dir> <scheme> <bundle-id>     # publish only, no Taildrop
```

Options: `UDID=<udid>` fails the run if the profile lacks that phone; `ACK=1` marks the app as including
`TaildropAck.swift`; `SIGN=release-testing` archives Release and exports Ad Hoc (the first export creates the
team's Apple Distribution certificate).

## Install status

Each Install tap is one attempt; the store applies the deadlines and logs every state change to
`events.jsonl` under its root: `installing → downloaded → installed`, or `failed.download` (no traffic 45 s),
`failed.launch` (ACK app, no launch in 3 min), `failed.unreachable` (page only). All codes and their triggers
are in `server/codes.go`. `installed` needs the app to include `client/TaildropAck.swift` with `OTABaseURL`
set in its Info.plist, and the build run with `ACK=1`.

## New phones, on site

The install page has "Register this iPhone →": it serves `register.mobileconfig` (Profile Service), iOS posts
the UDID to `/ota/api/enroll`, and the phone shows as `pending`. `register-watch.sh` on the build machine sees it,
`taildrop.sh` registers it with the team through `ascreg` and rebuilds every app in `apps.conf`
(copy `apps.conf.example`), then the watcher marks the phone `ready`.

## Gotchas

- Xcode reuses cached team profiles that lack newly registered phones; `taildrop.sh` parks profiles older than
  a day in `~/pp-old` so a fresh one is fetched.
- Taildrop only reaches devices on the build machine's *active* tailnet.
- Reinstalls replace the app in place (same bundle id + team keep data); each build gets a fresh `CFBundleVersion`.
- On the phone, open the link in Safari with Tailscale on. For "Untrusted Developer", trust the team in
  Settings → General → VPN & Device Management.
