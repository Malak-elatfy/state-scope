"""
Virtual Process Manager v3 - OS Monitoring Dashboard
Round-Robin scheduler simulation (virtual processes, not real OS processes).

Run dashboard :  python process_manager_v3.py
Run tests     :  python process_manager_v3.py --test

Metric definitions
  Waiting Time    = ticks spent in the Ready queue
  Turnaround Time = finish time - arrival time          (completed processes only)
  Response Time   = first CPU start - arrival time      (processes that started)
  CPU Utilization = busy CPU ticks / total ticks * 100
"""
import random
import sys
import unittest

try:
    import tkinter as tk
    from tkinter import ttk, filedialog
except ImportError:          # lets the tests run on machines without a display
    tk = None

BG, CARD, CARD2, TEXT, MUTED, ACCENT = "#0f1117", "#1a1d27", "#262b3b", "#e8e8ef", "#8b90a0", "#6c5ce7"
COLORS = {"Ready": "#f1c40f", "Running": "#2ecc71", "Waiting": "#3498db", "Terminated": "#e74c3c"}
SUSP = "#9b59b6"             # timeline colour for manually suspended
ALLOWED = {("Ready", "Running"), ("Running", "Ready"), ("Running", "Waiting"),
           ("Waiting", "Ready"), ("Ready", "Waiting"),
           ("Ready", "Terminated"), ("Running", "Terminated"), ("Waiting", "Terminated")}


# ================================================================ MODEL
class Process:
    def __init__(self, pid, name, burst, arrival):
        self.pid, self.name, self.burst, self.left = pid, name, burst, burst
        self.state, self.wait_reason, self.wait = "Ready", None, 0   # reason: None | "I/O" | "Manual"
        self.arrival, self.first_run, self.finish, self.completed = arrival, None, None, False
        self.hist = []        # label per tick: Ready/Running/Waiting/Suspended/Terminated

    def turnaround(self):
        return None if self.finish is None else self.finish - self.arrival

    def response(self):
        return None if self.first_run is None else self.first_run - self.arrival

    def label(self):
        return self.state + {"I/O": " (I/O)", "Manual": " (suspended)"}.get(self.wait_reason, "")


