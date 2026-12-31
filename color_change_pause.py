# /// script
# requires-python = ">=3.12"
# dependencies = []
#
# [tool.orcaslicer.plugin]
# name = "Color Change Pause"
# description = "Pick which color changes your printer pauses at, from a timeline docked in the Preview."
# author = "lglasgow"
# version = "0.1.8"
# ///
"""Pause a multicolor print at chosen color changes.

While slicing, a fixed-size "slot" is inserted in front of every color change. A slot is
either ON (runs the printer's own pause command) or OFF (the same bytes, commented out).
Both forms have the same length, so the panel can switch one in the already sliced file
without moving any other byte. OrcaSlicer's preview keeps that file open and addresses it
by offset, and plugins have no way to ask for a re-slice.
"""

import json
import os
import re
import threading

import orca

SLICE_CAP = "Color Change Pause"
PANEL_CAP = "Open pause panel"
RULES = ("none", "layer1", "first", "all")

# Orca acts on comments that start with its own tags, such as "; COLOR_CHANGE", so this must not.
MARK = b"; CCP_SLOT "
OLD_MARK = b"; COLOR_CHANGE_PAUSE "   # up to 0.1.5
CP_START = b"; CP TOOLCHANGE START"
NOZZLE_CHANGE_END = b"; NOZZLE_CHANGE_END"
FILAMENT_END = b"; filament end gcode"
LAYER_MARKS = (b"; CHANGE_LAYER", b";LAYER_CHANGE")
BAMBU_LOAD = re.compile(rb"M620 S(\d+)")
TOOL = re.compile(rb"T(\d+)\s*(?:;.*)?$")
# Eases the filament pressure while the printer waits, where Orca only retracts after the pause.
RETRACT, UNRETRACT = "G1 E-1 F1800", "G1 E1 F1800"
REMAINING = re.compile(rb"M73 .*?\bR(\d+)")
SETTINGS = {
    b"; filament_colour = ": "colors",
    b"; filament_type = ": "types",
    b"; machine_pause_gcode = ": "pause",
    b"; printer_model = ": "printer",
    b"; use_relative_e_distances = ": "relative",
}
SETTING_PREFIXES = tuple(SETTINGS)
# Bambu uses 255 and 65535 for "unload"; Orca uses T1000 and up for nozzle control.
MAX_FILAMENT = 200
SWAP = 4   # rank of the insertion point at a nozzle swap
HEX_COLOR = re.compile(r"#[0-9A-Fa-f]{6}")


class PlateChanged(Exception):
    """The sliced file no longer matches what the panel is showing."""


# ---------------------------------------------------------------- G-code

