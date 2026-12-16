import ctypes
import queue
import subprocess
import sys
import threading
import tkinter as tk
import wave
from pathlib import Path
from tkinter import filedialog, messagebox

import miniaudio
from tkinterdnd2 import DND_FILES, TkinterDnD

import session
from library import get_library, install, open_warmup
from offline import save_pack

BG = "#0d1119"
FG = "#f3f6fa"
DIM = "#a9b5c6"
BLUE = "#99cbff"
PANEL = "#171f2d"


class Importer:
    def __init__(self, root):
        self.root = root
        self.files = []
        self.busy = False
        self.cancel = None
        self.events = queue.Queue()
        self.replace = tk.BooleanVar()
        root.title("Pulse Importer")
        root.config(bg=BG)
        root.minsize(670, 560)
        root.geometry("734x610")
        root.protocol("WM_DELETE_WINDOW", self.close)
        body = tk.Frame(root, bg=BG)
        body.pack(fill="both", expand=True, padx=32, pady=25)
        header = tk.Frame(body, bg=BG)
        header.pack(fill="x")
        self.label(header, "P U L S E", FG, 16, True).pack(side="left")
        self.label(header, "ИМПОРТ КАРТ", BLUE, 10, True).pack(side="right")
        self.label(body, "Локальная фонотека", FG, 21, True).pack(anchor="w", pady=(20, 2))
        self.label(body, "Выберите треки для CS2. Без выделения запишется вся фонотека.", DIM, 11).pack(
            anchor="w"
        )
        self.drop = self.button(body, "＋   Выберите файлы .osz или перетащите их сюда", self.select)
        self.drop.pack(fill="x", ipady=17, pady=(18, 12))
        root.drop_target_register(DND_FILES)
        root.dnd_bind("<<Drop>>", lambda e: self.add(root.tk.splitlist(e.data)))
        self.listbox = tk.Listbox(
            body,
            bg=BG,
            fg=FG,
            bd=0,
            highlightthickness=0,
            activestyle="none",
            font=("Segoe UI", 11),
            selectbackground=PANEL,
            selectforeground=BLUE,
            height=5,
            selectmode=tk.EXTENDED,
            exportselection=False,
        )
        self.listbox.pack(fill="both", expand=True)
        self.listbox.bind("<Delete>", lambda e: self.remove())
        row = tk.Frame(body, bg=BG)
        row.pack(fill="x", pady=(0, 6))
        self.change = tk.Checkbutton(
            row,
            text="Заменить фонотеку",
            variable=self.replace,
            bg=BG,
            fg=DIM,
            activeforeground=FG,
            activebackground=BG,
            selectcolor=PANEL,
            font=("Segoe UI", 10),
            borderwidth=0,
            highlightthickness=0,
        )
        self.change.pack(side="left")
        self.clear = self.button(row, "Убрать выбранные", self.remove)
        self.clear.pack(side="right")
        offline = tk.Frame(body, bg=BG)
        offline.pack(fill="x", pady=(4, 6))
        self.save = self.button(offline, "Записать в CS2", lambda: self.persist(False), primary=True)
        self.save.pack(side="left")
        self.drop_pack = self.button(offline, "Убрать из CS2", lambda: self.persist(True))
        self.drop_pack.pack(side="right")
        self.status = self.label(body, "", DIM, 10)
        self.status.pack(fill="x", pady=(5, 14))
        foot = tk.Frame(body, bg=BG)
        foot.pack(fill="x")
        self.play = self.button(foot, "Разминка в CS2", self.start)
        self.play.pack(side="left", ipadx=10, ipady=4)
        self.run = self.button(foot, "Импортировать", self.build, primary=True)
        self.run.pack(side="right", ipadx=20, ipady=4)
        self.library = []
        try:
            self.library = get_library()
        except (OSError, ValueError, KeyError) as exc:
            self.status.config(text=str(exc))
        self.refresh()
        self.add(sys.argv[1:])

    def label(self, parent, text, color, size, bold=False):
        return tk.Label(
            parent,
            text=text,
            bg=BG,
            fg=color,
            anchor="w",
            padx=0,
            font=("Segoe UI", size, "bold" if bold else "normal"),
        )

    def button(self, parent, text, command, primary=False):
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=BLUE if primary else PANEL,
            fg=BG if primary else FG,
            activeforeground=BG,
            activebackground="#c9e3ff",
            disabledforeground="#607085",
            borderwidth=0,
            cursor="hand2",
            padx=14,
            pady=8,
            font=("Segoe UI", 11, "bold" if primary else "normal"),
        )

    def refresh(self):
        self.play.config(text="С внешним плеером" if self.library else "Разминка в CS2")
        self.listbox.delete(0, "end")
        for i, t in enumerate(self.library, 1):
            self.listbox.insert("end", f" {i:02}     {t['song']}   ·   Сложностей {len(t['levels'])}")
        if self.files:
            self.listbox.delete(0, "end")
            for file in self.files:
                self.listbox.insert("end", "  +     " + file.name)
        for widget, enabled in (
            (self.drop, True),
            (self.clear, self.files),
            (self.run, self.files),
            (self.change, self.library),
            (self.play, not self.files),
            (self.save, self.library and not self.files),
            (self.drop_pack, not self.files),
        ):
            widget.config(state="normal" if enabled and not self.busy else "disabled")
        if not self.busy and (self.files or self.library):
            self.status.config(
                text=f"В фонотеке {len(self.library)} / 32     •     В очереди {len(self.files)}"
            )

    def add(self, files):
        if self.busy:
            return
        for path in map(Path, files):
            if path.suffix.lower() == ".osz" and path.is_file() and path not in self.files:
                self.files.append(path)
        self.refresh()

    def select(self):
        self.add(filedialog.askopenfilenames(filetypes=[("Карты osu!", "*.osz")]))

    def remove(self):
        if self.busy or not self.files:
            return
        for index in reversed(self.listbox.curselection()):
            self.files.pop(index)
        self.status.config(text="")
        self.refresh()

    def build(self):
        if self.busy or not self.files:
            return
        replace = self.replace.get()
        if replace and not messagebox.askyesno(
            "Pulse", "Заменить все песни локальной фонотеки выбранными картами?"
        ):
            return
        self.busy = True
        self.refresh()
        self.status.config(text="Читаем карты osu!…")
        threading.Thread(target=self.worker, args=(self.files.copy(), replace)).start()
        self.root.after(70, self.poll)

    def worker(self, files, replace):
        try:
            tracks = install(files, self.events.put, replace=replace)
            self.events.put(tracks)
        except (RuntimeError, ValueError, OSError, KeyError, subprocess.SubprocessError) as exc:
            self.events.put(exc)

    def persist(self, remove):
        if self.busy or self.files:
            return
        selected = list(self.listbox.curselection()) or list(range(len(self.library)))
        question = (
            "Убрать набор из CS2? Песни останутся в фонотеке Pulse."
            if remove
            else f"Песен для записи в CS2: {len(selected)}. Заменить набор Pulse в игре?"
        )
        if not messagebox.askyesno("Pulse", question):
            return
        self.busy = True
        self.refresh()
        self.status.config(text="Проверяем файлы в CS2…")
        threading.Thread(target=self.write_pack, args=(None if remove else selected,)).start()
        self.root.after(70, self.poll)

    def write_pack(self, indices):
        try:
            save_pack(indices, self.events.put)
        except (
            RuntimeError,
            ValueError,
            OSError,
            LookupError,
            EOFError,
            wave.Error,
            subprocess.SubprocessError,
        ) as exc:
            self.events.put(exc)
        else:
            self.events.put(indices is not None)

    def poll(self):
        while not self.events.empty():
            result = self.events.get()
            if isinstance(result, str):
                self.status.config(text=result[:72])
                continue
            self.busy = False
            if self.cancel:
                self.cancel = None
                self.refresh()
                if isinstance(result, Exception):
                    messagebox.showerror("Pulse", str(result))
                return
            if isinstance(result, Exception):
                self.refresh()
                messagebox.showerror("Pulse", str(result))
                return
            if isinstance(result, bool):
                self.refresh()
                self.status.config(
                    text=(
                        "Закройте Pulse. В CS2 откройте «Карты из Мастерской» → «Pulse — Rhythm Game»."
                        if result
                        else "Набор убран из CS2. Фонотека Pulse сохранена."
                    )
                )
                return
            self.library = result
            self.files.clear()
            self.replace.set(False)
            self.refresh()
            self.status.config(
                text=f"В фонотеке {len(result)} / 32   •   Нажмите «Записать в CS2» для игры без плеера"
            )
            return
        self.root.after(70, self.poll)

    def start(self):
        if self.busy or self.files:
            return
        if not self.library:
            try:
                open_warmup()
            except (RuntimeError, ValueError, OSError, KeyError, subprocess.SubprocessError) as exc:
                messagebox.showerror("Pulse", str(exc))
            return
        indices = list(self.listbox.curselection()) or list(range(len(self.library)))
        self.cancel = threading.Event()
        self.busy = True
        self.refresh()
        self.status.config(text="Подготовка песен…")
        threading.Thread(target=self.play_session, args=(indices,)).start()
        self.root.after(70, self.poll)

    def play_session(self, indices):
        try:
            session.run(indices, self.cancel, self.events.put)
        except (
            RuntimeError,
            ValueError,
            OSError,
            LookupError,
            EOFError,
            wave.Error,
            miniaudio.MiniaudioError,
            subprocess.SubprocessError,
        ) as exc:
            self.events.put(exc)
        else:
            self.events.put(None)

    def close(self):
        if self.cancel:
            if messagebox.askyesno("Pulse", "Закрыть плеер? Музыка остановится, CS2 останется открытой."):
                self.cancel.set()
                self.root.destroy()
        elif self.busy:
            messagebox.showinfo("Pulse", "Дождитесь окончания импорта.")
        else:
            self.root.destroy()


if __name__ == "__main__":
    ctypes.windll.user32.SetProcessDPIAware()
    window = TkinterDnD.Tk()
    if sys.argv[1:] == ["--self-test"]:
        window.withdraw()
        window.destroy()
    else:
        Importer(window)
        window.mainloop()
