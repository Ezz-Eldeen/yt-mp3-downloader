"""The window: paste links or song names, press Download."""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, font, messagebox, ttk

from .catalog import Resolution, resolve, split_lines
from .config import load_music_dir, save_music_dir
from .downloader import Downloader, Item, Job

BACKGROUND = "#f6f6f6"
STATUS_TEXT = {
    "queued": "Waiting",
    "converting": "Converting…",
    "done": "✓ Saved",
    "exists": "✓ Already have it",
    "cancelled": "Cancelled",
}


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.downloader = Downloader(load_music_dir())
        self.jobs: list[Job] = []
        self.items: dict[str, Item] = {}  # table row -> download
        self.retry: dict[str, Resolution] = {}  # table row -> unsure match
        self.lookups: queue.Queue[tuple[str, Resolution, int]] = queue.Queue()
        self.pending_lookups = 0
        self.stops = 0  # how often Stop was pressed; lookups begun before that are dropped
        self.lookup_slots = threading.Semaphore(6)
        self._build()
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()

    # --- layout ---

    def _build(self) -> None:
        root = self.root
        root.title("YouTube to MP3")
        root.geometry("920x660")
        root.minsize(620, 480)
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(".", background=BACKGROUND, bordercolor="#c9c9c9", lightcolor=BACKGROUND, darkcolor=BACKGROUND)
        style.configure("Treeview", background="white", fieldbackground="white")
        style.configure("Horizontal.TProgressbar", background="#1b7f3b", troughcolor="#e2e2e2")
        base = font.nametofont("TkDefaultFont")
        base.configure(size=11)
        font.nametofont("TkTextFont").configure(size=11)
        line = base.metrics("linespace")
        style.configure("Treeview", rowheight=line + 10)
        style.configure("Accent.TButton", background="#c4302b", foreground="white", padding=(18, 7))
        style.map("Accent.TButton", background=[("active", "#a32622")])

        root.configure(background=BACKGROUND)
        page = ttk.Frame(root, padding=16)
        page.pack(fill="both", expand=True)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(3, weight=1)

        ttk.Label(page, text="Paste YouTube links or song names, one per line").grid(sticky="w")
        self.text = tk.Text(
            page, height=6, wrap="none", relief="flat", padx=8, pady=6, undo=True,
            highlightthickness=1, highlightbackground="#c9c9c9", highlightcolor="#8a8a8a",
        )
        self.text.grid(row=1, sticky="ew", pady=(6, 10))
        self.text.bind("<Control-Return>", lambda _: (self.start(), "break")[1])
        self.text.focus_set()

        controls = ttk.Frame(page)
        controls.grid(row=2, sticky="ew", pady=(0, 12))
        controls.columnconfigure(1, weight=1)
        ttk.Button(controls, text="Save to…", command=self.choose_folder).grid(row=0, column=0)
        self.folder_label = ttk.Label(controls, text=str(self.downloader.music_dir), foreground="#555")
        self.folder_label.grid(row=0, column=1, sticky="w", padx=10)
        ttk.Button(controls, text="Open folder", command=self.open_folder).grid(row=0, column=2, padx=(0, 8))
        ttk.Button(controls, text="Download", style="Accent.TButton", command=self.start).grid(row=0, column=3)

        table = ttk.Frame(page)
        table.grid(row=3, sticky="nsew")
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        self.table = ttk.Treeview(table, columns=("song", "status"), show="headings", selectmode="browse")
        self.table.heading("song", text="Song", anchor="w")
        self.table.heading("status", text="Status", anchor="w")
        self.table.column("song", width=430)
        self.table.column("status", width=430)
        self.table.tag_configure("good", foreground="#1b7f3b")
        self.table.tag_configure("bad", foreground="#b3261e")
        self.table.tag_configure("unsure", foreground="#8a5a00")
        self.table.grid(sticky="nsew")
        scroll = ttk.Scrollbar(table, command=self.table.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.table.configure(yscrollcommand=scroll.set)
        self.table.bind("<Double-1>", self.row_activated)
        self.table.bind("<Return>", self.row_activated)

        self.hint = ttk.Label(page, foreground="#8a5a00")
        self.hint.grid(row=4, sticky="w", pady=(8, 0))

        footer = ttk.Frame(page)
        footer.grid(row=5, sticky="ew", pady=(12, 0))
        footer.columnconfigure(0, weight=1)
        self.progress = ttk.Progressbar(footer)
        self.progress.grid(row=0, column=0, sticky="ew", padx=(0, 12))
        self.summary = ttk.Label(footer, text="Ready")
        self.summary.grid(row=0, column=1, padx=(0, 12))
        self.stop_button = ttk.Button(footer, text="Stop", command=self.stop, state="disabled")
        self.stop_button.grid(row=0, column=2)

    # --- actions ---

    def start(self) -> None:
        queries = split_lines(self.text.get("1.0", "end"))
        self.text.delete("1.0", "end")
        for query in queries:
            row = self.table.insert("", "end", values=(query, "Looking up…"))
            self.look_up(row, query)

    def look_up(self, row: str, query: str) -> None:
        self.pending_lookups += 1

        stops = self.stops

        def work() -> None:
            with self.lookup_slots:
                found = Resolution(query) if stops != self.stops else resolve(query)
            self.lookups.put((row, found, stops))

        threading.Thread(target=work, daemon=True).start()

    def looked_up(self, row: str, found: Resolution, stops: int) -> None:
        self.pending_lookups -= 1
        if stops != self.stops:
            self.retry[row] = Resolution(found.query)
            self.show(row, found.query, STATUS_TEXT["cancelled"])
        elif found.tracks:
            self.download(row, found.tracks)
        elif found.candidates:
            self.retry[row] = found
            guess = found.candidates[0].label
            self.show(row, found.query, f"Not sure. Maybe: {guess}", "unsure")
        else:
            self.retry[row] = found
            self.show(row, found.query, found.error, "bad")

    def download(self, row: str, tracks: list) -> None:
        """Start downloading; the looked-up row becomes one row per track."""
        job = self.downloader.submit(tracks)
        self.jobs.append(job)
        position = self.table.index(row)
        self.table.delete(row)
        for offset, item in enumerate(job.items):
            new = self.table.insert("", position + offset, values=(item.track.label, "Waiting"))
            self.items[new] = item

    def row_activated(self, _event) -> None:
        row = self.table.focus()
        if row in self.retry:
            found = self.retry.pop(row)
            if found.candidates:
                self.download(row, found.candidates[:1])
            else:
                self.show(row, found.query, "Looking up…")
                self.look_up(row, found.query)
        elif row in self.items and self.items[row].status in ("failed", "cancelled"):
            self.download(row, [self.items.pop(row).track])

    def stop(self) -> None:
        self.stops += 1
        for job in self.jobs:
            job.cancel()

    def choose_folder(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self.downloader.music_dir, title="Save music to")
        if chosen:
            self.downloader.music_dir = Path(chosen)
            save_music_dir(Path(chosen))
            self.folder_label.configure(text=chosen)

    def open_folder(self) -> None:
        folder = self.downloader.music_dir
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if sys.platform == "win32":
                os.startfile(folder)
            else:
                subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(folder)])
        except OSError as e:
            messagebox.showerror("Can't open folder", str(e))

    def close(self) -> None:
        busy = self.pending_lookups or not all(j.finished for j in self.jobs)
        if not busy or messagebox.askokcancel("Downloads running", "Stop the downloads and quit?"):
            self.root.destroy()

    # --- display ---

    def show(self, row: str, song: str, status: str, tag: str = "") -> None:
        values = (song, status)
        if tuple(self.table.item(row, "values")) != values:
            self.table.item(row, values=values, tags=(tag,) if tag else ())

    def refresh(self) -> None:
        """Runs five times a second; the only place worker results reach the window."""
        while not self.lookups.empty():
            self.looked_up(*self.lookups.get())
        for row, item in self.items.items():
            if item.status == "failed":
                self.show(row, item.track.label, item.error, "bad")
            elif item.status == "downloading":
                self.show(row, item.track.label, f"{item.percent}%")
            else:
                tag = "good" if item.status in ("done", "exists") else ""
                self.show(row, item.track.label, STATUS_TEXT[item.status], tag)

        items = list(self.items.values())
        total = len(items) + self.pending_lookups + len(self.retry)
        saved = sum(i.status in ("done", "exists") for i in items)
        attention = sum(i.status in ("failed", "cancelled") for i in items) + len(self.retry)
        running = self.pending_lookups or not all(j.finished for j in self.jobs)
        self.progress.configure(maximum=max(total, 1), value=sum(i.percent / 100 for i in items))
        self.stop_button.configure(state="normal" if running else "disabled")
        if total:
            self.summary.configure(text=f"{saved} of {total} saved")
        hint = "Double-click a row that wasn't saved to retry it, or to accept a “Maybe” suggestion."
        self.hint.configure(text=hint if attention else "")
        self.root.after(200, self.refresh)


def main() -> None:
    root = tk.Tk(className="ytmp3")
    App(root)
    root.mainloop()
