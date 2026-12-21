"""Windows desktop front end. All sensor and plan operations run on one worker."""
import ctypes
import os
import queue
import socket
import sys
import threading
import time
import tkinter as tk
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from app import Session, acquire_instance, preflight
from sensors import latest, Unavailable
from windows import Plans


@dataclass(frozen=True)
class View:
    mode: str
    detail: str
    active: bool
    pending: bool
    temp: float | None
    mean: float | None
    peak: float | None
    history: tuple
    folder: Path | None
    checked: bool = False


class Controller:
    def __init__(self, plans, folder=None, reader=latest):
        self.plans, self.folder, self.reader = plans, folder, reader
        self.plans.sensor_check = self.read
        self.session = Session(plans, None, self.notice)
        self.host_warning = ''
        try:
            self.plans.system.console()
        except Exception as exc:
            self.host_warning = str(exc)
        self.detail = ''
        self.checked = False
        self.reset()

    def reset(self):
        self.history = deque(maxlen=150)
        self.peak = self.previous = None
        self.total = self.count = 0

    def notice(self, text):
        # The shared CLI controller includes keyboard hints. Use buttons here.
        self.detail = text.strip().split('\n')[0].split(' Press R')[0].replace(
            'Monitoring only. ', '').replace('use --restore', 'click Restore').replace(
            'Run with --restore after review.', 'Review the plan before clicking Restore.')

    def read(self):
        if not self.folder:
            raise Unavailable('Choose the folder containing LibreHardwareMonitor.exe. '
                              'Enable Options → Log Sensors at a 2-second interval.')
        return self.reader(self.folder)

    def stop(self):
        if self.session.target is not None:
            self.session.close()
        self.session = Session(self.plans, None, self.notice)
        self.checked = False

    def step(self, action='poll', value=None):
        if action in ('folder', 'stop', 'restore'):
            self.detail = ''
            self.stop()
            if action == 'folder':
                self.folder = value
                self.reset()
            if action == 'restore':
                try:
                    self.plans.system.console()
                    self.plans.restore()
                    self.detail = 'Recovery complete. Verify the selected Windows power plan.'
                except Exception as exc:
                    self.notice(str(exc))
        if action in ('check', 'start') and not self.session.policy:
            results = []
            self.checked = preflight(self.plans, self.read, results.append)
            self.detail = ('Checks passed. Windows remains in control.' if self.checked else
                           ' '.join(x.split(': ', 1)[-1] for x in results if x.startswith('BLOCK')))
            if action == 'start' and self.checked:
                self.host_warning = ''
                self.session = Session(self.plans, value, self.notice)
                self.checked = False
        try:
            stamp, temp = self.read()
            fresh = stamp != self.previous
            label = self.session.sample(time.monotonic(), temp, fresh=fresh)
            if label == 'Unavailable':
                raise Unavailable(self.detail)
            if fresh:
                self.previous = stamp
                self.history.append((stamp.timestamp(), temp))
                self.count += 1
                self.total += temp
                self.peak = max(self.peak or temp, temp)
            if self.session.policy:
                mode = 'Boost reduced' if self.session.policy.reduced else 'Automatic'
                detail = f'{self.plans.state[0]} power  ·  {label.split(" | ")[-1]}'
            else:
                mode = 'Monitoring only'
                detail = self.detail or 'Windows controls CPU performance.'
        except Unavailable as exc:
            if self.session.policy or self.session.pending:
                self.session.unavailable(exc)
            self.checked = False
            temp, mode, detail = None, 'Unavailable', str(exc)
            if self.detail and self.detail != detail and detail not in self.detail and action in ('check','start'):
                detail = self.detail + ' ' + detail
            elif action in ('check', 'start') and detail in self.detail:
                detail = self.detail
        active = self.session.policy is not None
        pending = self.plans.path.exists() and not active
        if not active and self.host_warning and self.host_warning not in detail:
            detail = self.host_warning + ' ' + detail
        if pending:
            detail = (self.detail if 'Recovery pending' in self.detail else
                      'Recovery pending. Review Windows Power Options before restoring. ' + self.detail)
        return View(mode, detail, active, pending, temp, self.total/self.count if self.count else None,
                    self.peak, tuple(self.history), self.folder, self.checked)


