"""Run: python3 -W ignore -m unittest   (set SAMPLES=<folder of sliced .gcode files> to test real files too)"""
import enum, glob, importlib.util, json, os, re, shutil, sys, tempfile, types, unittest

HERE = os.path.dirname(os.path.abspath(__file__))


class Cap:
    config = "{}"
    def get_config(self): return self.config
    def save_config(self, c): self.config = c; return True


class Panel:
    def __init__(self): self.posts, self.opened = [], True
    def post(self, d): self.posts.append(json.loads(json.dumps(d)))
    def is_open(self): return self.opened
    def show(self): pass


def fake_orca():
    o = types.ModuleType("orca")
    o.base = object
    o.plugin = lambda c: c
    o.slicing = types.SimpleNamespace(SlicingPipelineCapabilityBase=Cap,
        Step=types.SimpleNamespace(psGCodePostProcess=1, posSlice=0))
    o.script = types.SimpleNamespace(ScriptPluginCapabilityBase=Cap)
    o.ExecutionResult = types.SimpleNamespace(success=lambda m="", d="": ("ok", m), failure=lambda s, m, d="": ("fail", m))
    o.PluginResult = types.SimpleNamespace(RecoverableError=1)
    o.LifecycleEvent = enum.Enum("E", "SliceStarted SlicingJobComplete PlateSelected PlateDeleted NewProject ProjectOpened Other")
    o.LifecycleEvtCode = enum.Enum("C", "Ok Error Warn")
    o.panels, o.notes = [], []
    def dock(**k):
        o.panels.append(Panel()); return o.panels[-1]
    o.host = types.SimpleNamespace(
        ui=types.SimpleNamespace(create_dock_panel=dock, push_notification=lambda *a, **k: o.notes.append((a, k)),
                                 NotificationLevel=types.SimpleNamespace(RegularNotificationLevel=1)),
        preset_bundle=lambda: types.SimpleNamespace(full_config_value=lambda k: "Color Change Pause"))
    return o


def gcode(tower=True, bambu=True, order=(1, 0, 1, 2), pause="M400 U1"):
    out = ["; HEADER", f"; printer_model = {'Bambu Lab X1 Carbon' if bambu else 'Voron'}",
           "; filament_colour = #FF0000;#00FF00;#0000FF", "; filament_type = PLA;PLA;PETG",
           f"; machine_pause_gcode = {pause}", "M73 P0 R60"]
    load = (lambda n: [f"M620 S{n}A", f"T{n}", f"M621 S{n}A"]) if bambu else (lambda n: [f"T{n}"])
    out += load(2) + load(0) + load(0)     # start-up flushing, must be ignored
    for i, n in enumerate(order):
        out += ["; CHANGE_LAYER", "; layer num/total_layer_count: 1/4", f"M73 P{i*20} R{60-i*10}", "G1 X1 Y1 E1"]
        out += (["; CP TOOLCHANGE START"] if tower else []) + ["G1 X9 E1", "; filament end gcode "] + load(n) + ["; filament start gcode", "G1 X2 E1"]
    out += ["M620 S65535", "T65535", "M621 S65535", "; end é"]
    return ("\n".join(out) + "\n").encode()


class Base(unittest.TestCase):
    def setUp(self):
        self.orca = sys.modules["orca"] = fake_orca()
        spec = importlib.util.spec_from_file_location("ccp", os.path.join(HERE, "color_change_pause.py"))
        self.m = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.m)
        self.dir = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, self.dir)
        self.cap = self.m.ColorChangePause(); self.cap.on_load(); self.s = self.m.SESSION

    def file(self, data, name=".1.0.gcode"):
        p = os.path.join(self.dir, name); open(p, "wb").write(data); return p

    def event(self, name, code="Ok", index=-1):
        self.cap.on_lifecycle_event(self.orca.LifecycleEvent[name], types.SimpleNamespace(code=self.orca.LifecycleEvtCode[code], index=index))

    def slice(self, path):
        self.event("SliceStarted")
        r = self.cap.execute(types.SimpleNamespace(step=1, gcode_path=path))
        self.event("SlicingJobComplete", "Ok" if r[0] == "ok" else "Error")
        return r

    def without_slots(self, data):
        return re.sub(rb"(?m)^; CCP_SLOT \d+\n.*\n(?:;?G1 E-1 F1800 ?\n.*\n;?G1 E1 F1800 ?\n|.*\n)", b"", data)


