#!/usr/bin/env python3
"""Full map of this Minecraft server: renders every dimension with uNmINeD into web-1.8/full-map/ and
marks the places players built (a town, a house, a hidden room under the ground, an underwater build).

It runs in the full-map sidecar container (see fullmap.sh). The game web server already serves
web-1.8/, so the result is at /full-map/ with nothing else to deploy. Plain standard library only.

Steps of one run:
  1. download uNmINeD once (cached on the volume, it is never updated by itself),
  2. per dimension whose region files changed since the last run: render it,
  3. scan the overworld for player-made blocks and write the pins (custom.markers.js),
  4. write the landing page full-map/index.html.
Settings (environment): FULLMAP_ROOT, ZOOMIN, UNMINED_CLI (use this renderer instead of downloading one).
"""
import collections
import glob
import gzip
import hashlib
import html
import json
import os
import struct
import subprocess
import sys
import tarfile
import time
import urllib.request
import zlib

ROOT = os.environ.get("FULLMAP_ROOT", "/eaglerX-1.8-server")
SERVER = f"{ROOT}/server-1.8"
OUT = f"{ROOT}/web-1.8/full-map"
TOOLS = f"{ROOT}/tools/unmined"
ZOOMIN = os.environ.get("ZOOMIN", "2")
# The link has no version in it: it is always the current development build. It is downloaded once.
# A plain client name is needed, the site answers 403 to Python's default one.
DOWNLOAD = "https://unmined.net/download/unmined-cli-linux-x64-dev/"

# name, world folder, region folder (relative to it), uNmINeD dimension, extra renderer options
DIMENSIONS = [
    ("overworld", "world", "region", "overworld", []),
    ("nether", "world_nether", "DIM-1/region", "nether", ["--topY=120"]),  # cut below the bedrock ceiling
    ("end", "world_the_end", "DIM1/region", "end", []),
]


def log(message):
    print(f"[full-map {time.strftime('%H:%M:%S')}] {message}", flush=True)


# ---------------------------------------------------------------------------------------- renderer
def ensure_renderer():
    override = os.environ.get("UNMINED_CLI")
    if override:
        return override
    found = glob.glob(f"{TOOLS}/*/unmined-cli")
    if found:
        return found[0]
    log("downloading uNmINeD (once)")
    os.makedirs(TOOLS, exist_ok=True)
    archive = f"{TOOLS}/unmined.tar.gz"
    request = urllib.request.Request(DOWNLOAD, headers={"User-Agent": "fullmap-downloader/1.0"})
    with urllib.request.urlopen(request, timeout=300) as response, open(archive, "wb") as file:
        file.write(response.read())
    with tarfile.open(archive) as tar:
        tar.extractall(TOOLS)
    os.remove(archive)
    cli = glob.glob(f"{TOOLS}/*/unmined-cli")[0]
    os.chmod(cli, 0o755)
    return cli


def region_signature(world_dir, region_dir):
    files = sorted(glob.glob(f"{world_dir}/{region_dir}/*.mca"))
    text = "".join(f"{os.path.basename(f)}:{os.path.getsize(f)}:{int(os.path.getmtime(f))};" for f in files)
    return hashlib.sha1(text.encode()).hexdigest() if files else None


def render(cli, name, world_dir, dimension, extra):
    env = dict(os.environ, DOTNET_BUNDLE_EXTRACT_BASE_DIR="/tmp/dotnet-extract", HOME="/tmp")
    env.setdefault("DOTNET_PROCESSOR_COUNT", "2")
    command = [
        "nice", "-n", "19", cli, "web", "render", f"--world={world_dir}", f"--dimension={dimension}",
        f"--output={OUT}/{name}", "--imageformat=png", f"--zoomin={ZOOMIN}", "-c",
    ] + extra  # png: the jpeg encoder of this build crashes
    started = time.time()
    result = subprocess.run(command, capture_output=True, text=True, env=env)
    lines = (result.stdout + result.stderr).splitlines()
    summary = [l.split(") ", 1)[-1] for l in lines if "Chunks rendered" in l or "Chunks failed" in l or "Unhandled" in l]
    log(f"{name}: render exit {result.returncode} in {time.time() - started:.0f}s {' | '.join(summary)}")
    return result.returncode == 0


