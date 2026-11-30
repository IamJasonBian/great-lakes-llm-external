#!/bin/zsh
# Run as: sudo zsh studio/ops/tailscaled-install.sh   (switches this Mac from Tailscale.app to boot-time tailscaled)
# TS_HOSTNAME sets the tailnet name (default great-lakes); FUNNEL_TARGET is what Funnel serves (default Open WebUI).
set -euo pipefail
U=${SUDO_USER:?run with sudo}
H=$(dscl . -read /Users/$U NFSHomeDirectory | awk '{print $2}')
TS_HOSTNAME=${TS_HOSTNAME:-great-lakes}
FUNNEL_TARGET=${FUNNEL_TARGET:-http://127.0.0.1:3000}
echo "== stop Tailscale.app + its login autostart (app kept for rollback)"
sudo -u $U osascript -e "quit app \"Tailscale\"" 2>/dev/null || true
sudo -u $U defaults write io.tailscale.ipn.macsys TailscaleStartOnLogin -bool false
echo "== install binaries + LaunchDaemon"
install -m 755 $H/go/bin/tailscale /usr/local/bin/tailscale
$H/go/bin/tailscaled install-system-daemon
sleep 3
launchctl print system/com.tailscale.tailscaled | grep -E "state|path" | head -3
echo "== bring up (open the URL it prints)"
/usr/local/bin/tailscale --socket=/var/run/tailscaled.socket up --hostname=$TS_HOSTNAME --accept-dns=false --advertise-exit-node
/usr/local/bin/tailscale --socket=/var/run/tailscaled.socket status | head -5
echo "== restore Funnel: https://$TS_HOSTNAME.<your-tailnet>.ts.net/ -> $FUNNEL_TARGET"
/usr/local/bin/tailscale --socket=/var/run/tailscaled.socket funnel --bg $FUNNEL_TARGET
/usr/local/bin/tailscale --socket=/var/run/tailscaled.socket funnel status