def scan(path):
    """Find every color change and the byte offset where its pause slot belongs."""
    info = {"colors": "", "types": "", "pause": "", "printer": "", "relative": ""}
    bambu, tools = [], []
    layer = 0
    offset = 0
    remaining = longest = None
    # Best insertion point seen since the last load, per command family: (rank, offset).
    anchor = {"bambu": None, "tool": None}
    current = {"bambu": None, "tool": None}

    def load(kind, out, filament):
        if filament >= MAX_FILAMENT:
            return
        previous = current[kind]
        current[kind] = filament
        spot, anchor[kind] = anchor[kind], None
        # Loads before the first layer are the start sequence, not color changes.
        if previous is None or previous == filament or layer == 0:
            return
        out.append({"at": spot[1] if spot else offset, "layer": layer, "from": previous,
                    "to": filament, "remaining": remaining, "swap": bool(spot) and spot[0] == SWAP})

    with open(path, "rb") as f:
        for line in f:
            head = line[:1]
            if head == b";":
                if line.startswith((MARK, OLD_MARK)):
                    raise ValueError("this G-code already contains color change pauses")
                if line.startswith(LAYER_MARKS):
                    layer += 1
                elif line.startswith(CP_START):
                    anchor = {"bambu": (2, offset), "tool": (2, offset)}
                elif line.startswith(NOZZLE_CHANGE_END):
                    # On a nozzle swap the old nozzle first prints a strip on the prime tower. Pause after
                    # it: Orca grays out a layer when something prints between a pause and the tool change.
                    # Not any later, because Orca turns the old nozzle's heat down next.
                    for kind, spot in anchor.items():
                        if spot is not None and spot[0] == 2:
                            anchor[kind] = (SWAP, offset + len(line))
                elif line.startswith(FILAMENT_END):
                    # Without a prime tower this is where the change begins.
                    for kind, spot in anchor.items():
                        if spot is None or spot[0] < 2:
                            anchor[kind] = (1, offset)
                    # With one, Bambu G-code has retracted and lifted the nozzle by now, so pausing here
                    # leaves less of a string than pausing where the last line ended.
                    if anchor["bambu"][0] == 2:
                        anchor["bambu"] = (3, offset)
                elif line.startswith(SETTING_PREFIXES):
                    key, _, value = line.partition(b" = ")
                    info[SETTINGS[key + b" = "]] = value.strip().decode("utf-8", "replace")
            elif head == b"M":
                match = BAMBU_LOAD.match(line)
                if match:
                    load("bambu", bambu, int(match[1]))
                elif line.startswith(b"M73"):
                    match = REMAINING.match(line)
                    if match:
                        remaining = int(match[1])
                        longest = max(longest or 0, remaining)
            elif head == b"T":
                match = TOOL.match(line)
                if match:
                    load("tool", tools, int(match[1]))
            offset += len(line)

    is_bambu = info["printer"].startswith("Bambu Lab") or current["bambu"] is not None
    changes = bambu if is_bambu else tools
    for change in changes:
        left = change.pop("remaining")
        change["minute"] = None if left is None else longest - left
        change["where"] = change["at"] / offset if offset else 0
        # The retraction is a relative move; in absolute mode the same command would mean something else.
        change["retract"] = change.pop("swap") and is_bambu and info["relative"] == "1"
    return {
        "changes": changes,
        "start": changes[0]["from"] if changes else None,
        "layers": layer,
        "minutes": longest,
        "bambu": is_bambu,
        "pause": pause_command(info["pause"], is_bambu),
        "colors": split_list(info["colors"]),
        "types": split_list(info["types"]),
    }


def split_list(text):
    return [item.strip().strip('"') for item in text.split(";")] if text else []


def pause_command(setting, is_bambu):
    # splitlines() also splits on a bare carriage return. A printer may treat that as a new line,
    # so leaving one in would let the rest of the line run even while the pause is off.
    text = setting.strip('"').replace("\\r", "\r").replace("\\n", "\n")
    lines = [l.strip() for l in text.splitlines()]
    lines = [l for l in lines if l]
    # Orca placeholders are only expanded while slicing, so they can't be used here.
    if lines and not any(c in l for l in lines for c in "{["):
        return lines
    if is_bambu:
        return ["M400 U1"]
    raise ValueError("this printer profile has no usable Pause G-code "
                     "(Printer settings > Machine G-code > Pause G-code)")


def slot(number, commands, on, is_bambu):
    """The bytes of one slot. ON and OFF always have the same length."""
    # The tags Orca's own parser reads to show a pause; it expects a different one for Bambu.
    tag = "; PAUSE_PRINTING" if is_bambu else ";PAUSE_PRINT"
    lines = [MARK.decode() + f"{number:05d}", tag if on else ";" + "-" * (len(tag) - 1)]
    lines += [c + " " if on else ";" + c for c in commands]
    return ("\n".join(lines) + "\n").encode()


def plate_slot(plate, number, on):
    commands = plate["pause"]
    if plate["changes"][number]["retract"]:
        commands = [RETRACT, *commands, UNRETRACT]
    return slot(number, commands, on, plate["bambu"])


def insert_slots(path, plate, picked):
    """Add one slot per color change and record where each ended up."""
    temp = path + ".pauses"
    shift = 0
    if os.path.lexists(temp):
        os.remove(temp)
    try:
        # "x" refuses to write through a link that someone else put at this path.
        with open(path, "rb") as src, open(temp, "xb") as dst:
            for i, change in enumerate(plate["changes"]):
                copy_bytes(src, dst, change["at"] - src.tell())
                data = plate_slot(plate, i, i in picked)
                change["slot"] = change["at"] + shift
                dst.write(data)
                shift += len(data)
            copy_bytes(src, dst, None)
        os.replace(temp, path)
    except BaseException:
        if os.path.exists(temp):
            os.remove(temp)
        raise