# ------------------------------------------------------------------------------------ world reading
def nbt(data):
    position = [0]

    def read(fmt):
        size = struct.calcsize(fmt)
        value = struct.unpack_from(fmt, data, position[0])[0]
        position[0] += size
        return value

    def text():
        length = read(">H")
        value = data[position[0]:position[0] + length].decode("utf8", "replace")
        position[0] += length
        return value

    def payload(tag):
        if tag == 1: return read(">b")
        if tag == 2: return read(">h")
        if tag == 3: return read(">i")
        if tag == 4: return read(">q")
        if tag == 5: return read(">f")
        if tag == 6: return read(">d")
        if tag == 7:
            length = read(">i")
            value = data[position[0]:position[0] + length]
            position[0] += length
            return value
        if tag == 8: return text()
        if tag == 9:
            item = read(">b")
            return [payload(item) for _ in range(read(">i"))]
        if tag == 10:
            compound = {}
            while True:
                child = read(">b")
                if child == 0:
                    return compound
                name = text()
                compound[name] = payload(child)
        if tag == 11:
            length = read(">i")
            position[0] += 4 * length
            return None
        if tag == 12:
            length = read(">i")
            position[0] += 8 * length
            return None
        raise ValueError(tag)

    root = read(">b")
    text()
    return payload(root)


def chunks(region_file):
    with open(region_file, "rb") as file:
        data = file.read()
    for index in range(1024):
        offset = struct.unpack_from(">I", data, index * 4)[0]
        if offset == 0:
            continue
        start = (offset >> 8) * 4096
        length = struct.unpack_from(">I", data, start)[0]
        raw = data[start + 5:start + 4 + length]
        try:
            yield nbt(zlib.decompress(raw) if data[start + 4] == 2 else raw)
        except Exception:  # a chunk the server was writing right now: the next run will see it
            continue


# --------------------------------------------------------------------------------- what counts as built
# Block ids of 1.8 and before. The weight says how sure a block is a player put it there.
ABOVE = {
    5: 1, 20: 2, 102: 2, 45: 2, 98: 1, 64: 3, 71: 3, 54: 3, 58: 5, 61: 4, 62: 4, 26: 5, 63: 5, 68: 5, 47: 4,
    85: 1, 107: 1, 35: 2, 65: 2, 50: 1, 89: 2, 53: 1, 67: 1, 108: 1, 109: 1, 114: 1, 128: 1, 134: 1, 135: 1,
    136: 1, 44: 1, 43: 1, 126: 1, 125: 1, 41: 3, 42: 3, 57: 3, 22: 3, 133: 3, 95: 2, 171: 1, 123: 2, 124: 2,
    130: 3, 146: 3, 145: 3, 84: 3, 25: 2, 96: 1, 101: 1, 4: 0.3,
}
# Below sea level: only blocks that mineshafts, strongholds and dungeons do not contain
# (no chests, doors, rails, torches, fences or bookshelves).
BELOW = {
    63: 6, 68: 6, 26: 6, 58: 6, 61: 3, 62: 3, 116: 8, 145: 6, 117: 6, 118: 2, 20: 2, 95: 2, 35: 2, 45: 2,
    33: 3, 29: 3, 55: 2, 93: 2, 94: 2, 149: 2, 23: 3, 158: 3, 69: 1, 77: 1, 143: 1, 70: 1, 72: 1, 46: 2,
    25: 3, 84: 4, 41: 4, 42: 4, 57: 4, 22: 4, 133: 4, 138: 8, 130: 6, 89: 2, 19: 3, 123: 2, 124: 2, 137: 6,
}
NAMES = {
    5: "planks", 20: "glass", 102: "glass pane", 45: "brick", 98: "stone brick", 64: "door", 71: "iron door",
    54: "chest", 58: "crafting table", 61: "furnace", 62: "furnace", 26: "bed", 63: "sign", 68: "sign",
    47: "bookshelf", 85: "fence", 107: "fence gate", 35: "wool", 65: "ladder", 50: "torch", 89: "glowstone",
    53: "stairs", 67: "stairs", 108: "stairs", 109: "stairs", 114: "stairs", 128: "stairs", 134: "stairs",
    135: "stairs", 136: "stairs", 44: "slab", 43: "double slab", 126: "slab", 125: "double slab",
    41: "gold block", 42: "iron block", 57: "diamond block", 22: "lapis block", 133: "emerald block",
    95: "stained glass", 171: "carpet", 123: "lamp", 124: "lamp", 130: "ender chest", 146: "trapped chest",
    145: "anvil", 84: "jukebox", 25: "note block", 96: "trapdoor", 101: "iron bars", 4: "cobblestone",
    116: "enchanting table", 117: "brewing stand", 118: "cauldron", 33: "piston", 29: "piston", 55: "redstone",
    93: "repeater", 94: "repeater", 149: "comparator", 23: "dispenser", 158: "dropper", 69: "lever",
    77: "button", 143: "button", 70: "pressure plate", 72: "pressure plate", 46: "TNT", 138: "beacon",
    19: "sponge", 137: "command block",
}
KEY = {54: "chests", 26: "beds", 64: "doors", 61: "furnaces", 62: "furnaces", 58: "crafting", 63: "signs",
       68: "signs", 47: "bookshelves"}
