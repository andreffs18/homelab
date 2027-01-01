# /// script
# requires-python = ">=3.11"
# dependencies = ["aiohttp"]
# ///
# Script run by the "event-log" sidecar in the matter-server pod.
# Connects to the Matter server like Home Assistant does, subscribes to its event stream and prints
# one line per event, with the node's name, so `kubectl logs` works like HA's activity page:
#   EVENT  node 10 (BILRESA dual button) ep 1 Switch: InitialPress   <- a button press reached the server
#   ATTR   node 26 (KAJPLATS E14) 1/6/0 OnOff = True                 <- an attribute report from a device
#   NODE   node 6 (KAJPLATS E14) available -> False                  <- availability changes
# If a button press shows no EVENT line here, the server never heard it (subscription down or device not sending).
#
# Run it by hand with uv (reads the dependencies from the block above), pointing at a node running matter-server:
#   MATTER_URL=ws://<node-ip>:5580/ws uv run log_matter_events.py
import asyncio
import datetime
import os

import aiohttp

URL = os.environ.get("MATTER_URL", "ws://localhost:5580/ws")  # override to run it from your machine
RETRY_DELAY = 10
# Basic Information cluster (0x28): attribute 5 = NodeLabel, 3 = ProductName
LABEL_ATTRIBUTES = ("0/40/5", "0/40/3")
# Electrical Power (0x90) and Energy (0x91) Measurement clusters: the smart plugs report these every few seconds
# and they drowned out everything else (about 80% of the log). Set IGNORED_CLUSTERS="" to log them again.
IGNORED_CLUSTERS = {int(item) for item in os.environ.get("IGNORED_CLUSTERS", "144,145").split(",") if item}
# Switch cluster (0x3B) event ids, the ones buttons emit
SWITCH_CLUSTER = 59
SWITCH_EVENTS = {
    0: "SwitchLatched",
    1: "InitialPress",
    2: "LongPress",
    3: "ShortRelease",
    4: "LongRelease",
    5: "MultiPressOngoing",
    6: "MultiPressComplete",
}


def log(kind, text):
    now = datetime.datetime.now().isoformat(sep=" ", timespec="milliseconds")
    print(f"{now} {kind:<6} {text}", flush=True)


def label(node):
    attributes = node.get("attributes", {})
    return next((str(attributes[key]) for key in LABEL_ATTRIBUTES if attributes.get(key)), "?")


def remember(nodes, node):
    nodes[node["node_id"]] = {"label": label(node=node), "available": node.get("available")}


def who(nodes, node_id):
    return f"node {node_id} ({nodes.get(node_id, {}).get('label', '?')})"


def handle(nodes, message):
    event, data = message["event"], message["data"]
    if event == "node_event":
        cluster, event_id = data["cluster_id"], data["event_id"]
        if cluster in IGNORED_CLUSTERS:
            return
        what = f"Switch: {SWITCH_EVENTS.get(event_id, event_id)}" if cluster == SWITCH_CLUSTER else f"cluster {cluster} event {event_id}"
        log(kind="EVENT", text=f"{who(nodes=nodes, node_id=data['node_id'])} ep {data['endpoint_id']} {what} data={data.get('data')}")
    elif event == "attribute_updated":
        node_id, path, value = data
        if int(path.split("/")[1]) in IGNORED_CLUSTERS:
            return
        log(kind="ATTR", text=f"{who(nodes=nodes, node_id=node_id)} {path} = {value!r}")
    elif event in ("node_added", "node_updated"):
        previous = nodes.get(data["node_id"], {}).get("available")
        remember(nodes=nodes, node=data)
        if event == "node_added":
            log(kind="NODE", text=f"{who(nodes=nodes, node_id=data['node_id'])} added")
        elif previous != data.get("available"):
            log(kind="NODE", text=f"{who(nodes=nodes, node_id=data['node_id'])} available -> {data.get('available')}")
    elif event == "node_removed":
        log(kind="NODE", text=f"{who(nodes=nodes, node_id=data)} removed")
        nodes.pop(data, None)
    else:
        log(kind="SERVER", text=f"{event} {data}")


async def listen():
    nodes = {}
    async with aiohttp.ClientSession() as session:
        async with session.ws_connect(URL, heartbeat=30) as ws:
            await ws.receive_json()  # server hello
            await ws.send_json({"message_id": "start", "command": "start_listening"})
            async for raw in ws:
                message = raw.json()
                if message.get("message_id") == "start":
                    for node in message.get("result", []):
                        remember(nodes=nodes, node=node)
                    log(kind="SERVER", text=f"listening, {len(nodes)} nodes, {sum(bool(n['available']) for n in nodes.values())} available")
                elif "event" in message:
                    handle(nodes=nodes, message=message)
    log(kind="SERVER", text="connection closed")


async def main():
    while True:
        try:
            await listen()
        except Exception as error:
            log(kind="SERVER", text=f"matter server not reachable: {error!r}")
        await asyncio.sleep(RETRY_DELAY)


asyncio.run(main())
