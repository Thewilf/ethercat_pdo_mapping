"""Tk GUI: load a PDO-mapping JSON, set real-time options, generate the C project."""

import json
import os
import re
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .codegen import (DEFAULT_CFG, CodegenError, build_model, file_names, generate_all,
                      project_dir_name, KINDS)

BG   = '#1e1e2e'; BG2 = '#2a2a3e'; BG3 = '#313145'
ACC  = '#7c6af7'; AC2 = '#a78bfa'
TEXT = '#e2e8f0'; DIM = '#94a3b8'
OK   = '#34d399'; ERR = '#f87171'; WARN = '#fbbf24'
MONO = ('Consolas', 9)

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('EtherCAT C Project Generator')
        self.geometry('1340x860')
        self.minsize(1100, 720)
        self.configure(bg=BG)
        self._json_data = None
        self._files = {}
        self._build_style()
        self._build_ui()

    def _build_style(self):
        s = ttk.Style(self)
        s.theme_use('clam')
        s.configure('.', background=BG, foreground=TEXT, font=('Segoe UI',9), borderwidth=0)
        s.configure('TFrame', background=BG)
        s.configure('Card.TFrame', background=BG2)
        s.configure('TLabel', background=BG, foreground=TEXT)
        s.configure('H.TLabel', background=BG2, foreground=AC2, font=('Segoe UI',10,'bold'))
        s.configure('D.TLabel', background=BG2, foreground=DIM)
        s.configure('TEntry', fieldbackground=BG3, foreground=TEXT, insertcolor=TEXT,
                    borderwidth=1, relief='solid')
        s.configure('TButton', background=ACC, foreground='#fff',
                    font=('Segoe UI',9,'bold'), padding=(10,5), borderwidth=0, relief='flat')
        s.map('TButton', background=[('active', AC2)])
        s.configure('OK.TButton',   background=OK,   foreground='#111')
        s.map('OK.TButton',   background=[('active','#10b981')])
        s.configure('ERR.TButton',  background=ERR,  foreground='#fff')
        s.map('ERR.TButton',  background=[('active','#ef4444')])
        s.configure('TNotebook', background=BG, borderwidth=0)
        s.configure('TNotebook.Tab', background=BG3, foreground=DIM,
                    padding=(12,5), font=('Segoe UI',9))
        s.map('TNotebook.Tab', background=[('selected', ACC)], foreground=[('selected','#fff')])
        s.configure('TScrollbar', background=BG3, troughcolor=BG2,
                    arrowcolor=DIM, borderwidth=0)
        s.configure('TCheckbutton', background=BG2, foreground=TEXT, indicatorcolor=ACC)
        s.map('TCheckbutton', indicatorcolor=[('selected', AC2)])
        s.configure('TCombobox', fieldbackground=BG3, background=BG3, foreground=TEXT, arrowcolor=TEXT)
        s.map('TCombobox', fieldbackground=[('readonly', BG3)], foreground=[('readonly', TEXT)],
              selectbackground=[('readonly', BG3)], selectforeground=[('readonly', TEXT)])

    def _build_ui(self):
        top = tk.Frame(self, bg=ACC, height=50)
        top.pack(fill='x')
        tk.Label(top, text='⚡  EtherCAT C/C++ Project Generator',
                 bg=ACC, fg='#fff', font=('Segoe UI',14,'bold')).pack(
            side='left', padx=20, pady=12)

        body = ttk.Frame(self)
        body.pack(fill='both', expand=True, padx=10, pady=8)

        left = ttk.Frame(body, style='Card.TFrame', width=340)
        left.pack(side='left', fill='y', padx=(0,8))
        left.pack_propagate(False)
        self._build_left(left)

        right = ttk.Frame(body)
        right.pack(side='left', fill='both', expand=True)
        self._build_right(right)

    # ── Left panel ─────────────────────────────────────────────────────────

    def _build_left(self, p):

        # JSON file
        sec = self._sec(p, '📄  JSON Config')
        self._json_path = tk.StringVar()
        row = ttk.Frame(sec, style='Card.TFrame')
        row.pack(fill='x', padx=12, pady=4)
        ttk.Entry(row, textvariable=self._json_path).pack(side='left', fill='x', expand=True, padx=(0,4))
        ttk.Button(row, text='Browse', command=self._browse_json).pack(side='left')
        ttk.Button(sec, text='Load JSON', command=self._load_json, style='OK.TButton').pack(
            fill='x', padx=12, pady=(0,8))

        # Device summary (populated on load)
        self._dev_sec = self._sec(p, '🔌  Device')
        self._dev_info = tk.StringVar(value='No JSON loaded.')
        tk.Label(self._dev_sec, textvariable=self._dev_info,
                 bg=BG2, fg=AC2, font=MONO, justify='left', wraplength=290).pack(
            fill='x', padx=12, pady=6)

        # Build settings
        bsec = self._sec(p, '⚙️  Build Settings')
        self._bfields = {}
        bf = [
            ('ecat_dir',   'IgH master prefix (include/, lib/)', DEFAULT_CFG['ecat_dir']),
        ]
        for k, lbl, dflt in bf:
            ttk.Label(bsec, text=lbl+':', style='D.TLabel').pack(anchor='w', padx=12, pady=(3,0))
            v = tk.StringVar(value=dflt)
            ttk.Entry(bsec, textvariable=v).pack(fill='x', padx=12, pady=(0,2))
            self._bfields[k] = v

        # RT settings
        rsec = self._sec(p, '🕐  RT Settings')
        self._rfields = {}
        rf = [
            ('cycle_ns',          'Cycle time (ns)',                      str(DEFAULT_CFG['cycle_ns'])),
            ('rt_prio',           'RT priority (1-99)',                   str(DEFAULT_CFG['rt_prio'])),
            ('cpu_affinity',      'CPU core affinity (-1 = none)',        str(DEFAULT_CFG['cpu_affinity'])),
            ('wakeup_time',       'Warm-up time (s)',                     str(DEFAULT_CFG['wakeup_time'])),
            ('print_interval_ms', 'Print interval (ms)',                  str(DEFAULT_CFG['print_interval_ms'])),
            ('max_reconnect',     'Give up after N bad cycles (0 = never)', str(DEFAULT_CFG['max_reconnect'])),
        ]
        for k, lbl, dflt in rf:
            ttk.Label(rsec, text=lbl+':', style='D.TLabel').pack(anchor='w', padx=12, pady=(3,0))
            v = tk.StringVar(value=dflt)
            ttk.Entry(rsec, textvariable=v).pack(fill='x', padx=12, pady=(0,2))
            self._rfields[k] = v

        # Output dir
        osec = self._sec(p, '📁  Output')
        self._out_path = tk.StringVar(value=os.path.expanduser('~'))
        row2 = ttk.Frame(osec, style='Card.TFrame')
        row2.pack(fill='x', padx=12, pady=4)
        ttk.Entry(row2, textvariable=self._out_path).pack(side='left', fill='x', expand=True, padx=(0,4))
        ttk.Button(row2, text='Browse', command=self._browse_out).pack(side='left')

        # Action buttons
        abtn = ttk.Frame(p, style='Card.TFrame')
        abtn.pack(fill='x', padx=12, pady=10)
        ttk.Button(abtn, text='⚡  Preview Files', command=self._preview).pack(fill='x', pady=(0,4))
        ttk.Button(abtn, text='💾  Generate Project', command=self._generate,
                   style='OK.TButton').pack(fill='x')

        self._status = tk.StringVar(value='Ready.')
        tk.Label(p, textvariable=self._status, bg=BG2, fg=DIM,
                 font=('Segoe UI',8), wraplength=310, justify='left').pack(
            fill='x', padx=12, pady=4)

    def _sec(self, parent, title):
        f = ttk.Frame(parent, style='Card.TFrame')
        f.pack(fill='x', padx=8, pady=(6,0))
        ttk.Label(f, text=title, style='H.TLabel').pack(fill='x', padx=12, pady=(6,2))
        tk.Frame(f, bg='#3f3f5c', height=1).pack(fill='x', padx=12, pady=(0,4))
        return f

    # ── Right panel ────────────────────────────────────────────────────────

    def _build_right(self, p):
        self.nb = ttk.Notebook(p)
        self.nb.pack(fill='both', expand=True)

        # Overview tab
        self._ov_tab = ttk.Frame(self.nb)
        self.nb.add(self._ov_tab, text='  📊  Overview  ')
        self._build_overview(self._ov_tab)

        # Code preview tab
        self._code_tab = ttk.Frame(self.nb)
        self.nb.add(self._code_tab, text='  📝  Code Preview  ')
        self._build_code_tab(self._code_tab)

        # Log tab
        self._log_tab = ttk.Frame(self.nb)
        self.nb.add(self._log_tab, text='  🖥️  Log  ')
        self._build_log_tab(self._log_tab)

    def _build_overview(self, p):
        self._ov_text = tk.Text(p, bg=BG3, fg=TEXT, font=MONO, relief='flat',
                                 insertbackground=TEXT, wrap='none',
                                 selectbackground=ACC, selectforeground='#fff')
        vs = ttk.Scrollbar(p, orient='vertical', command=self._ov_text.yview)
        hs = ttk.Scrollbar(p, orient='horizontal', command=self._ov_text.xview)
        self._ov_text.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        vs.pack(side='right', fill='y')
        hs.pack(side='bottom', fill='x')
        self._ov_text.pack(fill='both', expand=True, padx=8, pady=8)

    def _build_code_tab(self, p):
        # File selector
        top = ttk.Frame(p, style='Card.TFrame')
        top.pack(fill='x', padx=8, pady=(8,0))
        ttk.Label(top, text='File:', style='D.TLabel').pack(side='left', padx=8)
        self._file_var = tk.StringVar()
        self._file_cb  = ttk.Combobox(top, textvariable=self._file_var, state='readonly', width=35)
        self._file_cb.pack(side='left', padx=4)
        self._file_cb.bind('<<ComboboxSelected>>', lambda e: self._show_file())
        tk.Label(top, bg=BG2, fg=DIM, font=('Segoe UI',8),
                 text='← select a file to preview').pack(side='left', padx=8)

        # Code view
        self._code_text = tk.Text(p, bg=BG3, fg=TEXT, font=MONO, relief='flat',
                                   insertbackground=TEXT, wrap='none',
                                   selectbackground=ACC, selectforeground='#fff')
        vs = ttk.Scrollbar(p, orient='vertical', command=self._code_text.yview)
        hs = ttk.Scrollbar(p, orient='horizontal', command=self._code_text.xview)
        self._code_text.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        vs.pack(side='right', fill='y')
        hs.pack(side='bottom', fill='x')
        self._code_text.pack(fill='both', expand=True, padx=8, pady=8)
        self._apply_c_tags(self._code_text)

    def _apply_c_tags(self, w):
        w.tag_configure('kw',     foreground='#569cd6')
        w.tag_configure('type',   foreground='#4ec9b0')
        w.tag_configure('str',    foreground='#ce9178')
        w.tag_configure('num',    foreground='#b5cea8')
        w.tag_configure('cmt',    foreground='#6a9955')
        w.tag_configure('pp',     foreground='#c586c0')

    def _build_log_tab(self, p):
        self._log_text = tk.Text(p, bg=BG3, fg=TEXT, font=MONO, relief='flat',
                                  insertbackground=TEXT, wrap='word',
                                  state='disabled')
        vs = ttk.Scrollbar(p, orient='vertical', command=self._log_text.yview)
        self._log_text.configure(yscrollcommand=vs.set)
        vs.pack(side='right', fill='y')
        self._log_text.pack(fill='both', expand=True, padx=8, pady=8)
        self._log_text.tag_configure('ok',   foreground=OK)
        self._log_text.tag_configure('err',  foreground=ERR)
        self._log_text.tag_configure('warn', foreground=WARN)
        self._log_text.tag_configure('info', foreground=AC2)

    # ── Actions ────────────────────────────────────────────────────────────

    def _browse_json(self):
        p = filedialog.askopenfilename(filetypes=[('JSON','*.json'),('All','*.*')])
        if p: self._json_path.set(p)

    def _browse_out(self):
        p = filedialog.askdirectory()
        if p: self._out_path.set(p)

    def _load_json(self):
        path = self._json_path.get().strip()
        if not path or not os.path.isfile(path):
            messagebox.showerror('Error', 'Please select a valid JSON file.'); return
        try:
            with open(path, encoding='utf-8') as f:
                data = json.load(f)
            build_model(data, self._get_cfg())      # validate early
        except (OSError, ValueError, KeyError, IndexError, TypeError) as e:
            messagebox.showerror('JSON Error', f'{type(e).__name__}: {e}'); return
        self._json_data = data

        j = self._json_data
        sl = j['SlaveInfo'][0]
        pm = j['PDOMap'][0]
        rx_tot = sum(len(p['entries']) for p in pm['RxPDO'])
        tx_tot = sum(len(p['entries']) for p in pm['TxPDO'])
        info = (f"Device : {sl['name']}\n"
                f"VID    : {sl['vid']}\n"
                f"PCode  : {sl['proCode']}\n"
                f"RxPDO  : {len(pm['RxPDO'])} PDO, {rx_tot} entries\n"
                f"TxPDO  : {len(pm['TxPDO'])} PDO, {tx_tot} entries")
        self._dev_info.set(info)
        # update output dir suggestion
        prj_dir = j['ProjectInfo'][0].get('PrjDir', os.path.expanduser('~'))
        if os.path.isdir(prj_dir):
            self._out_path.set(prj_dir)
        self._log(f'Loaded {path}', 'ok')
        self._update_overview()
        self._status.set(f'✅  Loaded: {sl["name"]}')

    def _get_cfg(self):
        cfg = {k: v.get().strip() for k, v in self._bfields.items()}
        cfg.update({k: v.get().strip() for k, v in self._rfields.items()})
        return cfg

    def _update_overview(self):
        if not self._json_data: return
        j = self._json_data
        sl = j['SlaveInfo'][0]; pi = j['ProjectInfo']
        pm = j['PDOMap'][0]
        lines = []
        lines.append('=' * 70)
        lines.append(f'  PROJECT   : {pi[0]["Name"]}')
        lines.append(f'  DEVICE    : {sl["name"]}')
        lines.append(f'  VENDOR ID : {sl["vid"]}  PRODUCT CODE : {sl["proCode"]}')
        lines.append(f'  PROFILE   : {pm.get("Profile","?")}')
        lines.append(f'  LANGUAGE  : {pi[0].get("Language","c")}')
        lines.append('=' * 70)
        lines.append('')
        try:
            m = build_model(j, self._get_cfg())
        except (CodegenError, ValueError) as e:
            lines.append(f'  ERROR: {e}')
            m = None
        if m:
            for p in m['rx'] + m['tx']:
                side = 'RxPDO' if p['dir'] == 'rx' else 'TxPDO'
                lines.append(f'  {side}  0x{p["hex"]}  "{p["name"]}"  SM{p["sm"]}')
                for e in p['entries']:
                    if e['padding']:
                        lines.append(f'    [0x0000:00]  {"padding":<9}  {e["bits"]} bit')
                    else:
                        lines.append(f'    [0x{e["index"]:04X}:{e["sub"]:02X}]  {KINDS[e["kind"]][0]:<9}  {e["ident"]}')
                lines.append('')
            lines.append('-' * 70)
            lines.append(f'  FILES TO BE GENERATED in {m["prj"]}/:')
            for fn in file_names(m):
                lines.append(f'    {fn}')
        lines.append('=' * 70)
        self._ov_text.delete('1.0','end')
        self._ov_text.insert('1.0', '\n'.join(lines))

    def _preview(self):
        if not self._json_data:
            messagebox.showwarning('No JSON', 'Load a JSON file first.'); return
        cfg = self._get_cfg()
        try:
            self._files = generate_all(cfg, self._json_data)
        except (CodegenError, ValueError, KeyError) as e:
            messagebox.showerror('Error', str(e))
            self._log(f'Preview error: {e}', 'err'); return
        names = list(self._files.keys())
        self._file_cb['values'] = names
        if names:
            self._file_var.set(names[0])
            self._show_file()
        self.nb.select(self._code_tab)
        self._log(f'Preview generated: {len(names)} files', 'ok')

    def _show_file(self):
        fn = self._file_var.get()
        content = self._files.get(fn, '')
        self._code_text.delete('1.0','end')
        self._code_text.insert('1.0', content)
        self._highlight_c(self._code_text, content)

    def _highlight_c(self, w, content):
        for tag in ('kw','type','str','num','cmt','pp'):
            w.tag_remove(tag, '1.0', 'end')
        patterns = [
            ('cmt',  r'//[^\n]*'),
            ('cmt',  r'/\*.*?\*/', re.DOTALL),
            ('pp',   r'^\s*#\w+[^\n]*', re.MULTILINE),
            ('str',  r'"[^"\\]*(?:\\.[^"\\]*)*"'),
            ('num',  r'\b0x[0-9a-fA-F]+\b|\b\d+[uUlLfF]?\b'),
            ('type', r'\b(uint8_t|uint16_t|uint32_t|uint64_t|int8_t|int16_t|int32_t|int64_t|size_t|void|char|int|long|unsigned)\b'),
            ('kw',   r'\b(if|else|for|while|return|static|extern|const|struct|typedef|sizeof|NULL|EC_END|EC_WC_COMPLETE)\b'),
        ]
        for entry in patterns:
            if len(entry) == 3:
                tag, pat, flag = entry
            else:
                tag, pat = entry; flag = 0
            for m in re.finditer(pat, content, flag):
                s = f'1.0+{m.start()}c'
                e = f'1.0+{m.end()}c'
                w.tag_add(tag, s, e)

    def _generate(self):
        if not self._json_data:
            messagebox.showwarning('No JSON', 'Load a JSON file first.'); return
        cfg = self._get_cfg()
        try:
            files = generate_all(cfg, self._json_data)
        except (CodegenError, ValueError, KeyError) as ex:
            messagebox.showerror('Generation Error', str(ex))
            self._log(f'Generation error: {ex}', 'err'); return

        out_base = os.path.expanduser(self._out_path.get().strip() or '.')
        prj  = project_dir_name(self._json_data)
        out_dir = os.path.join(out_base, prj)
        existing = [fn for fn in files if os.path.exists(os.path.join(out_dir, fn))]
        if existing and not messagebox.askyesno(
                'Overwrite?',
                f'{out_dir} already contains {len(existing)} of the generated files '
                f'(e.g. {existing[0]}).\n\nOverwrite them? Your edits in those files will be lost.'):
            return
        try:
            os.makedirs(out_dir, exist_ok=True)
        except Exception as ex:
            messagebox.showerror('Error', f'Cannot create {out_dir}: {ex}'); return

        written = []
        for fn, content in files.items():
            fpath = os.path.join(out_dir, fn)
            with open(fpath, 'w', encoding='utf-8') as f:
                f.write(content)
            written.append(fn)
            self._log(f'  Wrote {fn} ({len(content)} bytes)', 'info')

        self._log(f'\n✅  Project generated: {out_dir}', 'ok')
        self._log(f'   Build: cd {out_dir} && mkdir build && cd build && cmake .. && make', 'ok')
        self._status.set(f'✅  {len(written)} files → {out_dir}')
        self.nb.select(self._log_tab)
        messagebox.showinfo('Done',
            f'Project written to:\n{out_dir}\n\n'
            f'Build:\n  cd {out_dir}\n  mkdir build && cd build\n  cmake .. && make')

    def _log(self, msg, tag='info'):
        self._log_text.configure(state='normal')
        self._log_text.insert('end', msg + '\n', tag)
        self._log_text.see('end')
        self._log_text.configure(state='disabled')


def main():
    App().mainloop()
