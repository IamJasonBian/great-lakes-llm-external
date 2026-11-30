# A30 Console for iOS

A native SwiftUI client for the GPU node console (`console/server.py`): live GPU readings and history charts,
the model panel, and the terminal (SwiftTerm over the console's `/api/term` socket).

| Path | What |
|---|---|
| `A30Kit/` | Swift package with everything that is not a view: API models, status rules, history maths, the terminal socket, Keychain cookie store. `swift test` runs on macOS without Xcode. `swift run a30-smoke <server>` checks a live console. |
| `App/Sources/` | SwiftUI app (GPU, Model, Terminal, Settings screens). Depends on `A30Kit` and [SwiftTerm](https://github.com/migueldeicaza/SwiftTerm). |

## Configure

No addresses are built in. Set these in the app target's Info.plist:

| Key | Type | What |
|---|---|---|
| `A30ConsoleServers` | Array of `{name, url}` | Server presets shown in Settings, e.g. `{name: "Tailnet", url: "http://gpu-node:9310"}` and `{name: "Public link", url: "https://gpu-node.<tailnet>.ts.net"}`. Falls back to `http://localhost:9310`. |
| `OTABaseURL` | String (optional) | An OTA install server. Debug builds report launches to `<OTABaseURL>/api/ack`, and Settings links to the installs page. |
| `NSAppTransportSecurity` › `NSAllowsArbitraryLoads` or per-host exceptions | Dict | Needed for plain `http://` tailnet addresses. |

People can add more servers in Settings at run time.

## Build

1. In Xcode, create an iOS 17+ App target and add `App/Sources/`.
2. Add the local package `A30Kit/` and the SwiftTerm package; link both to the target.
3. Set the Info.plist keys above, a bundle identifier and your signing team.