SEA = 62
FARMLAND = 60


def scan(world_dir):
    """One pass over the overworld: per chunk, the weight of built blocks above ground and below sea level."""
    above, below = {}, {}  # chunk -> {"score": x, "ids": Counter, "wet": n, "y": [low, high]}
    above_ids = {i: bytes((i,)) for i in list(ABOVE) + [FARMLAND]}
    below_ids = {i: bytes((i,)) for i in BELOW}
    for region in glob.glob(f"{world_dir}/region/*.mca"):
        for chunk in chunks(region):
            level = chunk.get("Level") or {}
            position = (level.get("xPos"), level.get("zPos"))
            sections = {s["Y"]: s["Blocks"] for s in (level.get("Sections") or []) if s.get("Blocks")}
            score, ids = 0, collections.Counter()
            for section_y, blocks in sections.items():
                low = max(0, 58 - section_y * 16)  # first layer of this section at height 58 or more
                if low > 15:
                    continue
                part = blocks[low * 256:]
                for block_id, needle in above_ids.items():
                    n = part.count(needle)
                    if n:
                        ids[block_id] += n
                        score += ABOVE.get(block_id, 0) * n
            if score:
                above[position] = {"score": score, "ids": ids}
            score, ids, wet, lowest, highest = 0, collections.Counter(), 0, 999, -1
            for section_y, blocks in sections.items():
                if section_y * 16 > SEA:
                    continue
                top = min(15, SEA - section_y * 16)
                part = blocks[:(top + 1) * 256]
                for block_id, needle in below_ids.items():
                    n = part.count(needle)
                    if not n:
                        continue
                    ids[block_id] += n
                    score += BELOW[block_id] * n
                    start = 0
                    while True:  # is there water above this block (underwater), or only stone (underground)?
                        at = part.find(needle, start)
                        if at < 0:
                            break
                        start = at + 1
                        y, z, x = section_y * 16 + (at >> 8), (at >> 4) & 15, at & 15
                        lowest, highest = min(lowest, y), max(highest, y)
                        water = 0
                        for yy in range(y + 1, SEA + 2):
                            above_blocks = sections.get(yy >> 4)
                            if above_blocks is None:
                                break
                            if above_blocks[((yy & 15) << 8) | (z << 4) | x] in (8, 9):
                                water += 1
                        wet += water >= 2
            if score:
                below[position] = {"score": score, "ids": ids, "wet": wet, "y": [lowest, highest]}
    return above, below


def clusters(per_chunk, threshold):
    """Group nearby hot chunks (up to 2 chunks apart) into areas."""
    hot = {k for k, v in per_chunk.items() if v["score"] >= threshold}
    seen, result = set(), []
    for start in hot:
        if start in seen:
            continue
        queue, members = [start], []
        seen.add(start)
        while queue:
            current = queue.pop()
            members.append(current)
            for dx in range(-2, 3):
                for dz in range(-2, 3):
                    near = (current[0] + dx, current[1] + dz)
                    if near in hot and near not in seen:
                        seen.add(near)
                        queue.append(near)
        result.append(members)
    return result


def summarize(members, per_chunk):
    """One area: its total weight, the main block types, and for hidden areas how deep and how wet."""
    below = "wet" in per_chunk[members[0]]
    weights = BELOW if below else ABOVE
    ids = collections.Counter()
    score = wet = 0
    low, high = 999, -1
    for member in members:
        ids.update(per_chunk[member]["ids"])
        score += per_chunk[member]["score"]
        if below:
            wet += per_chunk[member]["wet"]
            low = min(low, per_chunk[member]["y"][0])
            high = max(high, per_chunk[member]["y"][1])
    weighted, raw, key = collections.Counter(), collections.Counter(), collections.Counter()
    for block_id, n in ids.items():
        if block_id in weights:
            weighted[NAMES.get(block_id, str(block_id))] += n * weights[block_id]
            raw[NAMES.get(block_id, str(block_id))] += n
        if block_id in KEY:
            key[KEY[block_id]] += n
    xs, zs = [m[0] for m in members], [m[1] for m in members]
    return {
        "score": score, "chunks": len(members), "key": key, "farm": ids.get(FARMLAND, 0),
        "top": [name for name, _ in weighted.most_common(4)], "blocks": raw.most_common(3),
        "center": ((min(xs) + max(xs)) * 8 + 8, (min(zs) + max(zs)) * 8 + 8),
        "wet": wet / max(sum(raw.values()), 1), "y": [low, high],
    }