def copy_bytes(src, dst, count):
    while count is None or count > 0:
        chunk = src.read(1 << 20 if count is None else min(count, 1 << 20))
        if not chunk:
            return
        dst.write(chunk)
        if count is not None:
            count -= len(chunk)


def switch_slots(path, plate, picked):
    """Turn slots on or off in place, after checking that every slot is where we left it."""
    with open(path, "r+b") as f:
        for i, change in enumerate(plate["changes"]):
            expected = plate_slot(plate, i, i in plate["picked"])
            f.seek(change["slot"])
            if f.read(len(expected)) != expected:
                raise PlateChanged
        for i in sorted(picked ^ plate["picked"]):
            f.seek(plate["changes"][i]["slot"])
            f.write(plate_slot(plate, i, i in picked))


def picks_for_rule(rule, plate):
    changes = plate["changes"]
    if rule == "all":
        return set(range(len(changes)))
    if rule == "layer1":
        return {i for i, change in enumerate(changes) if change["layer"] == 1}
    if rule == "first":
        seen, picked = {plate["start"]}, set()
        for i, change in enumerate(changes):
            if change["to"] not in seen:
                seen.add(change["to"])
                picked.add(i)
        return picked
    return set()


def signature(plate):
    return [(c["layer"], c["from"], c["to"]) for c in plate["changes"]]


# ---------------------------------------------------------------- shared state

class Session:
    """Sliced plates and the panel. Slicing runs on a worker thread, the panel on the UI thread."""

    def __init__(self):
        self.lock = threading.RLock()
        self.plates = {}     # G-code path -> plate
        self.current = 0     # index of the plate selected in Orca
        self.slicing = False
        self.fresh = False   # a slice finished that the user hasn't been told about
        self.notice = ""
        self.revision = 0
        self.panel = None
        self.capability = None

    def touch(self, notice=None):
        self.revision += 1
        if notice is not None:
            self.notice = notice

    def rule(self):
        try:
            rule = json.loads(self.capability.get_config()).get("rule")
        except Exception:
            rule = None
        return rule if rule in RULES else "none"

    def shown(self):
        """(path, plate) for the plate selected in Orca, or (None, None)."""
        for path, plate in reversed(self.plates.items()):
            if plate["index"] == self.current:
                return path, plate
        return None, None

    # -- slicing worker

    def process(self, gcode_path):
        plate = scan(gcode_path)
        # Other printers get a throwaway ".pp" copy on every export; Bambu files are final.
        plate["live"] = not gcode_path.endswith(".pp")
        key = gcode_path if plate["live"] else gcode_path[:-3]
        with self.lock:
            old = self.plates.get(key)
            plate["index"] = self.current
            notice = ""
            if old and signature(old) == signature(plate):
                picked = set(old["picked"])
            else:
                picked = picks_for_rule(self.rule(), plate)
                if old and old["touched"]:
                    notice = "The color changes moved in this slice, so your picks were reset."
            plate["picked"] = picked
            plate["touched"] = bool(old and old["touched"] and not notice)
        # Outside the lock, so the panel stays responsive; it can't change picks while slicing.
        if plate["changes"]:
            insert_slots(gcode_path, plate, picked)
        with self.lock:
            self.plates = {p: v for p, v in self.plates.items()
                           if v["index"] != plate["index"] and os.path.exists(p)}
            self.plates[key] = plate
            self.fresh = True
            self.touch(notice)
        return len(plate["changes"]), len(picked)

    # -- UI thread

    def pick(self, picked):
        with self.lock:
            path, plate = self.shown()
            if plate is None or self.slicing:
                return
            picked = {i for i in picked if 0 <= i < len(plate["changes"])}
            if plate["live"]:
                try:
                    switch_slots(path, plate, picked)
                except PlateChanged:
                    self.touch("Not saved: the sliced file has changed. Slice the plate again.")
                    return
                except OSError as exc:
                    self.touch(f"Not saved: Orca couldn't write to the sliced file ({exc}).")
                    return
            plate["picked"] = picked
            plate["touched"] = True
            self.touch("")

    def view(self):
        with self.lock:
            _, plate = self.shown()
            data = {"revision": self.revision, "slicing": self.slicing, "notice": self.notice,
                    "rule": self.rule(), "enabled": enabled_in_process(), "plate": None}
            if plate:
                used = sorted({plate["start"]} | {c["to"] for c in plate["changes"]}) if plate["changes"] else []
                data["plate"] = {
                    "number": plate["index"] + 1,
                    "live": plate["live"],
                    "layers": plate["layers"],
                    "start": plate["start"],
                    "picked": sorted(plate["picked"]),
                    "changes": [{k: c[k] for k in ("layer", "from", "to", "minute", "where")}
                                for c in plate["changes"]],
                    "filaments": {str(i): {"color": safe_color(item_at(plate["colors"], i, "")),
                                           "type": item_at(plate["types"], i, "")} for i in used},
                }
            return data

    def open_panel(self):
        if self.panel is not None and self.panel.is_open():
            self.panel.show()
            return
        self.panel = orca.host.ui.create_dock_panel(
            html=PAGE, title="Color Change Pause", width=900, height=230, dock="bottom",
            on_message=self.on_message, on_close=self.on_close)

    def on_close(self):
        self.panel = None

    def on_message(self, message):
        kind = message.get("type")
        if kind == "pick":
            self.pick({int(i) for i in message.get("picked", [])})
        elif kind == "rule" and message.get("rule") in RULES:
            saved = self.capability.save_config(json.dumps({"rule": message["rule"]}))
            self.touch("" if saved else "Orca couldn't save that setting.")
        data = self.view()
        seen = [message.get("revision"), message.get("enabled")]
        if self.panel is not None and seen != [data["revision"], data["enabled"]]:
            self.panel.post(data)

    def after_slice(self):
        _, plate = self.shown()
        fresh, self.fresh = self.fresh, False
        if not fresh or plate is None or not plate["changes"]:
            return
        self.open_panel()


