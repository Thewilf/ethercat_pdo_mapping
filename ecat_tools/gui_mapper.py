"""Tk GUI: load an ESI file, pick PDO entries, export the mapping JSON."""

import json
import os
import re
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .codegen import c_ident
from .esi import EsiError, build_json, list_devices, parse_esi

FONT_TITLE = ("Segoe UI", 11, "bold")
FONT_NORMAL = ("Segoe UI", 9)
FONT_MONO = ("Consolas", 9)

BG = "#1e1e2e"
BG2 = "#2a2a3e"
BG3 = "#313145"
ACCENT = "#7c6af7"
ACCENT2 = "#a78bfa"
TEXT = "#e2e8f0"
TEXT_DIM = "#94a3b8"
SUCCESS = "#34d399"
DANGER = "#f87171"
BORDER = "#3f3f5c"

class PDOMapperApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("EtherCAT ESI → JSON PDO Mapper")
        self.geometry("1280x820")
        self.minsize(1000, 700)
        self.configure(bg=BG)

        self.esi_data = None
        self.esi_path = tk.StringVar()

        # Per-entry BooleanVar maps: rx_vars[pdo_idx][entry_idx], tx_vars[...]
        self.rx_vars = {}
        self.tx_vars = {}

        self._build_styles()
        self._build_ui()

    # ── Style setup ──────────────────────────────────────────────────────────

    def _build_styles(self):
        style = ttk.Style(self)
        style.theme_use("clam")

        style.configure(".", background=BG, foreground=TEXT, font=FONT_NORMAL,
                        borderwidth=0, relief="flat")
        style.configure("TFrame", background=BG)
        style.configure("Card.TFrame", background=BG2)
        style.configure("TLabel", background=BG, foreground=TEXT, font=FONT_NORMAL)
        style.configure("Title.TLabel", background=BG2, foreground=ACCENT2,
                        font=FONT_TITLE)
        style.configure("Dim.TLabel", background=BG2, foreground=TEXT_DIM,
                        font=FONT_NORMAL)
        style.configure("TEntry", fieldbackground=BG3, foreground=TEXT,
                        insertcolor=TEXT, borderwidth=1, relief="solid",
                        font=FONT_NORMAL)
        style.map("TEntry", fieldbackground=[("focus", BG3)])
        style.configure("TButton", background=ACCENT, foreground="#ffffff",
                        font=("Segoe UI", 9, "bold"), padding=(10, 5),
                        borderwidth=0, relief="flat")
        style.map("TButton",
                  background=[("active", ACCENT2), ("pressed", "#5b4ed6")])
        style.configure("Danger.TButton", background=DANGER, foreground="#fff")
        style.map("Danger.TButton", background=[("active", "#ef4444")])
        style.configure("Success.TButton", background=SUCCESS, foreground="#111")
        style.map("Success.TButton", background=[("active", "#10b981")])

        style.configure("Treeview", background=BG3, foreground=TEXT,
                        fieldbackground=BG3, borderwidth=0,
                        rowheight=22, font=FONT_NORMAL)
        style.configure("Treeview.Heading", background=BG2, foreground=ACCENT2,
                        font=("Segoe UI", 9, "bold"), borderwidth=0)
        style.map("Treeview", background=[("selected", ACCENT)],
                  foreground=[("selected", "#fff")])
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure("TNotebook.Tab", background=BG3, foreground=TEXT_DIM,
                        font=FONT_NORMAL, padding=(12, 6))
        style.map("TNotebook.Tab",
                  background=[("selected", ACCENT)],
                  foreground=[("selected", "#fff")])
        style.configure("TCheckbutton", background=BG2, foreground=TEXT,
                        font=FONT_NORMAL, indicatorcolor=ACCENT)
        style.map("TCheckbutton",
                  indicatorcolor=[("selected", ACCENT2)])
        style.configure("TScrollbar", background=BG3, troughcolor=BG2,
                        arrowcolor=TEXT_DIM, borderwidth=0)
        style.configure("TCombobox", fieldbackground=BG3, background=BG3, foreground=TEXT, arrowcolor=TEXT)
        style.map("TCombobox", fieldbackground=[("readonly", BG3)], foreground=[("readonly", TEXT)],
                  selectbackground=[("readonly", BG3)], selectforeground=[("readonly", TEXT)])

    # ── UI construction ───────────────────────────────────────────────────────

    def _build_ui(self):
        # Top bar
        top = tk.Frame(self, bg=ACCENT, height=48)
        top.pack(fill="x")
        tk.Label(top, text="⚡  EtherCAT ESI → JSON PDO Mapper",
                 bg=ACCENT, fg="#fff",
                 font=("Segoe UI", 13, "bold")).pack(side="left", padx=18, pady=10)

        # Main horizontal split
        main = ttk.Frame(self)
        main.pack(fill="both", expand=True, padx=12, pady=8)

        left = ttk.Frame(main, style="Card.TFrame", width=310)
        left.pack(side="left", fill="y", padx=(0, 8))
        left.pack_propagate(False)

        right = ttk.Frame(main)
        right.pack(side="left", fill="both", expand=True)

        self._build_left_panel(left)
        self._build_right_panel(right)

    # ── Left panel ────────────────────────────────────────────────────────────

    def _build_left_panel(self, parent):
        pad = dict(padx=12, pady=4)

        # ── ESI file ──
        sec = self._section(parent, "📂  ESI File")
        ttk.Label(sec, text="ESI file path:", style="Dim.TLabel").pack(anchor="w", **pad)

        row = ttk.Frame(sec, style="Card.TFrame")
        row.pack(fill="x", padx=12, pady=(0, 4))
        ttk.Entry(row, textvariable=self.esi_path, width=22).pack(side="left",
            fill="x", expand=True, padx=(0, 4), pady=4)
        ttk.Button(row, text="Browse", command=self._browse_esi).pack(side="left")

        self._dev_choice = tk.StringVar()
        self._dev_combo = ttk.Combobox(sec, textvariable=self._dev_choice, state="readonly")
        self._dev_combo.pack(fill="x", padx=12, pady=(0, 4))
        self._dev_combo.pack_forget()          # shown only for multi-device ESI files

        ttk.Button(sec, text="Load ESI", command=self._load_esi,
                   style="Success.TButton").pack(fill="x", padx=12, pady=(0, 8))

        # Device info (populated after load)
        self._dev_frame = self._section(parent, "🔌  Device Info")
        self._dev_labels = {}
        for key, label in [("device_name", "Device"), ("vendor_id", "Vendor ID"),
                            ("product_code", "Product Code"), ("profile_no", "Profile No")]:
            row = ttk.Frame(self._dev_frame, style="Card.TFrame")
            row.pack(fill="x", padx=12, pady=1)
            ttk.Label(row, text=label + ":", style="Dim.TLabel", width=13,
                      anchor="w").pack(side="left")
            v = tk.StringVar(value="-")
            ttk.Label(row, textvariable=v, foreground=ACCENT2,
                      background=BG2, font=FONT_NORMAL).pack(side="left")
            self._dev_labels[key] = v

        # ── Project Info ──
        psec = self._section(parent, "🗂️  Project Info")
        self._proj_fields = {}
        fields = [
            ("name", "Project Name", "ecat_project"),
            ("prj_dir", "Project Dir", os.getcwd()),
            ("realtime", "Realtime", "preempt-rt"),
            ("language", "Language", "c"),
        ]
        self._proj_fields = self._form(psec, fields)

        # ── Slave Config ──
        ssec = self._section(parent, "⚙️  Slave Config")
        self._slave_fields = {}
        sfields = [
            ("master_index", "Master Index", "0"),
            ("slave_num", "Slave Num", "1"),
            ("domain_num", "Domain Num", "1"),
            ("family", "Family", "0"),
            ("alias", "Alias", "0"),
            ("pos", "Position", "0"),
            ("copies", "Copies", "1"),
            ("dc_ref_clock", "DC Ref Clock", "0"),
        ]
        self._slave_fields = self._form(ssec, sfields)

        # Boolean flags
        bool_row = ttk.Frame(ssec, style="Card.TFrame")
        bool_row.pack(fill="x", padx=12, pady=4)
        self._dc_var = tk.BooleanVar(value=False)
        self._umt_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(bool_row, text="DC", variable=self._dc_var).pack(side="left", padx=4)
        ttk.Checkbutton(bool_row, text="Use Master Time",
                        variable=self._umt_var).pack(side="left", padx=4)

        # Generate / Save
        gsec = ttk.Frame(parent, style="Card.TFrame")
        gsec.pack(fill="x", padx=12, pady=8)
        ttk.Button(gsec, text="⚡  Generate JSON", command=self._generate,
                   style="Success.TButton").pack(fill="x", pady=(0, 4))
        ttk.Button(gsec, text="💾  Save JSON", command=self._save_json).pack(fill="x")

    def _form(self, parent, fields):
        """One row per field: label on the left, entry on the right."""
        grid = ttk.Frame(parent, style="Card.TFrame")
        grid.pack(fill="x", padx=12, pady=(0, 2))
        grid.columnconfigure(1, weight=1)
        out = {}
        for row, (key, label, default) in enumerate(fields):
            ttk.Label(grid, text=label, style="Dim.TLabel").grid(row=row, column=0, sticky="w", pady=1)
            var = tk.StringVar(value=default)
            ttk.Entry(grid, textvariable=var, width=14).grid(row=row, column=1, sticky="ew", padx=(8, 0), pady=1)
            out[key] = var
        return out

    def _section(self, parent, title):
        frame = ttk.Frame(parent, style="Card.TFrame")
        frame.pack(fill="x", padx=8, pady=(6, 0))
        ttk.Label(frame, text=title, style="Title.TLabel").pack(
            fill="x", padx=12, pady=(6, 2))
        sep = tk.Frame(frame, bg=BORDER, height=1)
        sep.pack(fill="x", padx=12, pady=(0, 4))
        return frame

    # ── Right panel ───────────────────────────────────────────────────────────

    def _build_right_panel(self, parent):
        self.notebook = ttk.Notebook(parent)
        self.notebook.pack(fill="both", expand=True)

        # PDO mapping tab
        self._pdo_tab = ttk.Frame(self.notebook)
        self.notebook.add(self._pdo_tab, text="  📋  PDO Mapping  ")
        self._build_pdo_tab(self._pdo_tab)

        # JSON preview tab
        self._json_tab = ttk.Frame(self.notebook)
        self.notebook.add(self._json_tab, text="  {} JSON Preview  ")
        self._build_json_tab(self._json_tab)

    def _build_pdo_tab(self, parent):
        # Instruction banner
        banner = tk.Frame(parent, bg=BG3)
        banner.pack(fill="x", padx=8, pady=(8, 0))
        tk.Label(banner,
                 text="  ✅  Check entries to include in the JSON output. "
                      "Double-click a PDO group to toggle all its entries.",
                 bg=BG3, fg=TEXT_DIM, font=FONT_NORMAL, anchor="w").pack(
            fill="x", padx=8, pady=6)

        panes = ttk.PanedWindow(parent, orient="horizontal")
        panes.pack(fill="both", expand=True, padx=8, pady=8)

        # RxPDO pane
        rx_frame = ttk.Frame(panes, style="Card.TFrame")
        panes.add(rx_frame, weight=1)
        tk.Label(rx_frame, text="RxPDO  (Outputs → Slave)",
                 bg=BG2, fg=ACCENT2, font=FONT_TITLE, anchor="w").pack(
            fill="x", padx=8, pady=(8, 4))
        self._rx_tree_frame = ttk.Frame(rx_frame, style="Card.TFrame")
        self._rx_tree_frame.pack(fill="both", expand=True, padx=4, pady=(0, 8))

        # TxPDO pane
        tx_frame = ttk.Frame(panes, style="Card.TFrame")
        panes.add(tx_frame, weight=1)
        tk.Label(tx_frame, text="TxPDO  (Inputs ← Slave)",
                 bg=BG2, fg=ACCENT2, font=FONT_TITLE, anchor="w").pack(
            fill="x", padx=8, pady=(8, 4))
        self._tx_tree_frame = ttk.Frame(tx_frame, style="Card.TFrame")
        self._tx_tree_frame.pack(fill="both", expand=True, padx=4, pady=(0, 8))

        # Toolbar row
        toolbar = ttk.Frame(parent, style="Card.TFrame")
        toolbar.pack(fill="x", padx=8, pady=(0, 8))
        ttk.Button(toolbar, text="Select All", command=self._select_all).pack(
            side="left", padx=4)
        ttk.Button(toolbar, text="Deselect All",
                   command=self._deselect_all, style="Danger.TButton").pack(
            side="left", padx=4)

        self._status_var = tk.StringVar(value="Load an ESI file to begin.")
        tk.Label(toolbar, textvariable=self._status_var,
                 bg=BG2, fg=TEXT_DIM, font=FONT_NORMAL).pack(side="left", padx=12)

    def _build_pdo_trees(self):
        """Rebuild the PDO checkbox trees from loaded ESI data."""
        for widget in self._rx_tree_frame.winfo_children():
            widget.destroy()
        for widget in self._tx_tree_frame.winfo_children():
            widget.destroy()
        self.rx_vars.clear()
        self.tx_vars.clear()

        self._build_one_side(self._rx_tree_frame, self.esi_data["rx_pdos"],
                             self.rx_vars, select_all=True)
        self._build_one_side(self._tx_tree_frame, self.esi_data["tx_pdos"],
                             self.tx_vars, select_all=True)
        self._update_status()

    def _build_one_side(self, parent, pdos, var_store, select_all=True):
        canvas = tk.Canvas(parent, bg=BG3, highlightthickness=0)
        scrollbar = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
        scroll_frame = ttk.Frame(canvas, style="Card.TFrame")

        scroll_frame.bind("<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all")))

        canvas_window = canvas.create_window((0, 0), window=scroll_frame, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.bind("<Configure>",
            lambda e: canvas.itemconfig(canvas_window, width=e.width))

        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)

        def _wheel(e):
            if getattr(e, "num", None) == 4:
                canvas.yview_scroll(-3, "units")
            elif getattr(e, "num", None) == 5:
                canvas.yview_scroll(3, "units")
            elif e.delta:
                canvas.yview_scroll(-1 if e.delta > 0 else 1, "units")

        def _bind(_e):
            for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                canvas.bind_all(seq, _wheel)

        def _unbind(_e):
            for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                canvas.unbind_all(seq)

        canvas.bind("<Enter>", _bind)
        canvas.bind("<Leave>", _unbind)

        for pdo in pdos:
            pdo_idx = pdo["index"]
            var_store[pdo_idx] = {}

            # PDO group header
            hdr = tk.Frame(scroll_frame, bg=BG2, cursor="hand2")
            hdr.pack(fill="x", padx=0, pady=(4, 0))

            hdr_lbl = tk.Label(
                hdr,
                text=(f"  {pdo_idx}  {pdo['name']}  [SM{pdo['sm']}]"
                      + ("  [fixed]" if pdo.get("fixed") else "")
                      + (f"  [excludes {', '.join(pdo['excludes'])}]" if pdo.get("excludes") else "")),
                bg=BG2, fg=ACCENT2, font=("Segoe UI", 9, "bold"), anchor="w"
            )
            hdr_lbl.pack(fill="x", padx=4, pady=4)

            # Entries
            for i, entry in enumerate(pdo["entries"]):
                var = tk.BooleanVar(value=select_all)
                var_store[pdo_idx][i] = var

                row = tk.Frame(scroll_frame, bg=BG3)
                row.pack(fill="x", padx=0)

                cb = tk.Checkbutton(
                    row,
                    variable=var,
                    bg=BG3, fg=TEXT, selectcolor=BG3,
                    activebackground=BG3, activeforeground=TEXT,
                    font=FONT_NORMAL,
                    command=self._update_status,
                )
                cb.pack(side="left", padx=(8, 0))

                idx_lbl = tk.Label(row,
                    text=f"{entry['index']}:{int(entry['subIndex']):02X}",
                    bg=BG3, fg=ACCENT, font=FONT_MONO, width=14, anchor="w")
                idx_lbl.pack(side="left", padx=(2, 4))

                name_lbl = tk.Label(row,
                    text=entry["name"] or "(padding)",
                    bg=BG3, fg=TEXT, font=FONT_NORMAL, anchor="w")
                name_lbl.pack(side="left", fill="x", expand=True)

                dtype_lbl = tk.Label(row,
                    text=f"{entry['dataType']}  {entry['bitLen']}b",
                    bg=BG3, fg=TEXT_DIM, font=FONT_MONO, anchor="e", width=16)
                dtype_lbl.pack(side="right", padx=6)

                # Hover effect
                for widget in (row, name_lbl, idx_lbl, dtype_lbl):
                    widget.bind("<Enter>",
                        lambda e, r=row: r.configure(bg="#383858") or
                        [c.configure(bg="#383858") for c in r.winfo_children()])
                    widget.bind("<Leave>",
                        lambda e, r=row: r.configure(bg=BG3) or
                        [c.configure(bg=BG3) for c in r.winfo_children()])

            # Double-click header → toggle all entries in this PDO
            def make_toggle(p_idx, vs, frame=hdr):
                def toggle(event=None):
                    all_on = all(v.get() for v in vs[p_idx].values())
                    for v in vs[p_idx].values():
                        v.set(not all_on)
                    self._update_status()
                return toggle

            toggle_fn = make_toggle(pdo_idx, var_store)
            hdr.bind("<Double-Button-1>", toggle_fn)
            hdr_lbl.bind("<Double-Button-1>", toggle_fn)

    def _build_json_tab(self, parent):
        toolbar = ttk.Frame(parent, style="Card.TFrame")
        toolbar.pack(fill="x", padx=8, pady=(8, 0))
        ttk.Button(toolbar, text="⚡  Regenerate",
                   command=self._generate).pack(side="left", padx=4)
        ttk.Button(toolbar, text="💾  Save JSON",
                   command=self._save_json).pack(side="left", padx=4)

        frame = ttk.Frame(parent, style="Card.TFrame")
        frame.pack(fill="both", expand=True, padx=8, pady=8)

        self._json_text = tk.Text(
            frame,
            bg=BG3, fg=TEXT, font=FONT_MONO,
            insertbackground=TEXT, wrap="none",
            relief="flat", borderwidth=0,
            selectbackground=ACCENT, selectforeground="#fff",
        )
        vscroll = ttk.Scrollbar(frame, orient="vertical",
                                command=self._json_text.yview)
        hscroll = ttk.Scrollbar(frame, orient="horizontal",
                                command=self._json_text.xview)
        self._json_text.configure(yscrollcommand=vscroll.set,
                                  xscrollcommand=hscroll.set)

        vscroll.pack(side="right", fill="y")
        hscroll.pack(side="bottom", fill="x")
        self._json_text.pack(fill="both", expand=True)

        self._json_data = None

    # ── Actions ───────────────────────────────────────────────────────────────

    def _browse_esi(self):
        path = filedialog.askopenfilename(
            title="Select ESI File",
            filetypes=[("EtherCAT ESI", "*.xml *.esi"), ("All files", "*.*")]
        )
        if path:
            self.esi_path.set(path)

    def _load_esi(self):
        path = self.esi_path.get().strip()
        if not path or not os.path.isfile(path):
            messagebox.showerror("Error", "Please select a valid ESI file.")
            return
        try:
            names = list_devices(path)
            index = 0
            if len(names) > 1:
                labels = [f"{i}: {n}" for i, n in enumerate(names)]
                if list(self._dev_combo["values"]) != labels:
                    self._dev_combo["values"] = labels
                    self._dev_combo.current(0)
                    self._dev_combo.pack(fill="x", padx=12, pady=(0, 4))
                    messagebox.showinfo(
                        "Several devices",
                        f"This ESI file describes {len(names)} devices.\n"
                        "Pick one in the list under the file path, then press Load ESI again "
                        "(the first one is loaded now).")
                index = self._dev_combo.current()
            else:
                self._dev_combo["values"] = []
                self._dev_combo.pack_forget()
            self.esi_data = parse_esi(path, index)
        except Exception as e:
            messagebox.showerror("Parse Error", str(e))
            return

        # Update device labels
        for key, var in self._dev_labels.items():
            var.set(str(self.esi_data.get(key, "-")))

        # Pre-fill project name with device name
        if self.esi_data["device_name"]:
            self._proj_fields["name"].set(c_ident(self.esi_data["device_name"], "ecat_project"))

        self._build_pdo_trees()
        self._status_var.set(
            f"✅  Loaded: {self.esi_data['device_name']} — "
            f"{len(self.esi_data['rx_pdos'])} RxPDO, "
            f"{len(self.esi_data['tx_pdos'])} TxPDO"
        )

    def _select_all(self):
        for pdo_vars in self.rx_vars.values():
            for v in pdo_vars.values():
                v.set(True)
        for pdo_vars in self.tx_vars.values():
            for v in pdo_vars.values():
                v.set(True)
        self._update_status()

    def _deselect_all(self):
        for pdo_vars in self.rx_vars.values():
            for v in pdo_vars.values():
                v.set(False)
        for pdo_vars in self.tx_vars.values():
            for v in pdo_vars.values():
                v.set(False)
        self._update_status()

    def _update_status(self):
        rx_count = sum(
            1 for pv in self.rx_vars.values() for v in pv.values() if v.get()
        )
        tx_count = sum(
            1 for pv in self.tx_vars.values() for v in pv.values() if v.get()
        )
        self._status_var.set(
            f"Selected: {rx_count} RxPDO entries,  {tx_count} TxPDO entries"
        )

    def _collect_selections(self) -> dict:
        sel = {"rx": {}, "tx": {}}
        for pdo_idx, pdo_vars in self.rx_vars.items():
            sel["rx"][pdo_idx] = {i for i, v in pdo_vars.items() if v.get()}
        for pdo_idx, pdo_vars in self.tx_vars.items():
            sel["tx"][pdo_idx] = {i for i, v in pdo_vars.items() if v.get()}
        return sel

    def _gather_project_cfg(self) -> dict:
        return {k: v.get() for k, v in self._proj_fields.items()}

    def _gather_slave_cfg(self) -> dict:
        cfg = {k: v.get() for k, v in self._slave_fields.items()}
        cfg["dc"] = self._dc_var.get()
        cfg["use_master_time"] = self._umt_var.get()
        return cfg

    def _generate(self):
        if not self.esi_data:
            messagebox.showwarning("No ESI", "Load an ESI file first.")
            return
        sel = self._collect_selections()
        project_cfg = self._gather_project_cfg()
        slave_cfg = self._gather_slave_cfg()
        try:
            self._json_data = build_json(project_cfg, slave_cfg, self.esi_data, sel)
        except (EsiError, ValueError) as e:
            messagebox.showerror("Generation Error", str(e))
            return

        json_str = json.dumps(self._json_data, indent=2, ensure_ascii=False)
        self._json_text.delete("1.0", "end")
        self._json_text.insert("1.0", json_str)
        self.notebook.select(self._json_tab)
        self._apply_json_highlighting()

    def _apply_json_highlighting(self):
        """Simple JSON syntax highlighting."""
        text = self._json_text
        text.tag_configure("key",    foreground=ACCENT2)
        text.tag_configure("str",    foreground=SUCCESS)
        text.tag_configure("number", foreground="#fb923c")
        text.tag_configure("bool",   foreground="#f472b6")
        text.tag_configure("null",   foreground=DANGER)

        for t in ("key", "str", "number", "bool", "null"):
            text.tag_remove(t, "1.0", "end")
        content = text.get("1.0", "end")
        patterns = [
            ("key",    r'"[^"]*"\s*:'),
            ("str",    r':\s*"[^"]*"'),
            ("number", r':\s*-?\d+(\.\d+)?'),
            ("bool",   r'\b(true|false)\b'),
            ("null",   r'\bnull\b'),
        ]
        for tag_name, pattern in patterns:
            for m in re.finditer(pattern, content):
                start = f"1.0+{m.start()}c"
                end = f"1.0+{m.end()}c"
                text.tag_add(tag_name, start, end)

    def _save_json(self):
        if not self._json_data:
            self._generate()
            if not self._json_data:
                return
        path = filedialog.asksaveasfilename(
            title="Save JSON Configuration",
            defaultextension=".json",
            filetypes=[("JSON", "*.json"), ("All files", "*.*")],
            initialfile=(self._proj_fields["name"].get() or "config") + ".json",
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self._json_data, f, indent=2, ensure_ascii=False)
            messagebox.showinfo("Saved", f"JSON saved to:\n{path}")
        except Exception as e:
            messagebox.showerror("Save Error", str(e))


# ─────────────────────────────────────────────────────────────────────────────

def main():
    PDOMapperApp().mainloop()