def worker(home, commands, replies, closing):
    controller = None
    initialized = False
    try:
        import pythoncom
        pythoncom.CoInitialize()
        initialized = True
        config = home / 'folder.txt'
        folder = None
        if config.exists():
            folder = Path(config.read_text(encoding='utf-8'))
        else:
            beside = Path(sys.executable if getattr(sys, 'frozen', False) else __file__).parent
            if next(beside.glob('LibreHardwareMonitorLog-*.csv'), None):
                folder = beside
        plans = Plans(home.parent / 'CpuTempControl.recovery')
        controller = Controller(plans, folder)
        command = ('poll', None)
        while not closing.is_set():
            view = controller.step(*command)
            if command[0] == 'folder':
                home.mkdir(exist_ok=True)
                config.write_text(str(view.folder), encoding='utf-8')
            replies.put((command[0], view))
            try:
                command = commands.get(timeout=3)
            except queue.Empty:
                command = ('poll', None)
    except Exception as exc:
        replies.put(('error', str(exc)))
    finally:
        if controller:
            controller.stop()
            if controller.plans.path.exists():
                replies.put(('recovery', 'A temporary plan may remain. Review Windows Power Options '
                            'and use Restore on the local laptop.'))
        if initialized:
            pythoncom.CoUninitialize()
        replies.put(('closed', None))


INK, MUTED, ACCENT = '#142F3D', '#526977', '#006D64'
PAPER, MINT, AMBER = '#FFFFFF', '#E3F6F0', '#914D00'


def degrees(number):
    return '—' if number is None else f'{number:.1f} °C'


