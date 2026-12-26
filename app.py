"""WebCam Stream sender app without Unity: pick a camera, see it, stream it.

    python app.py
    python app.py --settings path/to/WebcamStreamSettings.asset
"""
import argparse
import asyncio
import glob
import os
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from aiortc.contrib.media import MediaPlayer, MediaRelay

from sender import Discovery, Sender, TestPattern, read_key

TEST_PATTERN = "Test pattern (no camera)"
# A copy of the viewer's settings file placed next to the app is picked up automatically.
DEFAULT_SETTINGS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "WebcamStreamSettings.asset")
PORT, DISCOVERY_PORT = 47800, 47801
PREVIEW_WIDTH = 480


def list_cameras():
    if os.name == "nt":
        from pygrabber.dshow_graph import FilterGraph
        return FilterGraph().get_input_devices()
    return sorted(glob.glob("/dev/video*"))


def open_camera(name):
    """Returns a video track. Tries 720p30 first, then the camera's own default."""
    path, kind = ("video=" + name, "dshow") if os.name == "nt" else (name, "v4l2")
    try:
        return MediaPlayer(path, format=kind, options={"video_size": "1280x720", "framerate": "30"}).video
    except OSError:
        return MediaPlayer(path, format=kind).video


class Engine:
    """Everything network and media related, on its own asyncio thread."""

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.sender = None
        self.server = self.discovery = self.source = self.preview_task = None
        self.preview = None  # latest preview image as PPM bytes

    def run(self, coroutine):
        return asyncio.run_coroutine_threadsafe(coroutine, self.loop)

    async def start(self, key, camera):
        await self.stop()
        try:
            self.source = TestPattern() if camera == TEST_PATTERN else open_camera(camera)
            sender = Sender(key, self.source)
            self.discovery, _ = await self.loop.create_datagram_endpoint(
                lambda: Discovery(key, PORT), local_addr=("0.0.0.0", DISCOVERY_PORT))
            self.server = await asyncio.start_server(sender.handle, "0.0.0.0", PORT)
        except Exception:
            await self.stop()
            raise
        self.sender = sender
        self.preview_task = asyncio.ensure_future(self.make_previews(sender.relay.subscribe(self.source, buffered=False)))

    async def make_previews(self, track):
        last = 0
        try:
            while True:
                frame = await track.recv()
                if self.loop.time() - last < 0.1:  # 10 fps is enough for a preview
                    continue
                last = self.loop.time()
                width = PREVIEW_WIDTH
                height = frame.height * width // frame.width
                small = frame.reformat(width=width, height=height, format="rgb24")
                plane = small.planes[0]
                raw = bytes(plane)
                rows = b"".join(raw[y * plane.line_size:y * plane.line_size + width * 3] for y in range(height))
                self.preview = b"P6 %d %d 255 " % (width, height) + rows
        except asyncio.CancelledError:
            raise
        except Exception as error:  # the camera was unplugged or taken by another program
            if self.sender:
                self.sender.set_status("Camera stopped: %s" % (error or type(error).__name__))

    async def stop(self):
        if self.preview_task:
            self.preview_task.cancel()
        if self.server:
            self.server.close()
        if self.discovery:
            self.discovery.close()
        if self.sender:
            await self.sender.drop_viewer()
            for writer in list(self.sender.pending):
                writer.close()
        if self.source:
            self.source.stop()
        self.sender = self.server = self.discovery = self.source = self.preview_task = None
        self.preview = None


class App:
    def __init__(self, root, settings, camera, autostart):
        self.root = root
        self.engine = Engine()
        self.starting = None
        self.shown = None
        root.title("WebCam Stream Sender")
        root.resizable(False, False)

        box = ttk.Frame(root, padding=10)
        box.grid()
        ttk.Label(box, text="Settings file").grid(row=0, column=0, sticky="w")
        self.settings = tk.StringVar(value=settings)
        ttk.Entry(box, textvariable=self.settings, width=52).grid(row=0, column=1, padx=6, sticky="we")
        ttk.Button(box, text="Browse", command=self.browse).grid(row=0, column=2)

        ttk.Label(box, text="Camera").grid(row=1, column=0, sticky="w", pady=6)
        self.camera = tk.StringVar()
        self.cameras = ttk.Combobox(box, textvariable=self.camera, state="readonly")
        self.cameras.grid(row=1, column=1, padx=6, sticky="we")
        self.cameras.bind("<<ComboboxSelected>>", lambda _: self.engine.sender and self.start())
        ttk.Button(box, text="Refresh", command=self.refresh).grid(row=1, column=2)

        self.button = ttk.Button(box, text="Start", command=self.toggle)
        self.button.grid(row=2, column=0, columnspan=3, sticky="we")
        self.status = ttk.Label(box, text="Stopped")
        self.status.grid(row=3, column=0, columnspan=3, sticky="w", pady=6)
        holder = tk.Frame(box, width=PREVIEW_WIDTH, height=360, bg="#222")
        holder.grid(row=4, column=0, columnspan=3)
        holder.grid_propagate(False)
        holder.pack_propagate(False)
        self.picture = tk.Label(holder, bg="#222")
        self.picture.pack(expand=True)

        self.refresh(camera)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self.tick)
        if autostart:
            root.after(200, self.start)

    def browse(self):
        path = filedialog.askopenfilename(title="WebcamStreamSettings.asset",
                                          filetypes=[("Settings asset", "*.asset"), ("All files", "*")])
        if path:
            self.settings.set(path)

    def refresh(self, wanted=None):
        try:
            names = list_cameras()
        except Exception as error:
            names = []
            messagebox.showwarning("Cameras", "Could not list cameras: %s" % error)
        self.cameras["values"] = names + [TEST_PATTERN]
        current = wanted or self.camera.get()
        self.camera.set(current if current in self.cameras["values"] else self.cameras["values"][0])

    def toggle(self):
        if self.engine.sender:
            self.engine.run(self.engine.stop())
        else:
            self.start()

    def start(self):
        if self.starting:
            return
        try:
            key = read_key(self.settings.get())
        except (OSError, SystemExit) as error:
            messagebox.showerror("Settings file", "%s\n\nBuild the viewer first, then choose its "
                                 "WebcamStreamSettings.asset." % error)
            return
        self.status["text"] = "Opening camera..."
        self.starting = self.engine.run(self.engine.start(key, self.camera.get()))

    def tick(self):
        if self.starting and self.starting.done():
            error = self.starting.exception()
            self.starting = None
            if error:
                messagebox.showerror("Could not start", "%s\n\nIs the camera in use, or another sender "
                                     "already running?" % error)
        sender = self.engine.sender
        self.button["text"] = "Stop" if sender else "Start"
        if not self.starting:
            self.status["text"] = sender.status if sender else "Stopped"
        data = self.engine.preview
        if data is not self.shown:
            self.shown = data
            self.image = tk.PhotoImage(data=data, format="PPM") if data else ""
            self.picture["image"] = self.image
        self.root.after(100, self.tick)

    def close(self):
        try:
            self.engine.run(self.engine.stop()).result(timeout=5)
        finally:
            self.root.destroy()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", default=DEFAULT_SETTINGS, help="settings asset of the viewer build")
    parser.add_argument("--camera", help="camera to select at launch")
    parser.add_argument("--start", action="store_true", help="start streaming at launch")
    args = parser.parse_args()
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text on scaled displays
    root = tk.Tk()
    App(root, args.settings, args.camera, args.start)
    root.mainloop()


if __name__ == "__main__":
    main()
