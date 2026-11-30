#!/usr/bin/env python3
"""Stand-in for the `claude -p` CLI used by claude_wrapper.py.

Reads one stream-json user message from stdin, appends the number of image blocks it held to
$FAKE_CLAUDE_CALLS, and answers per the mode in $FAKE_CLAUDE_MODE_FILE: "ok" or "limit".
"""
import json
import os
import sys

msg = json.loads(sys.stdin.readline())
images = sum(b.get("type") == "image" for b in msg["message"]["content"])
with open(os.environ["FAKE_CLAUDE_CALLS"], "a") as f:
    f.write(f"{images}\n")
mode = open(os.environ["FAKE_CLAUDE_MODE_FILE"]).read().strip()
if mode == "limit":  # verbatim from Open WebUI's log, 11 Nov 17:31
    print(json.dumps({"type": "result", "is_error": True,
                      "result": "You've hit your 5-hour limit · resets 6:10pm (America/Detroit)"}), flush=True)
    sys.exit(1)
text = "a red square" if images else "ok"
print(json.dumps({"type": "stream_event", "event": {"delta": {"type": "text_delta", "text": text}}}), flush=True)
print(json.dumps({"type": "result", "is_error": False, "result": text}), flush=True)