def label_above(c):
    key, top = c["key"], c["top"]
    if c["score"] < 60 and not (key.get("doors") or key.get("beds") or key.get("crafting")):
        return None  # a lone chest or torch: most likely a natural structure
    if top == ["wool"]:
        return "Wool area (pixel art?)"
    parts = [f"{n} {name}" for name, n in key.most_common(3)]
    if c["score"] >= 1000 and key.get("signs", 0) + key.get("beds", 0) >= 30:
        kind = "Town"
    elif c["score"] >= 1000:
        kind = "Big build"
    elif c["farm"] > 50:
        kind = "House + farm (maybe a village)"
    elif key.get("beds") or key.get("doors"):
        kind = "House / base"
    elif key.get("chests") or key.get("signs"):
        kind = "Small build"
    else:
        kind = "Build"
    return kind + (": " + ", ".join(parts) if parts else "")


def write_markers(world_dir, above, below):
    with gzip.open(f"{world_dir}/level.dat") as file:
        data = nbt(file.read())["Data"]
    marks = [("Spawn", data["SpawnX"], data["SpawnZ"], "white")]
    number = 0
    for members in sorted(clusters(above, 12), key=lambda m: -sum(above[c]["score"] for c in m)):
        c = summarize(members, above)
        text = label_above(c)
        if text:
            number += 1
            marks.append((f"#{number} {text}", c["center"][0], c["center"][1], "yellow"))
    for members in sorted(clusters(below, 20), key=lambda m: -sum(below[c]["score"] for c in m)):
        c = summarize(members, below)
        if c["score"] < 90:
            continue
        kind = "Underwater" if c["wet"] >= 0.5 else "Hidden underground"
        blocks = ", ".join(f"{n} {name}" for name, n in c["blocks"])
        marks.append((f"{kind} (y {c['y'][0]}..{c['y'][1]}): {blocks}", c["center"][0], c["center"][1], "cyan"))
    entries = "".join(
        f'\n        {{ x: {x}, z: {z}, image: "custom.pin.png", imageAnchor: [0.5, 1], imageScale: 0.5, '
        f'text: {json.dumps(text)}, textColor: "{color}", offsetX: 0, offsetY: 18, font: "bold 14px sans-serif" }},'
        for text, x, z, color in marks
    )
    with open(f"{OUT}/overworld/custom.markers.js", "w") as file:
        file.write(
            "// Written by fullmap.py on every run from a scan of the world: guesses at player-built areas.\n"
            f"UnminedCustomMarkers = {{\n    isEnabled: true,\n    markers: [{entries}\n    ]\n}}\n"
        )
    log(f"overworld: {len(marks)} pins ({number} builds, {len(marks) - 1 - number} hidden)")


# ------------------------------------------------------------------------------------------ landing page
def write_index(done):
    rows = "".join(
        f'<li><a href="{name}/">{name}</a> <small>updated {html.escape(when)}</small></li>'
        for name, when in done.items()
    )
    with open(f"{OUT}/index.html", "w") as file:
        file.write(
            '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            "<title>Full map</title><style>body{font:18px system-ui;margin:2rem auto;max-width:36rem}"
            "li{margin:.6rem 0}small{color:#777;margin-left:.5rem}</style>"
            f"<h1>Full map</h1><ul>{rows}</ul>"
            "<p><small>Yellow pins are places that look player-built, cyan pins are hidden rooms or "
            "underwater builds. They are guesses.</small></p>"
        )


def main():
    os.makedirs(OUT, exist_ok=True)
    state_file = f"{OUT}/.state.json"
    state = json.load(open(state_file)) if os.path.exists(state_file) else {}
    cli = ensure_renderer()
    done = {}
    for name, folder, region_dir, dimension, extra in DIMENSIONS:
        world_dir = f"{SERVER}/{folder}"
        signature = region_signature(world_dir, region_dir)
        if signature is None:
            continue
        when = state.get(name, {}).get("when")
        if state.get(name, {}).get("signature") != signature or not os.path.exists(f"{OUT}/{name}/index.html"):
            if not render(cli, name, world_dir, dimension, extra):
                continue
            if name == "overworld":
                started = time.time()
                above, below = scan(world_dir)
                write_markers(world_dir, above, below)
                log(f"overworld: scan took {time.time() - started:.0f}s")
            when = time.strftime("%Y-%m-%d %H:%M")
            state[name] = {"signature": signature, "when": when}
        else:
            log(f"{name}: unchanged, skipped")
        done[name] = when or "?"
    write_index(done)
    with open(state_file, "w") as file:
        json.dump(state, file)
    log(f"done: {', '.join(done) or 'nothing to render'}")


if __name__ == "__main__":
    sys.exit(main())
