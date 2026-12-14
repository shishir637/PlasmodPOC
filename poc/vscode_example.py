# pyplasmod example from the Plasmod docs, plus a search to confirm the event was stored.
# Run inside Docker (Windows blocks python.exe/pip.exe on this laptop):
#   docker run --rm --network container:NAME -v "${PWD}\poc:/poc" python:3.12-slim sh -c "pip install -q -U pyplasmod && python /poc/vscode_example.py"
import json
import time

from pyplasmod import EasyPlasmod

with EasyPlasmod(base_url="http://127.0.0.1:9091") as client:
    # Check server health
    print("health:", client.health())  # {"status": "ok"}

with EasyPlasmod(base_url="http://127.0.0.1:19530") as client:
    # Ingest an observation event
    ack = client.ingest_event({
        "event_type": "observation",
        "workspace_id": "my-agent",
        "payload": {
            "text": "The user prefers dark mode and uses Python for development.",
            "source": "user_preferences",
        },
    })
    print("ingest ack:", json.dumps(ack, indent=2, default=str))

    time.sleep(0.5)  # allow for non-strict visibility

    # Read it back
    result = client.search(query_text="dark mode preference", workspace_id="my-agent", top_k=3)
    print("objects found:", len(result.get("objects") or []))
    print(json.dumps(result.get("objects"), indent=2, default=str)[:2000])