class Manager:
    def __init__(self, quantum=3, io_prob=0.15, seed=None):
        self.quantum, self.io_prob, self.rng = quantum, io_prob, random.Random(seed)
        self.reset()

    def reset(self):
        self.procs, self.queue, self.logs, self.flash = [], [], [], set()
        self.time = self.used = self.busy = self.n = self.switches = 0
        self.last = None

    def log(self, msg):
        self.logs.append(f"[t={self.time:>3}] {msg}")

    def active(self):
        return [p for p in self.procs if p.state != "Terminated"]

    def running(self):
        return next((p for p in self.procs if p.state == "Running"), None)

    def set_state(self, p, new, why, reason=None, fin=0):
        if (p.state, new) not in ALLOWED:          # every transition is validated
            return False
        old, p.state = p.state, new
        p.wait_reason = reason if new == "Waiting" else None
        if p in self.queue:
            self.queue.remove(p)
        if new == "Ready":
            self.queue.append(p)
        if new == "Terminated":
            p.finish = self.time + fin
        self.flash.add((old, new))
        self.log(f"{p.name}: {old} -> {new}" + (f" [{reason}]" if reason else "") + f"  ({why})")
        return True

    # ---- user operations, all return (ok, message)
    def create(self, name="", burst=""):
        names, k = {p.name for p in self.procs}, self.n + 1
        while f"P{k}" in names:
            k += 1
        name = name.strip() or f"P{k}"
        if name in names:
            return False, f"Name '{name}' already exists"
        if str(burst).strip() == "":
            b = self.rng.randint(5, 12)
        elif str(burst).strip().isdigit() and 1 <= int(burst) <= 30:
            b = int(burst)
        else:
            return False, "Burst must be a number between 1 and 30"
        self.n += 1
        p = Process(self.n, name, b, self.time)
        self.procs.append(p)
        self.queue.append(p)
        self.log(f"{name} created (burst={b})")
        return True, f"{name} created"

    def suspend(self, p):
        if p.state not in ("Ready", "Running"):
            return False, f"{p.name} is {p.state}: only Ready/Running can be suspended"
        self.set_state(p, "Waiting", "suspended by user", reason="Manual")
        return True, f"{p.name} suspended"

    def resume(self, p):
        if p.state != "Waiting" or p.wait_reason != "Manual":
            return False, f"{p.name} was not suspended by the user"
        self.set_state(p, "Ready", "resumed by user")
        return True, f"{p.name} resumed"

    def terminate(self, p):
        if p.state == "Terminated":
            return False, f"{p.name} is already terminated"
        self.set_state(p, "Terminated", "killed by user")
        return True, f"{p.name} terminated"

    # ---- one CPU clock tick: dispatch -> record -> execute -> I/O countdown
    def tick(self):
        if not self.active():
            return False
        self.flash.clear()
        if not self.running() and self.queue:                       # 1) dispatcher
            p = self.queue[0]
            self.set_state(p, "Running", "dispatched")
            self.used = 0
            if p.first_run is None:
                p.first_run = self.time
            if p is not self.last:
                self.switches += 1
            self.last = p
        for p in self.procs:                                        # 2) timeline record
            if not p.hist or p.hist[-1] != "Terminated":
                p.hist.append("Suspended" if p.wait_reason == "Manual" else p.state)
        io_waiting = [p for p in self.procs if p.state == "Waiting" and p.wait_reason == "I/O"]
        run = self.running()                                        # 3) execute one tick
        if run:
            run.left -= 1
            self.used += 1
            self.busy += 1
            if run.left <= 0:
                run.completed = True
                self.set_state(run, "Terminated", "burst finished", fin=1)
            elif self.rng.random() < self.io_prob:
                run.wait = self.rng.randint(2, 4)
                self.set_state(run, "Waiting", f"I/O request, {run.wait} ticks", reason="I/O")
            elif self.used >= self.quantum:
                self.set_state(run, "Ready", "quantum expired")
        for p in io_waiting:                                        # 4) I/O countdown
            p.wait -= 1
            if p.wait <= 0:
                self.set_state(p, "Ready", "I/O finished")
        self.time += 1
        return True

    def metrics(self):
        avg = lambda xs: sum(xs) / len(xs) if xs else 0
        return {"cpu": 100 * self.busy / self.time if self.time else 0,
                "wait": avg([p.hist.count("Ready") for p in self.procs]),
                "turn": avg([p.turnaround() for p in self.procs if p.completed]),
                "resp": avg([p.response() for p in self.procs if p.first_run is not None])}


def compare_quantum(bursts, io_prob=0.0, quanta=range(1, 9)):
    """Run the same workload with different quanta -> [(q, wait, turnaround, response, switches)]"""
    out = []
    for q in quanta:
        m = Manager(q, io_prob, seed=1)
        for b in bursts:
            m.create("", str(b))
        while m.tick() and m.time < 5000:
            pass
        mt = m.metrics()
        out.append((q, mt["wait"], mt["turn"], mt["resp"], m.switches))
    return out