def item_at(items, index, default):
    return items[index] if index < len(items) and items[index] else default


def safe_color(text):
    """Colors come from the project file, so only a plain hex color reaches the page's CSS."""
    match = HEX_COLOR.match(text)
    return match[0] if match else "#888888"


def enabled_in_process():
    try:
        value = orca.host.preset_bundle().full_config_value("slicing_pipeline_plugin")
    except Exception:
        return True
    return SLICE_CAP in str(value)


SESSION = Session()


# ---------------------------------------------------------------- capabilities

class ColorChangePause(orca.slicing.SlicingPipelineCapabilityBase):
    def get_name(self):
        return SLICE_CAP

    def get_default_config(self):
        return {"rule": "none"}

    def on_load(self):
        SESSION.capability = self

    def execute(self, ctx):
        # Runs on the slicing worker: no orca.host.ui calls here, they can deadlock.
        if ctx.step != orca.slicing.Step.psGCodePostProcess:
            return orca.ExecutionResult.success()
        try:
            changes, pauses = SESSION.process(ctx.gcode_path)
        except (OSError, ValueError) as exc:
            return orca.ExecutionResult.failure(
                orca.PluginResult.RecoverableError, f"Could not add color change pauses: {exc}")
        return orca.ExecutionResult.success(f"{changes} color changes, {pauses} pauses")

    def on_lifecycle_event(self, event, ctx):
        events = orca.LifecycleEvent
        if event == events.SliceStarted:
            with SESSION.lock:
                SESSION.slicing = True
                SESSION.touch()
        elif event == events.SlicingJobComplete:
            with SESSION.lock:
                SESSION.slicing = False
                SESSION.touch()
            if ctx.code == orca.LifecycleEvtCode.Ok:
                SESSION.after_slice()
        elif event == events.PlateSelected:
            with SESSION.lock:
                SESSION.current = ctx.index
                SESSION.touch("")
        elif event == events.PlateDeleted:
            with SESSION.lock:
                kept = {}
                for path, plate in SESSION.plates.items():
                    if plate["index"] != ctx.index:
                        plate["index"] -= plate["index"] > ctx.index
                        kept[path] = plate
                SESSION.plates = kept
                SESSION.touch("")
        elif event in (events.NewProject, events.ProjectOpened):
            with SESSION.lock:
                SESSION.plates.clear()
                SESSION.current = 0
                SESSION.touch("")