class Window:
    def __init__(self, root, commands, replies, closing):
        self.root, self.commands, self.replies, self.closing = root, commands, replies, closing
        self.view = None
        self.busy = False
        root.title('CPU Temp Control')
        root.configure(bg=PAPER)
        self.scale = root.winfo_fpixels('1i') / 96
        px = self.px = lambda n: round(n * self.scale)
        root.minsize(px(446), px(480))
        root.columnconfigure(0, weight=1)
        root.bind('<Escape>', lambda event: root.iconify())
        root.protocol('WM_DELETE_WINDOW', self.close)
        styles = ttk.Style(root)
        styles.theme_use('clam')
        styles.configure('TButton', font=('Segoe UI', 10), padding=(px(10), px(7)),
                         foreground=INK, background='#EFF4F6', borderwidth=0, relief='flat')
        styles.map('TButton', background=[('active', '#DFE9EC')], foreground=[('disabled', '#687E87')])
        styles.configure('Main.TButton', background=ACCENT, foreground=PAPER)
        styles.map('Main.TButton', background=[('disabled', '#E7EDEF'), ('active', '#005950')],
                   foreground=[('disabled', '#617781'), ('!disabled', PAPER)])
        def row(index, top=0):
            frame = tk.Frame(root, bg=PAPER)
            frame.grid(row=index, column=0, sticky='ew', padx=px(22), pady=(px(top), 0))
            return frame

        def label(parent, text='', size=10, color=INK, bold=False):
            return tk.Label(parent, text=text, font=('Segoe UI', size, 'bold' if bold else 'normal'),
                            fg=color, bg=PAPER, anchor='w', justify='left', bd=0, padx=0, pady=0)

        head = row(0, 18)
        self.badge = label(head, 'Starting…', 9, ACCENT, True)
        self.badge.configure(bg=MINT, padx=px(9), pady=px(4))
        self.badge.pack(side='right')
        label(head, 'CPU temperature', 12, bold=True).pack(side='left')
        stats = row(1, 6)
        self.current = label(stats, '—', 30, INK, True)
        self.current.pack(side='left')
        def metric(title):
            frame = tk.Frame(stats, bg=PAPER)
            frame.pack(side='right', padx=(px(15), 0))
            label(frame, title, 9, MUTED).pack(anchor='w')
            number = label(frame, '—', 12, INK, True)
            number.pack(anchor='w')
            return number
        self.peak, self.mean = metric('Peak'), metric('Average')
        self.chart = tk.Canvas(row(2, 8), height=px(87), width=px(400), bg='#F4F8F9',
                               bd=0, highlightthickness=0)
        self.chart.pack(fill='x')
        self.chart.bind('<Configure>', lambda e: self.draw())
        footer = row(3, 4)
        label(footer, 'Last 5 minutes', 9, MUTED).pack(side='left')
        self.updated = label(footer, '', 9, MUTED)
        self.updated.pack(side='right')
        rule = tk.Frame(row(4, 16), bg='#E1E9EB', height=1)
        rule.pack(fill='x')
        controls = row(5, 14)
        label(controls, 'Cooling target', 10, bold=True).pack(side='left')
        label(controls, '°C', 10).pack(side='right', padx=(px(5), 0))
        self.target = tk.StringVar(value='70')
        self.spin = ttk.Spinbox(controls, from_=50, to=90, textvariable=self.target,
                                width=4, state='readonly', font=('Segoe UI', 11), justify='center')
        self.spin.pack(side='right')
        self.detail = label(row(6, 9), 'Reading sensor status…', 10, MUTED)
        self.detail.configure(wraplength=px(395), anchor='nw')
        self.detail.master.configure(height=px(43))
        self.detail.pack(fill='x', pady=(0,px(4)))
        buttons = row(7, 13)
        self.main = ttk.Button(buttons, text='Enable cooling', style='Main.TButton', command=self.toggle)
        self.main.pack(side='right', expand=True, fill='x')
        self.check = ttk.Button(buttons, text='Check settings', command=self.check_or_restore)
        self.check.pack(side='left', expand=True, fill='x', padx=(0, px(9)))
        source = row(8, 20)
        self.browse = ttk.Button(source, text='Choose folder', command=self.choose)
        self.browse.pack(side='right')
        self.folder = label(source, 'LibreHardwareMonitor', 9, MUTED)
        self.folder.pack(side='left', fill='x', expand=True)
        label(row(9, 9), f'Host   ·   {socket.gethostname()}', 9, MUTED).pack(anchor='w', pady=(0, px(15)))
        self.buttons()
        root.after(100, self.receive)

    def draw(self):
        c = self.chart
        c.delete('all')
        w, h = c.winfo_width(), c.winfo_height()
        if not self.view or self.view.temp is None or not self.view.history:
            c.create_text(w/2, h/2, text='Waiting for live CPU readings', font=('Segoe UI', 10), fill=MUTED)
            return
        end = self.view.history[-1][0]
        points = [(t, v) for t, v in self.view.history if end-300 <= t <= end]
        lo = int(min(v for t,v in points)//10)*10
        hi = max(lo+20, int(max(v for t,v in points)//10+1)*10)
        for n, y in ((hi, 12), (lo, h-12)):
            c.create_text(w-self.px(6), y, text=f'{n}°', anchor='e', fill=MUTED, font=('Segoe UI', 8))
            c.create_line(8, y, w-self.px(40), y, fill='#DCE7E9')
        last = None
        for t,v in points:
            x = 9+(t-end+300)/300*(w-self.px(40)-9)
            y = h-12-(v-lo)/(hi-lo)*(h-24)
            if last and 0 < t-last[0] <= 8:
                c.create_line(last[1], last[2], x, y, fill=ACCENT, width=self.px(2))
            last = (t,x,y)
        c.create_oval(x-3,y-3,x+3,y+3,fill=ACCENT,outline='')

    def buttons(self):
        v = self.view
        active = bool(v and v.active)
        pending = bool(v and v.pending)
        locked = self.busy or self.closing.is_set() or not v
        self.spin.config(state='disabled' if locked or active else 'readonly')
        self.browse.config(state='disabled' if locked or active else 'normal')
        self.check.config(text='Restore' if pending else 'Check settings',
                          state='disabled' if locked or active else 'normal')
        self.main.config(text='Stop cooling' if active else 'Enable cooling',
                         state='disabled' if locked or pending or (not active and v.temp is None) else 'normal')

    def show(self, view):
        self.view = view
        warn = view.pending or view.temp is None or (not view.active and not view.checked and
                view.detail != 'Windows controls CPU performance.')
        self.badge.config(text=view.mode, fg=AMBER if warn else ACCENT, bg='#FFF1D9' if warn else MINT)
        self.current.config(text=degrees(view.temp))
        self.peak.config(text=degrees(view.peak))
        self.mean.config(text=degrees(view.mean))
        self.detail.config(text=view.detail, fg=AMBER if warn else MUTED)
        self.updated.config(text=time.strftime('%H:%M:%S', time.localtime(view.history[-1][0]))
                            if view.temp is not None and view.history else '')
        path = str(view.folder) if view.folder else 'No sensor folder selected'
        self.folder.config(text=path if len(path)<=33 else '…'+path[-32:])
        self.draw()
        self.buttons()

    def send(self, action, value=None):
        if self.busy or self.closing.is_set():
            return
        self.busy = True
        self.detail.config(text='Working…', fg=MUTED)
        self.buttons()
        self.commands.put((action,value))

    def choose(self):
        folder = filedialog.askdirectory(parent=self.root, title='Choose the LibreHardwareMonitor log folder')
        if folder:
            self.send('folder', Path(folder))

    def toggle(self):
        if self.view.active:
            self.send('stop')
        else:
            self.send('start', int(self.target.get()))

    def check_or_restore(self):
        if not self.view.pending:
            self.send('check')
        elif messagebox.askyesno('Restore power plan', 'Restore the previous plan if our unchanged '
                                 'temporary plan is active, then remove the temporary plan?', parent=self.root):
            self.send('restore')

    def close(self):
        self.closing.set()
        self.commands.put(('quit', None))
        self.detail.config(text='Closing and checking the power plan…')
        self.buttons()

    def receive(self):
        while not self.replies.empty():
            kind, value = self.replies.get_nowait()
            if kind == 'closed':
                self.root.destroy()
                return
            if kind in ('error', 'recovery'):
                messagebox.showwarning('CPU Temp Control', value, parent=self.root)
            elif not self.closing.is_set():
                if kind != 'poll':
                    self.busy = False
                self.show(value)
        self.root.after(150, self.receive)


def main():
    if sys.platform != 'win32':
        raise SystemExit('Run the desktop app on Windows.')
    ctypes.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    root.withdraw()
    try:
        handles = acquire_instance()
        commands, replies, closing = queue.Queue(), queue.Queue(), threading.Event()
        window = Window(root, commands, replies, closing)
        if '--smoke-test' in sys.argv:
            import pythoncom
            import win32com.client
            root.update_idletasks()
            window.show(View('Monitoring only', 'UI test', False, False, 55, 54, 56,
                             ((1,53),(4,55)), None))
            root.update()
            assert window.current.cget('text') == '55.0 °C'
            assert window.chart.find_all()
            assert str(window.main.cget('state')) == 'normal'
            root.destroy()
            return
        home = Path(os.environ['LOCALAPPDATA']) / 'CpuTempControl'
        thread = threading.Thread(target=worker, args=(home, commands, replies, closing))
        thread.start()
        root.deiconify()
        try:
            root.mainloop()
        finally:
            closing.set()
            commands.put(('quit', None))
            thread.join()
            handles.clear()
    except Exception as exc:
        if '--smoke-test' in sys.argv:
            raise
        messagebox.showerror('CPU Temp Control', str(exc), parent=root)


if __name__ == '__main__':
    main()