# ================================================================ TESTS
class SchedulerTests(unittest.TestCase):
    def mk(self, bursts, q=3, io=0.0):
        m = Manager(q, io, seed=1)
        for b in bursts:
            m.create("", str(b))
        return m

    def test_validation(self):
        m = self.mk([3])
        self.assertFalse(m.create("P1", "4")[0])
        self.assertFalse(m.create("x", "0")[0])
        self.assertFalse(m.create("y", "abc")[0])
        self.assertTrue(m.create("z", "")[0])

    def test_round_robin_order(self):
        m = self.mk([4, 4], q=2)
        while m.tick():
            pass
        self.assertEqual(m.procs[0].hist, ["Running"] * 2 + ["Ready"] * 2 + ["Running"] * 2 + ["Terminated"])

    def test_io_wait_is_exact(self):
        m = self.mk([6], io=1.0)
        m.tick()
        p = m.procs[0]
        n = p.wait
        self.assertEqual(p.wait_reason, "I/O")
        for _ in range(n):
            m.tick()
        self.assertEqual(p.hist.count("Waiting"), n)
        self.assertEqual(p.state, "Ready")

    def test_manual_suspend_resume(self):
        m = self.mk([5, 5])
        m.tick()
        p = m.procs[0]
        self.assertTrue(m.suspend(p)[0])
        self.assertEqual(p.wait_reason, "Manual")
        for _ in range(5):
            m.tick()
        self.assertEqual(p.state, "Waiting")          # not auto-resumed like I/O
        self.assertTrue(m.resume(p)[0])
        self.assertEqual(p.state, "Ready")
        self.assertFalse(m.resume(p)[0])

    def test_invalid_operations(self):
        m = self.mk([3])
        p = m.procs[0]
        self.assertTrue(m.terminate(p)[0])
        self.assertFalse(m.suspend(p)[0])
        self.assertFalse(m.terminate(p)[0])
        self.assertFalse(m.set_state(p, "Running", "illegal"))

    def test_single_process_metrics(self):
        m = self.mk([4])
        while m.tick():
            pass
        p, mt = m.procs[0], m.metrics()
        self.assertEqual((p.turnaround(), p.response(), mt["wait"], mt["cpu"]), (4, 0, 0, 100))

    def test_killed_not_counted_in_turnaround(self):
        m = self.mk([2, 9])
        m.terminate(m.procs[1])
        while m.tick():
            pass
        self.assertEqual(m.metrics()["turn"], 2)

    def test_large_quantum_equals_fcfs(self):
        _, wait, turn, _, _ = compare_quantum([5, 3, 8], quanta=[8])[0]
        self.assertAlmostEqual(wait, 13 / 3)
        self.assertAlmostEqual(turn, 29 / 3)

    def test_small_quantum_more_switches(self):
        r = compare_quantum([6, 6, 6], quanta=[1, 6])
        self.assertGreater(r[0][4], r[1][4])