class OpenPanel(orca.script.ScriptPluginCapabilityBase):
    def get_name(self):
        return PANEL_CAP

    def execute(self):
        SESSION.open_panel()
        return orca.ExecutionResult.success()


@orca.plugin
class ColorChangePausePlugin(orca.base):
    def register_capabilities(self):
        # Orca keeps sliced plates here. Asking once avoids a prompt for every new project.
        orca.request_permissions(fs_readwrite=[sliced_plates_folder() + "/*"])
        orca.register_capability(ColorChangePause)
        orca.register_capability(OpenPanel)


def sliced_plates_folder():
    # Not tempfile.gettempdir(): it writes a probe file, which Orca would ask the user about.
    if hasattr(os, "getuid"):
        base = os.path.join(os.environ.get("TMPDIR") or "/tmp", f"orcaslicer_{os.getuid()}")
    else:
        base = os.environ.get("TEMP") or os.environ.get("TMP") or "C:/Windows/Temp"
    return os.path.join(base, "orcaslicer_model").replace("\\", "/")


# ---------------------------------------------------------------- panel page

PAGE = r"""<!doctype html>
<html><head><meta charset="utf-8"><style>
* { box-sizing: border-box; }
body { margin: 0; padding: 10px 14px; font-size: 13px; }
[hidden] { display: none !important; }
#bar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-bottom: 10px; }
#count { font-weight: 600; margin-right: auto; }
button { cursor: pointer; }
button:disabled { opacity: .5; cursor: default; }
/* Orca paints every button in its accent color; here that is kept for the selected one. */
#bar button, #menu button { padding: 4px 12px; font-size: 12px; color: var(--orca-fg); background: transparent; border: 1px solid var(--orca-border); border-radius: 4px; }
#bar button:hover, #menu button:hover { background: var(--orca-border); filter: none; }
#bar button[aria-pressed="true"] { color: var(--orca-accent-fg); background: var(--orca-accent); border-color: var(--orca-accent); }
#bar button:focus-visible, #menu button:focus-visible, #rule:focus-visible { outline: 2px solid var(--orca-accent); outline-offset: 2px; }
#main { position: relative; }
#menu { position: absolute; z-index: 2; top: 34px; right: 0; width: min(400px, 100%); max-height: calc(100vh - 56px); overflow-y: auto; padding: 6px;
  background: var(--orca-bg); border: 1px solid var(--orca-muted); border-radius: 6px; }
#menu button { display: flex; align-items: center; gap: 6px; width: 100%; border-color: transparent; text-align: left; }
#menu button[aria-pressed="true"]::after { content: "\2713"; margin-left: auto; }
#menu label { display: flex; align-items: center; gap: 8px; margin-top: 6px; padding: 8px 12px 4px; border-top: 1px solid var(--orca-border); font-size: 12px; }
#rule { flex: 1; font-size: 12px; }
.muted { color: var(--orca-muted); }
#notice { margin: 0 0 8px; padding: 6px 8px; border: 1px solid var(--orca-accent); border-radius: 4px; }
#track { display: flex; margin-bottom: 8px; padding: 2px 10px 12px; overflow-x: auto; }
/* Not to scale: the minimum width keeps neighboring dots apart, and the square root used for the
   widths stops one long section from taking up most of the bar. */
.seg { position: relative; min-width: 30px; height: 50px; }
.seg i { position: absolute; inset: 11px 0 auto; height: 12px; border: solid var(--orca-border); border-width: 1px 0; }
.seg small { position: absolute; top: 36px; left: 0; transform: translateX(-50%); color: var(--orca-muted); font-size: 11px; white-space: nowrap; }
.dot { position: absolute; left: 0; top: 9px; width: 16px; height: 16px; margin-left: -8px; padding: 0; border-radius: 50%;
  border: 2px solid var(--orca-fg); background: var(--orca-bg); cursor: pointer; }
/* A larger click target than the visible dot. */
.dot::after { content: ""; position: absolute; inset: -9px -7px; }
.dot.on { background: var(--orca-accent); height: 34px; top: 0; border-radius: 8px; }
.dot:focus-visible, .row:focus-within { outline: 2px solid var(--orca-accent); outline-offset: 1px; }
#list { display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 2px 14px; }
.row { display: flex; align-items: center; gap: 7px; padding: 4px 6px; border-radius: 4px; color: var(--orca-fg); font-size: 12px; cursor: pointer; }
.row:hover, .row.hot { background: var(--orca-border); }
.row .muted { margin-left: auto; white-space: nowrap; }
.swatch { display: inline-block; min-width: 18px; height: 18px; padding: 0 3px; border: 1px solid var(--orca-muted); border-radius: 3px; flex: none;
  font-size: 11px; font-weight: 600; line-height: 16px; text-align: center; }
#byColor { display: grid; grid-template-columns: 1fr 1fr; }
</style></head><body>
<p id="notice" role="status" hidden></p>
<div id="empty"></div>
<div id="main" hidden>
  <div id="bar">
    <span id="count"></span>
    <button data-pick="layer1">First layer</button>
    <button data-pick="all">All</button>
    <button data-pick="none">None</button>
    <button id="more" aria-expanded="false" aria-controls="menu">More &#9662;</button>
  </div>
  <div id="menu" hidden>
    <div id="byColor"></div>
    <button data-pick="first">First use of each color</button>
    <label>New slices start with
      <select id="rule"><option value="none">no pauses</option><option value="layer1">first layer only</option><option value="first">first use of each color</option><option value="all">every change</option></select>
    </label>
  </div>
  <div id="track"></div>
  <div id="list"></div>
</div>
<script>
let state = null;
const $ = id => document.getElementById(id);
const make = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text) e.textContent = text; return e; };
const send = (message = {}) => orca.postMessage({ revision: state && state.revision, enabled: state && state.enabled, ...message });
const filament = i => state.plate.filaments[i] || { color: "#888888", type: "" };
const named = i => ("Filament " + (i + 1) + " " + filament(i).type).trim();
const time = m => m === null ? "" : m < 60 ? m + "m in" : Math.floor(m / 60) + "h " + (m % 60) + "m in";
const inkOn = hex => {
  const [r, g, b] = [1, 3, 5].map(k => parseInt(hex.slice(k, k + 2), 16));
  return (r * 299 + g * 587 + b * 114) / 1000 > 140 ? "#000" : "#fff";
};
// Numbered like Orca's filament list, so similar colors can be told apart.
const swatch = i => {
  const s = make("span", "swatch", String(i + 1)), color = filament(i).color;
  s.style.background = color; s.style.color = inkOn(color); s.title = named(i);
  return s;
};
const pick = set => send({ type: "pick", picked: [...set] });

function toggle(i) {
  const set = new Set(state.plate.picked);
  set.has(i) ? set.delete(i) : set.add(i);
  pick(set);
}

function firstUses() {
  const seen = new Set([state.plate.start]);
  return state.plate.changes.flatMap((c, i) => seen.has(c.to) ? [] : (seen.add(c.to), [i]));
}

const choices = {
  layer1: () => state.plate.changes.flatMap((c, i) => c.layer === 1 ? [i] : []),
  first: firstUses,
  all: () => state.plate.changes.map((_, i) => i),
  none: () => [],
};

function showMenu(open) {
  $("menu").hidden = !open;
  $("more").setAttribute("aria-expanded", open);
}

function emptyText() {
  if (state.slicing) return "Slicing…";
  if (!state.enabled) return "To use this, open the process settings, go to Others > Slicing Pipeline Plugin, and choose Color Change Pause. Then slice.";
  if (state.plate) return "Plate " + state.plate.number + " has no color changes.";
  return "Slice this plate to see its color changes.";
}

function render() {
  const plate = state.plate, ready = plate && plate.changes.length > 0;
  $("notice").hidden = !state.notice;
  $("notice").textContent = state.notice;
  $("empty").hidden = !!ready;
  $("main").hidden = !ready;
  $("rule").value = state.rule;
  if (!ready) { $("empty").textContent = emptyText(); return; }

  const on = new Set(plate.picked), total = plate.changes.length;
  $("count").textContent = "Plate " + plate.number + ": " + (on.size ? "pausing at " + on.size + " of " + total : "no pauses at " + total) +
    " color change" + (total === 1 ? "" : "s") + (state.slicing ? " (slicing…)" : plate.live ? "" : ", applied when you export");

  // Moving focus with the redraw keeps the keyboard usable after each toggle.
  const focused = document.activeElement && document.activeElement.dataset.key;
  $("track").replaceChildren(); $("list").replaceChildren(); $("byColor").replaceChildren();

  const stops = [0, ...plate.changes.map(c => c.where), 1];
  const segments = [plate.start, ...plate.changes.map(c => c.to)].map((f, i) => {
    const seg = make("div", "seg"), bar = make("i");
    bar.style.background = filament(f).color; seg.style.flex = Math.sqrt(stops[i + 1] - stops[i]) * 10 + " 0 0px";
    seg.append(bar); $("track").append(seg);
    return seg;
  });

  for (const f of [...new Set(plate.changes.map(c => c.to))].sort((a, b) => a - b)) {
    const mine = plate.changes.flatMap((c, i) => c.to === f ? [i] : []), all = mine.every(i => on.has(i));
    const b = make("button"); b.append("Every time", swatch(f), "loads"); b.dataset.key = "f" + f; b.setAttribute("aria-pressed", all);
    b.title = (all ? "Remove the pauses" : "Pause") + " every time " + named(f) + " loads";
    b.setAttribute("aria-label", b.title);
    b.onclick = () => { const set = new Set(on); mine.forEach(i => all ? set.delete(i) : set.add(i)); pick(set); };
    $("byColor").append(b);
  }

  plate.changes.forEach((c, i) => {
    const text = "Layer " + c.layer + ", " + named(c.from) + " to " + named(c.to);
    const dot = make("button", "dot" + (on.has(i) ? " on" : ""));
    dot.dataset.key = "d" + i;
    dot.title = text + (on.has(i) ? ": pauses here" : ": click to pause here");
    dot.setAttribute("aria-label", text); dot.setAttribute("aria-pressed", on.has(i));
    dot.onclick = () => toggle(i);
    const row = make("label", "row"), box = make("input");
    box.type = "checkbox"; box.checked = on.has(i); box.dataset.key = "c" + i; box.onchange = () => toggle(i);
    row.append(box, swatch(c.from), "→", swatch(c.to), "Layer " + c.layer, make("span", "muted", time(c.minute)));
    dot.onmouseenter = () => row.classList.add("hot"); dot.onmouseleave = () => row.classList.remove("hot");
    segments[i + 1].append(dot);
    if (!i || plate.changes[i - 1].layer !== c.layer) segments[i + 1].append(make("small", "", "L" + c.layer));
    $("list").append(row);
  });
  document.querySelectorAll("[data-pick]").forEach(b => {
    const set = choices[b.dataset.pick]();
    b.setAttribute("aria-pressed", set.length === on.size && set.every(i => on.has(i)) && (on.size > 0 || b.dataset.pick === "none"));
  });
  document.querySelectorAll("#main button:not(#more), #list input").forEach(e => e.disabled = state.slicing);
  const back = focused && document.querySelector('[data-key="' + focused + '"]');
  if (back) back.focus();
}

document.querySelectorAll("[data-pick]").forEach(b => b.onclick = () => pick(choices[b.dataset.pick]()));
$("more").onclick = () => showMenu($("menu").hidden);
document.addEventListener("pointerdown", e => { if (!e.target.closest("#menu, #more")) showMenu(false); });
document.addEventListener("keydown", e => {
  if (e.key === "Escape" && !$("menu").hidden) { showMenu(false); $("more").focus(); }
});
$("rule").onchange = e => send({ type: "rule", rule: e.target.value });
orca.onMessage(data => { state = data; render(); });
send();
setInterval(send, 700);
</script></body></html>
"""
