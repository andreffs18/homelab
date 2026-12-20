# /// script
# requires-python = ">=3.11"
# dependencies = ["aiohttp"]
# ///
# Script run by the "ping-nodes" sidecar in the matter-server pod.
# Every INTERVAL seconds it pings the commissioned nodes the server currently marks as unavailable,
# so they re-establish their subscriptions sooner instead of waiting out the resubscribe backoff
# (typically after a Matter server restart). Healthy nodes are never pinged and nothing is logged
# when every node is available. It logs, per node, how long it has been down and what the ping said,
# and flags "ACTION" once a node has failed FAILS_BEFORE_ACTION cycles in a row (likely needs a power cycle).
#
# Run it by hand with uv (reads the dependencies from the block above), pointing at a node running matter-server:
#   MATTER_URL=ws://<node-ip>:5580/ws uv run ping_matter_nodes.py
import asyncio
import os
import time

import aiohttp

URL = os.environ.get("MATTER_URL", "ws://localhost:5580/ws")  # override to run it from your machine
FIRST_DELAY = 30
INTERVAL = 120
FAILS_BEFORE_ACTION = 3
# Basic Information cluster (0x28): attribute 5 = NodeLabel, 3 = ProductName, 1 = VendorName
LABEL_ATTRIBUTES = ("0/40/5", "0/40/3")


def describe(node):
    attributes = node.get("attributes", {})
    label = next((attributes[key] for key in LABEL_ATTRIBUTES if attributes.get(key)), "?")
    vendor = attributes.get("0/40/1")
    return f"{label} [{vendor}]" if vendor else str(label)


def duration(seconds):
    minutes = int(seconds // 60)
    return f"{minutes}m" if minutes < 120 else f"{minutes // 60}h{minutes % 60:02d}m"


async def call(ws, message_id, command, **args):
    await ws.send_json({"message_id": str(message_id), "command": command, "args": args})
    while True:
        reply = await ws.receive_json()
        if reply.get("message_id") == str(message_id):
            if "error_code" in reply:
                raise RuntimeError(reply.get("details", reply["error_code"]))
            return reply.get("result", {})


async def check(ws, down):
    """down maps node_id -> {"since": epoch, "fails": consecutive failed pings} across cycles."""
    message_id = 1
    nodes = await call(ws, message_id=message_id, command="get_nodes")
    now = time.time()

    for node in nodes:
        if node.get("available") and node["node_id"] in down:
            state = down.pop(node["node_id"])
            print(
                f"BACK ONLINE node {node['node_id']} ({describe(node=node)}) after {duration(now - state['since'])}"
                f" and {state['fails']} failed ping(s)",
                flush=True,
            )

    unavailable = [node for node in nodes if not node.get("available")]
    for node in sorted(unavailable, key=lambda item: item["node_id"]):
        node_id = node["node_id"]
        state = down.setdefault(node_id, {"since": now, "fails": 0})
        message_id += 1
        try:
            result = await asyncio.wait_for(
                call(ws, message_id=message_id, command="ping_node", node_id=node_id),
                timeout=30,
            )
            detail = ", ".join(f"{ip}={'up' if up else 'down'}" for ip, up in result.items()) or "no addresses known"
            answered = any(result.values())
        except Exception as error:
            detail, answered = f"ping error: {error!r}", False

        name = f"node {node_id} ({describe(node=node)})"
        down_for = duration(now - state["since"])
        if answered:
            state["fails"] = 0
            print(f"PING OK  {name}: unavailable {down_for} but answers ({detail}); waiting for resubscribe", flush=True)
            continue
        state["fails"] += 1
        if state["fails"] >= FAILS_BEFORE_ACTION:
            print(
                f"ACTION   {name}: unreachable for {down_for}, {state['fails']} failed pings in a row ({detail})."
                " Check power/battery, power-cycle it, then check Wi-Fi/Thread range.",
                flush=True,
            )
        else:
            print(f"PING FAIL {name}: unavailable {down_for}, failed ping #{state['fails']} ({detail})", flush=True)

    if unavailable:
        print(f"summary: {len(nodes) - len(unavailable)}/{len(nodes)} nodes available", flush=True)


async def main():
    down = {}
    delay = FIRST_DELAY
    while True:
        await asyncio.sleep(delay)
        delay = INTERVAL
        try:
            async with aiohttp.ClientSession() as session:
                async with session.ws_connect(URL) as ws:
                    await ws.receive_json()  # server hello
                    await check(ws=ws, down=down)
        except Exception as error:
            print(f"matter server not reachable: {error!r}", flush=True)
            delay = 10


asyncio.run(main())