# ================================================================ GUI
class App:
    POS = {"Ready": (100, 120), "Running": (310, 120), "Terminated": (520, 120), "Waiting": (205, 245)}
    ARROWS = [("Ready", "Running", [(162, 105), (248, 105)], "dispatch", (205, 94)),
              ("Running", "Ready", [(248, 137), (162, 137)], "timeout", (205, 150)),
              ("Running", "Terminated", [(372, 120), (458, 120)], "exit / kill", (415, 108)),
              ("Ready", "Terminated", [(100, 80), (100, 38), (520, 38), (520, 80)], "kill", (310, 28)),
              ("Waiting", "Terminated", [(267, 235), (500, 160)], "kill", (405, 208)),
              ("Running", "Waiting", [(290, 160), (240, 205)], "I/O request", (275, 182)),
              ("Waiting", "Ready", [(175, 205), (140, 160)], "I/O done", (172, 182)),
              ("Ready", "Waiting", [(75, 160), (143, 228)], "suspend", (58, 205))]

    def __init__(self, root):
        self.root, self.m = root, Manager()
        self.auto, self.shown, self.sel_pid = False, 0, None
        self.name, self.burst = tk.StringVar(), tk.StringVar()
        self.q, self.io, self.speed = tk.StringVar(value="3"), tk.StringVar(value="15"), tk.IntVar(value=700)
        self.search, self.flt = tk.StringVar(), tk.StringVar(value="All")
        root.title("Virtual Process Manager - OS Monitoring Dashboard")
        root.configure(bg=BG)
        self.style()
        self.build_header()
        self.build_cards()
        self.build_left()
        self.build_center()
        self.build_right()
        self.build_log()
        for b in ("6", "4", "8"):
            self.m.create("", b)
        self.settings()
        self.search.trace_add("write", lambda *a: self.refresh())
        self.refresh()
        self.loop()

    # ---------- small widget helpers
    def style(self):
        s = ttk.Style()
        s.theme_use("clam")
        s.configure("Treeview", background=CARD, fieldbackground=CARD, foreground=TEXT,
                    rowheight=22, borderwidth=0, font=("Segoe UI", 9))
        s.configure("Treeview.Heading", background=CARD2, foreground=MUTED, relief="flat",
                    font=("Segoe UI", 8, "bold"))
        s.map("Treeview", background=[("selected", ACCENT)], foreground=[("selected", "white")])
        s.configure("TCombobox", fieldbackground=CARD2, background=CARD2, foreground=TEXT)

    def card(self, parent, title):
        f = tk.Frame(parent, bg=CARD, padx=10, pady=8)
        tk.Label(f, text=title, bg=CARD, fg=MUTED, font=("Segoe UI", 8, "bold")).pack(anchor="w")
        return f

    def btn(self, parent, text, cmd, color=CARD2, w=9):
        return tk.Button(parent, text=text, command=cmd, bg=color, fg="white", activebackground=ACCENT,
                         activeforeground="white", relief="flat", bd=0, padx=4, pady=4, width=w,
                         cursor="hand2", font=("Segoe UI", 9, "bold"), disabledforeground="#555")

    def entry(self, parent, var, w=10):
        return tk.Entry(parent, textvariable=var, width=w, bg=CARD2, fg=TEXT,
                        insertbackground=TEXT, relief="flat")

    def spin(self, parent, var, lo, hi, step=1):
        return tk.Spinbox(parent, from_=lo, to=hi, increment=step, width=5, textvariable=var,
                          bg=CARD2, fg=TEXT, buttonbackground=CARD2, relief="flat", command=self.settings)

    # ---------- layout
    def build_header(self):
        h = tk.Frame(self.root, bg=BG)
        h.grid(row=0, column=0, columnspan=3, sticky="we", padx=10, pady=(8, 2))
        tk.Label(h, text="Virtual Process Manager", bg=BG, fg=TEXT, font=("Segoe UI", 17, "bold")).pack(side="left")
        tk.Label(h, text="   OS MONITORING SYSTEM · LIVE SIMULATION", bg=BG, fg=MUTED,
                 font=("Segoe UI", 9)).pack(side="left", pady=(7, 0))
        self.pill = tk.Label(h, text="", fg="white", font=("Segoe UI", 9, "bold"), padx=10, pady=3)
        self.pill.pack(side="right")

    def build_cards(self):
        row = tk.Frame(self.root, bg=BG)
        row.grid(row=1, column=0, columnspan=3, sticky="we", padx=10, pady=4)
        self.cv_, self.cs_ = {}, {}
        for key, title, sub in (("total", "TOTAL PROCESSES", "All processes"),
                                ("cpu", "CPU UTILIZATION", "Simulation average"),
                                ("run", "RUNNING", "Active on CPU"),
                                ("clock", "SYSTEM CLOCK", "Elapsed ticks")):
            c = self.card(row, title)
            c.pack(side="left", fill="x", expand=True, padx=3)
            self.cv_[key] = tk.Label(c, bg=CARD, fg=TEXT, font=("Segoe UI", 22, "bold"))
            self.cv_[key].pack(anchor="w")
            self.cs_[key] = tk.Label(c, text=sub, bg=CARD, fg=MUTED, font=("Segoe UI", 8))
            self.cs_[key].pack(anchor="w")

    def build_left(self):
        left = tk.Frame(self.root, bg=BG)
        left.grid(row=2, column=0, rowspan=2, sticky="n", padx=(10, 3), pady=3)
        c = self.card(left, "PROCESS CONTROL")
        c.pack(fill="x", pady=3)
        g = tk.Frame(c, bg=CARD)
        g.pack(pady=4)
        self.b_start = self.btn(g, "▶ Start", self.start, "#1e8449", 8)
        self.b_pause = self.btn(g, "Ⅱ Pause", self.pause, "#b9770e", 8)
        self.b_start.grid(row=0, column=0, padx=2, pady=2)
        self.b_pause.grid(row=0, column=1, padx=2, pady=2)
        self.btn(g, "↻ Step", self.step, ACCENT, 8).grid(row=1, column=0, padx=2, pady=2)
        self.btn(g, "Reset", self.reset, "#922b21", 8).grid(row=1, column=1, padx=2, pady=2)
        s = tk.Frame(c, bg=CARD)
        s.pack()
        for r, (t, var, lo, hi, st) in enumerate((("Quantum", self.q, 1, 10, 1), ("I/O %", self.io, 0, 100, 5))):
            tk.Label(s, text=t, bg=CARD, fg=TEXT).grid(row=r, column=0, sticky="w")
            self.spin(s, var, lo, hi, st).grid(row=r, column=1, padx=6, pady=2)
        tk.Scale(c, from_=100, to=1500, orient="horizontal", variable=self.speed, label="Speed (ms / tick)",
                 bg=CARD, fg=MUTED, troughcolor=CARD2, highlightthickness=0, length=170).pack()
        self.summary = tk.Label(c, bg=CARD, fg=MUTED, font=("Segoe UI", 8))
        self.summary.pack()
        self.btn(c, "📊 Compare quantum", self.compare, CARD2, 20).pack(pady=3)

        c = self.card(left, "CREATE PROCESS  (empty = auto)")
        c.pack(fill="x", pady=3)
        f = tk.Frame(c, bg=CARD)
        f.pack()
        tk.Label(f, text="Name", bg=CARD, fg=TEXT).grid(row=0, column=0, sticky="w")
        self.entry(f, self.name).grid(row=0, column=1, padx=4, pady=2)
        tk.Label(f, text="Burst", bg=CARD, fg=TEXT).grid(row=1, column=0, sticky="w")
        self.entry(f, self.burst).grid(row=1, column=1, padx=4, pady=2)
        self.btn(c, "+ Create", self.create, ACCENT, 20).pack(pady=3)

        c = self.card(left, "ACTIONS ON SELECTED PROCESS")
        c.pack(fill="x", pady=3)
        for t, fn, col in (("Ⅱ Suspend", "suspend", "#b9770e"), ("▶ Resume", "resume", "#1e8449"),
                           ("✖ Terminate", "terminate", "#922b21")):
            self.btn(c, t, lambda fn=fn: self.act(fn), col, 20).pack(pady=1)

        c = self.card(left, "PROCESS STATE DISTRIBUTION")
        c.pack(fill="x", pady=3)
        self.dist = tk.Canvas(c, width=200, height=104, bg=CARD, highlightthickness=0)
        self.dist.pack()

    def build_center(self):
        c = self.card(self.root, "PROCESS STATE VISUALIZATION")
        c.grid(row=2, column=1, sticky="n", padx=3, pady=3)
        self.cv = tk.Canvas(c, width=620, height=295, bg=CARD, highlightthickness=0)
        self.cv.pack()
        g = self.card(self.root, "PROCESS TIMELINE (GANTT)")
        g.grid(row=3, column=1, sticky="n", padx=3, pady=3)
        self.tl = tk.Canvas(g, width=620, height=160, bg=CARD, highlightthickness=0)
        self.tl.pack()

    def build_right(self):
        r = tk.Frame(self.root, bg=BG)
        r.grid(row=2, column=2, rowspan=2, sticky="n", padx=(3, 10), pady=3)
        c = self.card(r, "PROCESS TABLE")
        c.pack(fill="x")
        f = tk.Frame(c, bg=CARD)
        f.pack(fill="x", pady=3)
        self.entry(f, self.search, 16).pack(side="left")
        tk.Label(f, text=" 🔍 name", bg=CARD, fg=MUTED).pack(side="left")
        cb = ttk.Combobox(f, textvariable=self.flt, values=["All"] + list(COLORS), width=10, state="readonly")
        cb.pack(side="right")
        cb.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        cols = (("pid", "PID", 40), ("name", "Process", 80), ("state", "State", 120),
                ("burst", "Burst", 45), ("left", "Left", 40), ("wait", "Wait", 40))
        self.tree = ttk.Treeview(c, columns=[k for k, _, _ in cols], show="headings", height=8)
        for k, t, w in cols:
            self.tree.heading(k, text=t)
            self.tree.column(k, width=w, anchor="center")
        for st, col in COLORS.items():
            self.tree.tag_configure(st, foreground=col)
        self.tree.pack(fill="x")
        self.tree.bind("<<TreeviewSelect>>", self.on_select)

        c = self.card(r, "PROCESS DETAILS")
        c.pack(fill="x", pady=4)
        self.det = tk.Label(c, bg=CARD, fg=TEXT, justify="left", anchor="w", width=46, height=5,
                            font=("Consolas", 9))
        self.det.pack()

        c = self.card(r, "PERFORMANCE ANALYTICS")
        c.pack(fill="x")
        g = tk.Frame(c, bg=CARD)
        g.pack(fill="x")
        self.mv = {}
        for i, (k, t) in enumerate((("cpu", "CPU UTILIZATION"), ("wait", "AVG WAITING (all)"),
                                    ("turn", "AVG TURNAROUND (done)"), ("resp", "AVG RESPONSE (started)"))):
            tk.Label(g, text=t, bg=CARD, fg=MUTED, font=("Segoe UI", 7, "bold")).grid(
                row=(i // 2) * 2, column=i % 2, sticky="w", padx=8)
            self.mv[k] = tk.Label(g, bg=CARD, fg=TEXT, font=("Segoe UI", 15, "bold"))
            self.mv[k].grid(row=(i // 2) * 2 + 1, column=i % 2, sticky="w", padx=8)
        self.btn(c, "Export report", self.export, CARD2, 20).pack(pady=(6, 0))

    def build_log(self):
        c = self.card(self.root, "SYSTEM EVENT LOGS")
        c.grid(row=4, column=0, columnspan=3, sticky="we", padx=10, pady=3)
        self.logbox = tk.Text(c, height=5, bg=CARD2, fg=TEXT, font=("Consolas", 8), relief="flat")
        self.logbox.pack(fill="x")
        self.status = tk.Label(self.root, bg=BG, fg=MUTED, anchor="w")
        self.status.grid(row=5, column=0, columnspan=3, sticky="we", padx=12)

    # ---------- actions
    def selected(self):
        return next((p for p in self.m.procs if p.pid == self.sel_pid), None)

    def on_select(self, _event=None):
        sel = self.tree.selection()
        if sel:
            self.sel_pid = int(sel[0])
            self.update_details()
            self.draw_diagram()

    def say(self, ok, msg):
        self.status.config(text=msg, fg="#2ecc71" if ok else "#e74c3c")

    def settings(self):
        try:
            self.m.quantum = max(1, min(10, int(self.q.get())))
            self.m.io_prob = max(0, min(100, int(self.io.get()))) / 100
        except ValueError:
            self.say(False, "Quantum and I/O must be numbers")
        self.summary.config(text=f"Quantum: {self.m.quantum} ticks · I/O probability: {int(self.m.io_prob * 100)}%")

    def create(self):
        self.say(*self.m.create(self.name.get(), self.burst.get()))
        self.name.set("")
        self.burst.set("")
        self.refresh()

    def act(self, op):
        p = self.selected()
        self.say(*getattr(self.m, op)(p)) if p else self.say(False, "Select a process from the table first")
        self.refresh()

    def step(self):
        self.settings()
        if not self.m.tick():
            self.auto = False
            self.say(False, "No active processes - create one or press Reset")
        self.refresh()

    def start(self):
        self.auto = True
        self.refresh()

    def pause(self):
        self.auto = False
        self.refresh()

    def reset(self):
        self.auto, self.sel_pid, self.shown = False, None, 0
        self.m.reset()
        self.tree.delete(*self.tree.get_children())
        self.logbox.delete("1.0", "end")
        self.say(True, "Simulation reset")
        self.refresh()

    def loop(self):
        if self.auto:
            self.step()
        self.root.after(self.speed.get(), self.loop)

    def export(self):
        path = filedialog.asksaveasfilename(defaultextension=".txt", initialfile="report.txt")
        if not path:
            return
        m, mt = self.m, self.m.metrics()
        with open(path, "w", encoding="utf-8") as f:
            f.write(__doc__.split("Metric definitions")[1].join(["Metric definitions", ""]) + "\n")
            f.write(f"Simulation: {m.time} ticks, quantum={m.quantum}, context switches={m.switches}\n")
            f.write(f"CPU {mt['cpu']:.1f}% | wait {mt['wait']:.2f} | turnaround {mt['turn']:.2f} | "
                    f"response {mt['resp']:.2f}\n\n")
            for p in m.procs:
                f.write(f"{p.name}: burst={p.burst} state={p.label()} wait={p.hist.count('Ready')} "
                        f"turnaround={p.turnaround()} response={p.response()}\n")
            f.write("\nEvent log:\n" + "\n".join(m.logs))
        self.say(True, f"Report saved: {path}")

    def compare(self):
        bursts = [p.burst for p in self.m.procs]
        if len(bursts) < 2:
            return self.say(False, "Create at least 2 processes to compare")
        data = compare_quantum(bursts)
        w = tk.Toplevel(self.root)
        w.title("Quantum comparison")
        w.configure(bg=BG)
        c = tk.Canvas(w, width=560, height=330, bg=CARD, highlightthickness=0)
        c.pack(padx=10, pady=10)
        c.create_text(280, 16, fill=TEXT, font=("Segoe UI", 10, "bold"),
                      text="Round Robin: effect of quantum (same workload, I/O disabled)")
        mx, base = max(max(d[1], d[2]) for d in data) or 1, 270
        for i, (q, wt, tt, _, sw) in enumerate(data):
            x = 45 + i * 64
            for j, (v, col) in enumerate(((wt, "#3498db"), (tt, "#e67e22"))):
                h = 200 * v / mx
                c.create_rectangle(x + j * 22, base - h, x + j * 22 + 20, base, fill=col, outline="")
                c.create_text(x + j * 22 + 10, base - h - 8, text=f"{v:.1f}", fill=TEXT, font=("Segoe UI", 7))
            c.create_text(x + 21, base + 12, text=f"q={q}", fill=TEXT, font=("Segoe UI", 8, "bold"))
            c.create_text(x + 21, base + 26, text=f"{sw} switches", fill=MUTED, font=("Segoe UI", 7))
        c.create_rectangle(150, 305, 162, 317, fill="#3498db", outline="")
        c.create_text(167, 311, text="Avg waiting", anchor="w", fill=TEXT, font=("Segoe UI", 8))
        c.create_rectangle(290, 305, 302, 317, fill="#e67e22", outline="")
        c.create_text(307, 311, text="Avg turnaround", anchor="w", fill=TEXT, font=("Segoe UI", 8))

    # ---------- drawing / refreshing
    def refresh(self):
        m = self.m
        mt, run = m.metrics(), m.running()
        cnt = {s: sum(p.state == s for p in m.procs) for s in COLORS}
        self.cv_["total"].config(text=f"{len(m.procs):02d}")
        self.cv_["cpu"].config(text=f"{mt['cpu']:.0f}%")
        self.cv_["run"].config(text=f"{cnt['Running']:02d}")
        self.cs_["run"].config(text=f"On CPU: {run.name}" if run else "CPU idle")
        self.cv_["clock"].config(text=f"{m.time:03d}")
        active = bool(m.active())
        text, col = (("● SYSTEM ACTIVE", "#1e8449") if self.auto and active else
                     ("● IDLE", "#566573") if not active else ("● PAUSED", "#b9770e"))
        self.pill.config(text=text, bg=col)
        self.b_start.config(state="disabled" if self.auto else "normal")
        self.b_pause.config(state="normal" if self.auto else "disabled")
        for k, fmt in (("cpu", "{:.0f}%"), ("wait", "{:.2f}"), ("turn", "{:.2f}"), ("resp", "{:.2f}")):
            self.mv[k].config(text=fmt.format(mt[k]))
        self.draw_diagram()
        self.draw_gantt()
        self.draw_dist(cnt)
        self.refresh_table()
        self.update_details()
        for line in m.logs[self.shown:]:
            self.logbox.insert("end", line + "\n")
        self.logbox.see("end")
        self.shown = len(m.logs)

    def draw_diagram(self):
        c, m = self.cv, self.m
        c.delete("all")
        for a, b, pts, label, (lx, ly) in self.ARROWS:      # all 8 legal transitions
            hot = (a, b) in m.flash
            col = "#ff79c6" if hot else "#5d6378"
            c.create_line(*[v for pt in pts for v in pt], arrow="last", width=4 if hot else 1.5, fill=col)
            c.create_text(lx, ly, text=label, fill=col if hot else MUTED, font=("Segoe UI", 8, "bold" if hot else "normal"))
        for st, (x, y) in self.POS.items():
            procs = [p for p in m.procs if p.state == st]
            c.create_rectangle(x - 62, y - 40, x + 62, y + 40, fill=CARD2, outline=COLORS[st], width=2)
            c.create_text(x, y - 27, text=f"{st} · {len(procs)}", fill=COLORS[st], font=("Segoe UI", 10, "bold"))
            for i, p in enumerate(procs[:8]):
                px, py = x - 42 + (i % 4) * 28, y - 4 + (i // 4) * 26
                if i == 7 and len(procs) > 8:                  # overflow protection
                    c.create_text(px, py + 10, text=f"+{len(procs) - 7}", fill=TEXT, font=("Segoe UI", 9, "bold"))
                    break
                sel = p.pid == self.sel_pid
                c.create_oval(px - 12, py - 2, px + 12, py + 22, fill=COLORS[st] if st == "Running" else "white",
                              outline=ACCENT if sel else "", width=3)
                c.create_text(px, py + 10, text=f"{p.pid:02d}", fill="black", font=("Segoe UI", 8, "bold"))
        c.create_text(612, 288, anchor="se", fill=MUTED, font=("Segoe UI", 7),
                      text=f"Quantum {m.quantum} · manual suspend/resume = Ready/Running ⇄ Waiting")

    def draw_gantt(self):
        t, m = self.tl, self.m
        t.delete("all")
        t0 = max(0, m.time - 46)
        for r, p in enumerate(m.procs[-7:]):
            y = 4 + r * 17
            t.create_text(6, y + 7, text=p.name[:6], anchor="w", fill=TEXT, font=("Segoe UI", 8))
            for i, st in enumerate(p.hist):
                if p.arrival + i >= t0:
                    x = 58 + (p.arrival + i - t0) * 12
                    t.create_rectangle(x, y, x + 11, y + 14, fill=COLORS.get(st, SUSP), outline="")
        for i, (name, col) in enumerate(list(COLORS.items()) + [("Suspended", SUSP)]):
            t.create_rectangle(60 + i * 110, 142, 72 + i * 110, 154, fill=col, outline="")
            t.create_text(77 + i * 110, 148, text=name, anchor="w", fill=MUTED, font=("Segoe UI", 8))

    def draw_dist(self, cnt):
        d, total = self.dist, max(1, len(self.m.procs))
        d.delete("all")
        x = 0
        for st, col in COLORS.items():
            w = 200 * cnt[st] / total
            d.create_rectangle(x, 2, x + w, 16, fill=col, outline="")
            x += w
        if not self.m.procs:
            d.create_rectangle(0, 2, 200, 16, fill=CARD2, outline="")
        for i, (st, col) in enumerate(COLORS.items()):
            d.create_text(4, 32 + i * 18, text=f"●  {st}", anchor="w", fill=col, font=("Segoe UI", 9, "bold"))
            d.create_text(196, 32 + i * 18, text=str(cnt[st]), anchor="e", fill=TEXT, font=("Segoe UI", 9, "bold"))

    def refresh_table(self):
        q, f = self.search.get().strip().lower(), self.flt.get()
        vis = [p for p in self.m.procs if q in p.name.lower() and f in ("All", p.state)]
        keep = {str(p.pid) for p in vis}
        for iid in self.tree.get_children():
            if iid not in keep:
                self.tree.delete(iid)
        for i, p in enumerate(vis):
            vals = (f"{p.pid:03d}", p.name, p.label(), p.burst, max(p.left, 0), p.hist.count("Ready"))
            if self.tree.exists(str(p.pid)):
                self.tree.item(str(p.pid), values=vals, tags=(p.state,))
            else:
                self.tree.insert("", i, iid=str(p.pid), values=vals, tags=(p.state,))

    def update_details(self):
        p = self.selected()
        if not p:
            self.det.config(text="Select a process in the table\nto see its details.")
            return
        row = lambda a, b, c, d: f"{a:<11}{str(b):<11}{c:<11}{d}\n"
        self.det.config(text=
            row("PID", f"{p.pid:03d}", "State", p.label()) +
            row("Burst", p.burst, "Remaining", max(p.left, 0)) +
            row("Arrival", p.arrival, "Waiting", p.hist.count("Ready")) +
            row("Response", p.response(), "Turnaround", p.turnaround()) +
            row("I/O ticks", p.hist.count("Waiting"), "Suspended", p.hist.count("Suspended")))


def main():
    if "--test" in sys.argv:
        unittest.main(argv=[sys.argv[0], "-v"])
    elif tk is None:
        print("tkinter is not installed - cannot open the dashboard.")
    else:
        root = tk.Tk()
        App(root)
        root.mainloop()


if __name__ == "__main__":
    main()