class Synthetic(Base):
    def test_finds_changes_and_skips_startup(self):
        for tower in (True, False):
            for bambu in (True, False):
                info = self.m.scan(self.file(gcode(tower, bambu)))
                self.assertEqual([(c["layer"], c["from"], c["to"]) for c in info["changes"]], [(1, 0, 1), (2, 1, 0), (3, 0, 1), (4, 1, 2)])
                self.assertEqual([c["minute"] for c in info["changes"]], [0, 10, 20, 30])

    def test_slot_goes_before_the_change(self):
        # Bambu: after the retraction and lift. Others: before the tower, where they may still ram filament.
        for tower, bambu, first in ((True, True, b"; filament end gcode "), (False, True, b"; filament end gcode "),
                                    (True, False, b"; CP TOOLCHANGE START"), (False, False, b"; filament end gcode ")):
            p = self.file(gcode(tower, bambu)); self.slice(p)
            lines = open(p, "rb").read().split(b"\n")
            for i, l in enumerate(lines):
                if l.startswith(b"; CCP_SLOT"): self.assertEqual(lines[i + 3], first)

    def test_nozzle_swap_retracts_around_the_pause(self):
        strip = (b"; CP TOOLCHANGE START\n; NOZZLE_CHANGE_START OF1 NF2 ON0 NN1\nG1 X1 E1\n"
                 b"; NOZZLE_CHANGE_END OF1 NF2 ON0 NN1\nM400\nM104 T1 S25 N0\n")
        for relative in (True, False):
            src = gcode(True).replace(b"; CP TOOLCHANGE START\n", strip, 1)
            if relative: src = src.replace(b"; HEADER\n", b"; HEADER\n; use_relative_e_distances = 1\n")
            self.s.plates.clear(); p = self.file(src); self.slice(p); size = os.path.getsize(p)
            self.assertNotIn(b"\nG1 E-1", open(p, "rb").read())
            self.s.pick({0, 1}); data = open(p, "rb").read()
            self.assertEqual((len(data), self.without_slots(data)), (size, src))
            lines = data.split(b"\n"); at = [i for i, l in enumerate(lines) if l.startswith(b"; CCP_SLOT")]
            pause = [b"G1 E-1 F1800 ", b"M400 U1 ", b"G1 E1 F1800 "] if relative else [b"M400 U1 "]
            self.assertEqual(lines[at[0] - 1], b"; NOZZLE_CHANGE_END OF1 NF2 ON0 NN1")
            self.assertEqual(lines[at[0] + 2:at[0] + 3 + len(pause)], pause + [b"M400"])
            # The other changes stay on the same nozzle: Orca has already retracted there.
            self.assertEqual(lines[at[1] + 2:at[1] + 4], [b"M400 U1 ", b"; filament end gcode "])
            self.s.pick(set()); self.assertNotIn(b"\nG1 E-1", open(p, "rb").read())

    def test_toggle_keeps_every_other_byte(self):
        src = gcode(); p = self.file(src); self.slice(p); size = os.path.getsize(p)
        self.assertNotIn(b"\nM400 U1", open(p, "rb").read())
        self.s.pick({1, 3}); data = open(p, "rb").read()
        self.assertEqual((data.count(b"\nM400 U1 \n"), data.count(b"\n; PAUSE_PRINTING\n")), (2, 2))
        self.assertEqual(len(data), size); self.assertEqual(self.without_slots(data), src)
        self.s.pick(set()); self.assertNotIn(b"\nM400 U1", open(p, "rb").read())

    def test_rules(self):
        for rule, want in (("none", set()), ("layer1", {0}), ("first", {0, 3}), ("all", {0, 1, 2, 3})):
            self.cap.config = json.dumps({"rule": rule}); self.s.plates.clear()
            self.slice(self.file(gcode())); self.assertEqual(self.s.shown()[1]["picked"], want)

    def test_reslice_keeps_picks_unless_changes_moved(self):
        p = self.file(gcode()); self.slice(p); self.s.pick({2})
        self.file(gcode()); self.slice(p)
        self.assertEqual((self.s.shown()[1]["picked"], self.s.notice), ({2}, ""))
        self.assertEqual(open(p, "rb").read().count(b"\nM400 U1 \n"), 1)
        self.file(gcode(order=(1, 2))); self.slice(p)
        self.assertEqual(self.s.shown()[1]["picked"], set()); self.assertIn("reset", self.s.notice)

    def test_stale_file_is_left_alone(self):
        p = self.file(gcode()); self.slice(p); other = b"x" * 5000; open(p, "wb").write(other)
        self.s.pick({0}); self.assertEqual(open(p, "rb").read(), other)
        self.assertIn("Not saved", self.s.notice); self.assertEqual(self.s.shown()[1]["picked"], set())
        os.remove(p); self.s.pick({0}); self.assertIn("Not saved", self.s.notice)

    def test_no_picking_while_slicing(self):
        self.slice(self.file(gcode())); self.event("SliceStarted"); self.s.pick({0})
        self.assertEqual(self.s.shown()[1]["picked"], set())

    def test_other_printers_apply_on_each_export(self):
        src = gcode(bambu=False, pause="M601")
        p = self.file(src, "a.gcode.pp"); self.file(src, "a.gcode"); self.slice(p); self.s.pick({1})
        self.file(src, "a.gcode.pp"); self.slice(p); data = open(p, "rb").read()
        self.assertEqual((data.count(b"\nM601 \n"), data.count(b"\n;PAUSE_PRINT\n")), (1, 1))

    def test_missing_pause_command(self):
        r = self.slice(self.file(gcode(bambu=False, pause=""))); self.assertEqual(r[0], "fail")
        self.assertEqual(self.m.pause_command("G4\\nM400 U1", True), ["G4", "M400 U1"])

    def test_carriage_return_cannot_escape_an_off_slot(self):
        for pause in ("M400 U1\rM104 S0", "M400 U1\\rM104 S0", "M400 U1\\r\\nM104 S0"):
            p = self.file(gcode(pause=pause)); self.slice(p)
            self.assertIn(b"\n;M400 U1\n;M104 S0\n", open(p, "rb").read())

    def test_does_not_write_through_a_planted_link(self):
        other = self.file(b"precious", "other.txt"); p = self.file(gcode())
        os.symlink(other, p + ".pauses"); self.assertEqual(self.slice(p)[0], "ok")
        self.assertEqual(open(other, "rb").read(), b"precious"); self.assertIn(b"CCP_SLOT", open(p, "rb").read())
        self.assertFalse(os.path.islink(p)); self.assertFalse(os.path.lexists(p + ".pauses"))

    def test_only_hex_colors_reach_the_page(self):
        for text, want in (("#FF0000", "#FF0000"), ("#ff0000AA", "#ff0000"), ("url(//x", "#888888"), ("", "#888888")):
            self.slice(self.file(gcode().replace(b"#FF0000", text.encode())))
            self.assertEqual(self.s.view()["plate"]["filaments"]["0"]["color"], want)

    def test_single_color_untouched(self):
        src = gcode(order=(0, 0)); p = self.file(src); self.slice(p)
        self.assertEqual(open(p, "rb").read(), src); self.assertEqual(self.orca.panels, [])

    def test_plates(self):
        a, b = self.file(gcode(), ".1.0.gcode"), self.file(gcode(order=(1,)), ".1.1.gcode")
        self.slice(a); self.event("PlateSelected", index=1); self.slice(b)
        self.assertEqual(len(self.s.shown()[1]["changes"]), 1)
        self.event("PlateSelected", index=0); self.assertEqual(len(self.s.shown()[1]["changes"]), 4)
        self.event("PlateDeleted", index=0); self.assertEqual(len(self.s.shown()[1]["changes"]), 1)

    def test_slots_use_no_orca_tags_except_the_pause(self):
        # Orca matches most of these by prefix. "; COLOR_CHANGE..." recolored filament 1 in the preview.
        tags = ("FEATURE:", "TYPE:", "WIPE_", "LAYER_", "LINE_WIDTH", "HEIGHT:", "WIDTH:", "CHANGE_LAYER", "COLOR_CHANGE",
                "PAUSE_PRINT", "CUSTOM_GCODE", "MANUAL_TOOL_CHANGE", "PA_CHANGE", "FLUSH_", "VFLUSH_", "EXTERNAL_PURGE",
                "SKIPPABLE_", "SKIPTYPE", "MACHINE_", "NOZZLE_CHANGE", "CP_TOOLCHANGE", "Z_HEIGHT", "Z:", "CONFIG_BLOCK",
                "VT", "VG1", "VM109", "_", "@")
        for bambu in (True, False):
            for on in (True, False):
                lines = self.m.slot(0, ["M400 U1"], on, bambu).decode().splitlines()
                tagged = [l for l in lines if l.startswith(";") and l[1:].strip().startswith(tags)]
                self.assertEqual(tagged, [lines[1]] if on else [])

    def test_panel_opens_and_reopens_after_closing(self):
        p = self.file(gcode()); self.slice(p); self.assertEqual(len(self.orca.panels), 1)
        self.s.on_message({}); self.assertEqual(len(self.orca.panels[0].posts[0]["plate"]["changes"]), 4)
        self.file(gcode()); self.slice(p); self.assertEqual(len(self.orca.panels), 1)   # still open: reused
        self.s.on_close(); self.event("SlicingJobComplete"); self.assertEqual(len(self.orca.panels), 1)   # nothing new sliced
        self.file(gcode()); self.slice(p); self.assertEqual((len(self.orca.panels), self.orca.notes), (2, []))


class RealFiles(Base):
    def test_samples(self):
        files = sorted(glob.glob(os.path.join(os.environ.get("SAMPLES", "/nonexistent"), "*.gcode")))
        if not files: self.skipTest("SAMPLES not set")
        for f in files:
            with self.subTest(os.path.basename(f)):
                src = open(f, "rb").read(); p = self.file(src); self.s.plates.clear()
                self.assertEqual(self.slice(p)[0], "ok")
                n = len(self.s.shown()[1]["changes"]); self.assertEqual(n, src.count(b"\n; CP TOOLCHANGE START"))
                self.s.pick(set(range(0, n, 2))); data = open(p, "rb").read()
                self.assertEqual(data.count(b"\nM400 U1 \n"), len(range(0, n, 2)))
                self.assertEqual(self.without_slots(data), src)
                print(os.path.basename(f), n, "changes", [(c["layer"], c["from"], c["to"], c["minute"]) for c in self.s.shown()[1]["changes"]][:4])


if __name__ == "__main__":
    unittest.main()
