from __future__ import annotations

import atexit
import json
import math
import os
import platform
import random
import subprocess
import sys
import threading
import time
import weakref
from pathlib import Path

import psutil
from core import confirm, safe_store, secret_store
from core.runtime_environment import configure_native_threads
configure_native_threads()

if platform.system() == "Windows":
    _WIN_HIDE: dict = {"creationflags": subprocess.CREATE_NO_WINDOW}
else:
    _WIN_HIDE: dict = {}

# Qt's video backend prints the ffmpeg stream banner — codec, bitrate, the
# whole signed googlevideo URL — to the console for every stream it opens. That
# is two screenfuls per video, it looks like an error to anyone reading the log,
# and it puts a URL carrying the viewer's IP address into a terminal people
# paste into bug reports. Silenced here, before Qt initialises its logging.
# An explicit setting from the user is left alone.
os.environ.setdefault("QT_LOGGING_RULES", "qt.multimedia.*=false")

from PyQt6.QtCore import (
    QEasingCurve, QEvent, QLineF, QMimeData, QObject, QParallelAnimationGroup,
    QPropertyAnimation, QRect, QRectF, QSize, QSizeF, Qt, QTimer,
    QUrl, pyqtSignal,
)
from PyQt6.QtGui import (
    QBrush, QColor, QFont,
    QFontDatabase, QKeySequence, QLinearGradient, QPainter, QPainterPath,
    QPen, QPixmap, QRadialGradient, QShortcut, QBitmap, QIcon,
)
# Video playback for the HUD. Part of PyQt6, so it costs no new dependency —
# but the multimedia plugins are a separate piece of the Qt install and can be
# absent on a stripped-down system, so a failure here disables one feature
# rather than stopping Assistant Worker from starting.
from core import i18n, languages
from widgets import localize
from widgets.app_dashboard import Dashboard
from widgets.app_sections import SettingsScreen, save_theme, section, theme_mode
from widgets.app_voice import VoiceScreen
from widgets.shell import AppSidebar, title_of
from widgets.horizon import state_words
# The current facade has no embedded media surface; availability is determined
# by the player instance, without loading FFmpeg/Qt multimedia at startup.
QAudioOutput = QMediaPlayer = QGraphicsVideoItem = None
HAVE_VIDEO = True

from PyQt6.QtWidgets import (
    QApplication, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QPushButton, QSizePolicy, QSplitter, QSlider,
    QGraphicsScene, QGraphicsView,
    QStackedWidget, QTextEdit, QVBoxLayout, QWidget,
    QSystemTrayIcon, QMenu,
)

try:
    from core.avatar import HoloAvatar
except Exception:      # pragma: no cover — HUD must never die over cosmetics
    HoloAvatar = None


try:
    from core.paths import get_bundle_dir, CONFIG_FILE as API_FILE, CONFIG_DIR
    def _base_dir() -> Path:
        return get_bundle_dir()
    BASE_DIR = _base_dir()
except ImportError:
    def _base_dir() -> Path:
        if getattr(sys, "frozen", False):
            return Path(sys.executable).parent
        return Path(__file__).resolve().parent

    BASE_DIR   = _base_dir()
    CONFIG_DIR = BASE_DIR / "config"
    API_FILE   = CONFIG_DIR / "api_keys.json"


def _read_full_config() -> dict:
    """Read api_keys.json config dict. Returns {} on any error."""
    try:
        return json.loads(API_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


# Single source of truth for the release name — the window title, the header
# badge and the readme must never disagree again.
APP_VERSION  = "JARVIS 2.0"
APP_PROTOCOL = APP_VERSION.split()[-1]

_DEFAULT_W, _DEFAULT_H = 1240, 800
_MIN_W,     _MIN_H     = 620, 500
_LEFT_W  = 148

_OS = platform.system()  # "Windows" | "Darwin" | "Linux"


from theme import (
    C, DEFAULT_UI_COLOR, TEXT_FONT, apply_ui_accent, current_palette, own_title_bar, qcol, retheme_all_widgets, set_theme)


# ── Windows GPU via NVML DLL (no subprocess, no console window) ──────────────
_nvml_lib: object = None   # cached ctypes DLL
_nvml_ok:  object = None   # None=untested, True=works, False=unavailable


def _nvml_gpu_windows() -> float:
    """Return NVIDIA GPU utilisation % using nvml.dll directly — zero subprocess."""
    global _nvml_lib, _nvml_ok
    if _nvml_ok is False:
        return -1.0
    try:
        import ctypes

        class _Util(ctypes.Structure):
            _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]

        if _nvml_lib is None:
            for dll_name in ("nvml", r"C:\Windows\System32\nvml.dll"):
                try:
                    lib = ctypes.WinDLL(dll_name)
                    lib.nvmlInit_v2()
                    _nvml_lib = lib
                    break
                except Exception:
                    continue

        if _nvml_lib is None:
            import warnings
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", category=FutureWarning)
                import pynvml  # type: ignore
                pynvml.nvmlInit()
                h = pynvml.nvmlDeviceGetHandleByIndex(0)
                _nvml_ok = True
                return float(pynvml.nvmlDeviceGetUtilizationRates(h).gpu)

        dev = ctypes.c_void_p()
        _nvml_lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(dev))
        util = _Util()
        _nvml_lib.nvmlDeviceGetUtilizationRates(dev, ctypes.byref(util))
        _nvml_ok = True
        return float(util.gpu)
    except Exception:
        _nvml_ok = False
        return -1.0


class _SysMetrics:
    def __init__(self):
        self.cpu  = 0.0
        self.mem  = 0.0
        self.net  = 0.0   
        self.gpu  = -1.0  
        self.tmp  = -1.0  
        self._lock = threading.Lock()
        self._last_net = psutil.net_io_counters()
        self._last_net_t = time.time()
        self._running = True
        # Probe caches — GPU (NVML) and temperature (WMI) are the expensive
        # queries; initialise their handles once and reuse them instead of
        # rebuilding a connection on every poll.
        self._slow_tick = 0            # gpu/temp refreshed every 3rd cycle
        self._pynvml    = None         # cached pynvml module + device handle
        self._pynvml_h  = None
        self._pynvml_ok = None         # None=untested, False=unavailable here
        self._nv_unix   = None         # cached (lib, dev) for Linux/macOS NVML
        self._wmi_conn  = None         # cached WMI connection (creating one is slow)
        self._wmi_ok    = None         # None=untested, False=unavailable here
        t = threading.Thread(target=self._loop, daemon=True)
        t.start()

    def _loop(self):
        while self._running:
            try:
                self._update()
            except Exception:
                pass
            time.sleep(2.0)

    def _update(self):
        cpu = psutil.cpu_percent(interval=None)
        mem = psutil.virtual_memory().percent

        nc  = psutil.net_io_counters()
        now = time.time()
        dt  = now - self._last_net_t
        if dt > 0:
            sent = (nc.bytes_sent - self._last_net.bytes_sent) / dt
            recv = (nc.bytes_recv - self._last_net.bytes_recv) / dt
            net  = (sent + recv) / (1024 * 1024)
        else:
            net = 0.0
        self._last_net   = nc
        self._last_net_t = now

        # GPU and temperature change slowly and are the most expensive probes
        # (NVML / WMI) — refresh them every 3rd cycle (~6 s) instead of every
        # cycle, reusing the previous reading in between.
        self._slow_tick = (self._slow_tick + 1) % 3
        if self._slow_tick == 1:
            gpu = self._get_gpu()
            tmp = self._get_temp()
        else:
            gpu = self.gpu
            tmp = self.tmp

        with self._lock:
            self.cpu = cpu
            self.mem = mem
            self.net = net
            self.gpu = gpu
            self.tmp = tmp

    def _get_gpu(self) -> float:
        # Windows: nvml.dll via ctypes — zero subprocess, zero deprecation warning
        if _OS == "Windows":
            val = _nvml_gpu_windows()
            if val >= 0:
                return val

        # pynvml — subprocess-free fallback; initialise once and reuse handle.
        if self._pynvml_ok is not False:
            try:
                if self._pynvml_h is None:
                    import warnings
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore", category=FutureWarning)
                        import pynvml  # type: ignore
                        pynvml.nvmlInit()
                        self._pynvml    = pynvml
                        self._pynvml_h  = pynvml.nvmlDeviceGetHandleByIndex(0)
                        self._pynvml_ok = True
                return float(self._pynvml.nvmlDeviceGetUtilizationRates(self._pynvml_h).gpu)
            except Exception:
                self._pynvml_ok = False

        # Linux / macOS: libnvidia-ml shared lib via ctypes — init once, reuse
        try:
            import ctypes

            class _Util(ctypes.Structure):
                _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]

            if self._nv_unix is None:
                _lib = "libnvidia-ml.so.1" if _OS == "Linux" else "libnvidia-ml.dylib"
                nv = ctypes.CDLL(_lib)
                nv.nvmlInit_v2()
                dev = ctypes.c_void_p()
                nv.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(dev))
                self._nv_unix = (nv, dev)

            nv, dev = self._nv_unix
            u = _Util()
            nv.nvmlDeviceGetUtilizationRates(dev, ctypes.byref(u))
            return float(u.gpu)
        except Exception:
            pass

        return -1.0   # N/A — zero subprocess on all platforms

    def _get_temp(self) -> float:
        # psutil — works on Linux; occasionally Windows with driver support
        try:
            temps = psutil.sensors_temperatures()
            for name in ["coretemp", "k10temp", "cpu_thermal", "acpitz",
                         "cpu-thermal", "zenpower", "it8688"]:
                if name in temps and temps[name]:
                    return temps[name][0].current
            for entries in temps.values():
                if entries:
                    return entries[0].current
        except Exception:
            pass

        # Windows: wmi module (pure Python COM, zero subprocess). Reuse a single
        # connection — building a fresh wmi.WMI() on every poll spins up a COM
        # connection each time and is very slow. Give up after one failure.
        if _OS == "Windows" and self._wmi_ok is not False:
            try:
                if self._wmi_conn is None:
                    import wmi  # type: ignore
                    self._wmi_conn = wmi.WMI(namespace="root/wmi")
                tz = self._wmi_conn.MSAcpi_ThermalZoneTemperature()
                if tz:
                    return (tz[0].CurrentTemperature / 10.0) - 273.15
            except Exception:
                self._wmi_ok   = False
                self._wmi_conn = None

        return -1.0   # N/A — zero subprocess on all platforms

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "cpu": self.cpu,
                "mem": self.mem,
                "net": self.net,
                "gpu": self.gpu,
                "tmp": self.tmp,
            }


class _LazyMetrics:
    def __init__(self):
        self._instance = None

    def snapshot(self):
        if self._instance is None:
            self._instance = _SysMetrics()
        return self._instance.snapshot()


_metrics = _LazyMetrics()

class HudCanvas(QWidget):
    def __init__(self, face_path: str, assistant_name: str = "J.A.R.V.I.S", parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setMinimumSize(300, 300)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.muted    = False
        self.speaking = False
        self.state    = "INITIALISING"
        self._assistant_name = assistant_name

        # The holographic head that fills the HUD. If it could not be imported
        # we fall back to the old glowing core so the panel is never empty.
        self._avatar = None
        if HoloAvatar is not None:
            try:
                self._avatar = HoloAvatar()
            except Exception:
                self._avatar = None

        # Which centrepiece to draw. Read once here and changed live by the
        # settings toggle; the avatar object is kept either way so switching
        # back is instant and costs no reload.
        try:
            from memory.config_manager import get_hud_style
            self.hud_style = get_hud_style()
        except Exception:
            self.hud_style = "face"
        self._core_phase = 0.0

        self._tick       = 0
        self._scale      = 1.0
        self._tgt_scale  = 1.0
        self._halo       = 55.0
        self._tgt_halo   = 55.0
        self._last_t     = time.time()
        self._step_t     = time.time()
        self._blink      = True
        self._blink_tick = 0

        # Rescaled-face cache: the smooth rescale is expensive, so we keep the
        # last result and only rebuild it when the (quantised) size changes.

        # Static grid-dot layer, pre-rendered once per size/theme into a pixmap
        # so paintEvent blits it in one call instead of thousands of drawPoint()s.
        self._grid_cache: QPixmap | None = None
        self._grid_key = None
        # Repaint throttle counter (idle frames drop to ~20 Hz — see _step()).
        self._paint_tick = 0

        # Live audio reactivity: _live_amp is written from the audio threads
        # (0.0–1.0), _amp_disp is the smoothed value the paint code reads.
        self._live_amp  = 0.0
        self._amp_disp  = 0.0
        # (frames, start_time, hop) posted by the playback thread — see
        # push_visemes(). None means "no schedule; use the plain level".
        self._visemes = None
        self._vis_i = None        # first schedule frame not yet handed to the mouth
        self._base_scale = 1.0    # slow "breathing" target; amp is added per-frame
        self._base_halo  = 55.0

        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._step)
        self._tmr.start(16)

    def glance(self, dx: float, dy: float, hold: float = 1.1) -> None:
        """Ask the avatar to look somewhere for a moment (see HoloAvatar.glance)."""
        try:
            if self._avatar is not None:
                self._avatar.glance(dx, dy, hold)
        except Exception:
            pass

    def push_visemes(self, frames, hop: float, at: float) -> None:
        """Thread-safe: hand over a schedule of (level, openness, width) frames.

        The playback thread writes up to 200 ms of audio in one go, so a single
        averaged level would only move the mouth five times a second — enough to
        flap, nowhere near enough to articulate. It instead posts the whole
        slice's worth of 20 ms frames here and `_step()` plays them out against
        the wall clock, in step with the audio going to the speakers.

        `at` is the wall-clock time this batch will *begin to sound*, which the
        caller tracks as a playback cursor. It is not the time of the call, and
        the difference is the whole point: `stream.write` returns once the buffer
        accepts the samples, so consecutive batches are handed over far faster
        than they play. Anchoring each one to "now" made every batch start while
        its predecessor was still sounding, so each schedule replaced the last
        after a couple of frames and the mouth only ever played the opening
        instant of every 200 ms — the reason it did not match the words.

        Successive batches are therefore *appended* into one continuous
        timeline, not swapped in. A paragraph is one schedule; the mouth stops
        falling into a gap at every chunk boundary and having to climb back out.
        """
        try:
            if not frames:
                return
            hop = max(1e-3, float(hop))
            at = float(at)
            new = list(frames)
            cur = self._visemes
            if cur is not None:
                old, t0, ohop = cur
                if abs(ohop - hop) < 1e-6:
                    # Where in the existing timeline does this batch land?
                    i = int(round((at - t0) / hop))
                    if 0 <= i <= len(old) + 1:
                        # Continues (or slightly overlaps) what is already
                        # queued: extend rather than restart. Drop whatever has
                        # already been played so the list cannot grow without
                        # bound over a long reply.
                        merged = old[:i] + new
                        played = int((time.time() - t0) / hop) - 2
                        if played > 60:
                            merged = merged[played:]
                            t0 += played * hop
                            if self._vis_i is not None:
                                self._vis_i = max(0, self._vis_i - played)
                        self._visemes = (merged, t0, hop)
                        return
            self._visemes = (new, at, hop)
            self._vis_i = None
        except Exception:
            pass

    def set_audio_level(self, level: float) -> None:
        """Thread-safe entry point for the audio threads. Stores the louder of
        the incoming level and the current value so brief gaps between chunks
        don't make the waveform stutter; _step() decays it back down."""
        try:
            lv = float(level)
        except (TypeError, ValueError):
            return
        if lv < 0.0:
            lv = 0.0
        elif lv > 1.0:
            lv = 1.0
        if lv > self._live_amp:
            self._live_amp = lv

    def _make_grid(self, W: int, H: int) -> QPixmap:
        """Pre-render the static grid-dot background into a transparent pixmap so
        paintEvent can blit it once per frame instead of running a nested
        drawPoint() loop across the whole widget every 16 ms."""
        pm = QPixmap(max(1, W), max(1, H))
        pm.fill(Qt.GlobalColor.transparent)
        gp = QPainter(pm)
        try:
            gp.setPen(QPen(qcol(C.PRI_GHO), 1))
            for x in range(0, W, 48):
                for y in range(0, H, 48):
                    gp.drawPoint(x, y)
        finally:
            gp.end()
        return pm

    def _step(self):
        self._tick += 1
        now = time.time()

        # ── Live audio reactivity ────────────────────────────────────────────
        # A viseme schedule, if one is playing, gives both the level and the
        # mouth shape for this exact instant; otherwise fall back to the peak
        # level the audio threads pushed in.
        v_open = v_wide = v_level = None
        v_seq = None
        sched = self._visemes
        if sched is not None:
            frames, t0, hop = sched
            i = int((now - t0) / hop)
            if 0 <= i < len(frames):
                # Hand over *every* frame since the last tick, not just the one
                # under the cursor. This timer runs at 60 Hz but the paint is
                # throttled and the machine may be busy, so a tick can span two
                # or three 20 ms frames — and a consonant closure is only two
                # frames long. Sampling one and discarding the rest is how the
                # closures between words went missing.
                j = self._vis_i if self._vis_i is not None else i
                v_seq = frames[max(0, j):i + 1]
                self._vis_i = max(j, i + 1)
                v_level, v_open, v_wide = frames[i]
                if v_seq:
                    peak = max(f[0] for f in v_seq)
                    if peak > self._live_amp:
                        self._live_amp = peak
            elif i >= len(frames):
                self._visemes = None        # schedule spent
                self._vis_i = None

        # Audio threads push peaks into _live_amp; decay it toward silence so
        # gaps between chunks fade out instead of freezing, then smooth it.
        self._live_amp *= 0.86
        self._amp_disp += (self._live_amp - self._amp_disp) * 0.45
        amp = self._amp_disp

        # The avatar animates off the very same smoothed level the waveform
        # uses — one audio source, so the mouth can never drift out of sync.
        dt = now - self._step_t
        self._step_t = now
        # Integrated, not derived from absolute time: multiplying wall-clock by
        # a rate that changes with state jumps the rings the instant Assistant Worker
        # starts talking. Same lesson the head's sway taught.
        self._core_phase += min(0.10, max(0.0, dt))

        if self._avatar is not None and self.hud_style == "face":
            self._avatar.step(dt, amp, speaking=self.speaking,
                              muted=self.muted, state=self.state,
                              v_open=v_open, v_wide=v_wide or 0.0,
                              v_level=v_level, v_seq=v_seq,
                              v_hop=(sched[2] if sched is not None else 0.02))
        else:
            # Fallback core: slow "breathing" base target, lifted by the level.
            if now - self._last_t > (0.12 if self.speaking else 0.5):
                if self.speaking:
                    self._base_scale = 1.03
                    self._base_halo  = 122.0
                elif self.muted:
                    self._base_scale = random.uniform(0.998, 1.002)
                    self._base_halo  = random.uniform(15, 28)
                else:
                    self._base_scale = random.uniform(1.001, 1.008)
                    self._base_halo  = random.uniform(48, 68)
                self._last_t = now

            if self.muted:
                self._tgt_scale, self._tgt_halo = self._base_scale, self._base_halo
            elif self.speaking:
                self._tgt_scale = self._base_scale + amp * 0.13
                self._tgt_halo  = self._base_halo  + amp * 95.0
            else:
                self._tgt_scale = self._base_scale + amp * 0.06
                self._tgt_halo  = self._base_halo  + amp * 75.0

            sp = 0.38 if self.speaking else (0.30 if amp > 0.02 else 0.15)
            self._scale += (self._tgt_scale - self._scale) * sp
            self._halo  += (self._tgt_halo  - self._halo)  * sp

        self._blink_tick += 1
        if self._blink_tick >= 38:
            self._blink = not self._blink
            self._blink_tick = 0
            _blinked = True
        else:
            _blinked = False

        # Repaint throttling — advancing the animation state above is cheap at
        # 60 Hz, but the paint is heavy. Active (speaking, audio, thinking) runs
        # at ~30 Hz, which is the frame rate animation has used for talking
        # characters forever and is indistinguishable here; idle drops to ~20 Hz
        # so a sleeping HUD stops pinning a CPU core. The visuals stay smooth
        # either way because the animation state keeps stepping at 60 Hz.
        self._paint_tick = (self._paint_tick + 1) % 6
        active = (self.speaking or amp > 0.02
                  or self.state in ("THINKING", "PROCESSING"))
        if _blinked or (self._paint_tick % 2 == 0 if active
                        else self._paint_tick % 3 == 0):
            # Nothing is on screen when the window is hidden or minimised, so
            # rendering the avatar into it is pure waste — and this app is meant
            # to sit running all day. The animation state above keeps stepping,
            # so it picks up mid-motion instead of snapping when you come back.
            if self._on_screen():
                self.update()

    def _on_screen(self) -> bool:
        """True only when this canvas can actually be seen by the user."""
        try:
            if not self.isVisible():
                return False
            win = self.window()
            return not (win.isMinimized() or win.isHidden())
        except Exception:
            return True      # never let a visibility check stop the HUD drawing

    # ── reactor core ─────────────────────────────────────────────────────────
    # The centrepiece for anyone who did not want a face looking back at them.
    # Built from the same budget as the head — software QPainter, no GPU — and
    # from the same principle: everything on it means something. The rings turn
    # at a rate the state sets, the spectrum ring is the real audio level, and
    # the core brightens with the voice. Nothing here is decoration that moves
    # for its own sake, which is what made the old glowing orb feel dead.

    def _core_colours(self):
        if self.muted:
            return qcol(C.MUTED_C), qcol(C.MUTED_C)
        if self.speaking:
            return qcol(C.PRI), qcol(C.ACC)
        if self.state in ("THINKING", "PROCESSING"):
            return qcol(C.PRI), qcol(C.ACC2)
        if self.state == "LISTENING":
            return qcol(C.PRI), qcol(C.GREEN)
        return qcol(C.PRI), qcol(C.PRI_DIM)

    def _paint_core(self, p: QPainter, cx: float, cy: float, r: float,
                    W: float = 0.0, H: float = 0.0):
        """Draw the reactor at (cx, cy) with outer radius r, using the whole
        canvas (W x H) for the marks that frame it."""
        main, acc = self._core_colours()
        bg = qcol(C.BG)
        amp = self._amp_disp
        t = self._core_phase
        live = (self.speaking or amp > 0.04) and not self.muted

        def blend(col: QColor, a: float) -> QColor:
            """Pre-mix onto the background instead of asking Qt to composite.
            The raster engine's opaque path is several times faster than its
            translucent one, and everything here is a line or an arc."""
            k = max(0.0, min(1.0, a))
            return QColor(int(bg.red()   + (col.red()   - bg.red())   * k),
                          int(bg.green() + (col.green() - bg.green()) * k),
                          int(bg.blue()  + (col.blue()  - bg.blue())  * k))

        p.setBrush(Qt.BrushStyle.NoBrush)

        # 1. The atmosphere. One radial gradient doing what a stack of discs did
        #    badly: a wide, soft body of light that gives the thing presence
        #    before any detail is read. This single element decides whether the
        #    HUD looks vast or looks small, so it is drawn first and drawn big.
        # Concentrated rather than spread: a gradient reaching the outer rim
        # washes the whole disc a flat dim blue and reads as fog. Ending it at
        # two thirds leaves it a body of light with somewhere to fall off to,
        # which is what makes it look lit rather than tinted.
        lift = 1.0 + 0.55 * amp + (0.18 if self.speaking else 0.0)
        p.setPen(Qt.PenStyle.NoPen)
        for gr, a0, a1 in ((r * 0.70, 0.30, 0.0), (r * 0.34, 0.34, 0.0)):
            g = QRadialGradient(cx, cy, gr)
            g.setColorAt(0.00, blend(main, min(0.95, a0 * lift)))
            g.setColorAt(0.45, blend(main, min(0.95, a0 * lift * 0.52)))
            g.setColorAt(0.78, blend(main, min(0.95, a0 * lift * 0.18)))
            g.setColorAt(1.00, blend(main, a1))
            p.setBrush(QBrush(g))
            p.drawEllipse(QRectF(cx - gr, cy - gr, gr * 2, gr * 2))
        p.setBrush(Qt.BrushStyle.NoBrush)

        # 2. Frame marks at the corners of the whole canvas, not of the circle.
        #    They are what set the scale: the eye reads the reactor as filling
        #    the room rather than sitting in the middle of it.
        if W > 40 and H > 40:
            m, arm = min(W, H) * 0.035, min(W, H) * 0.055
            p.setPen(QPen(blend(main, 0.45), 1.4))
            for sx, sy in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
                x = cx + sx * (W / 2 - m)
                y = cy + sy * (H / 2 - m)
                p.drawLine(QLineF(x, y, x - sx * arm, y))
                p.drawLine(QLineF(x, y, x, y - sy * arm))

        # 3. Crosshair across the full canvas, broken around the core so it
        #    frames the reactor rather than crossing it.
        p.setPen(QPen(blend(main, 0.16), 1))
        gap = r * 0.62
        if W > 40:
            p.drawLine(QLineF(cx - W / 2, cy, cx - gap, cy))
            p.drawLine(QLineF(cx + gap, cy, cx + W / 2, cy))
        if H > 40:
            p.drawLine(QLineF(cx, cy - H / 2, cx, cy - gap))
            p.drawLine(QLineF(cx, cy + gap, cx, cy + H / 2))

        # 4. Two thin outer circles. Sparse on purpose — a dense ring reads as a
        #    grey band at this size, and restraint is what made the original
        #    look expensive.
        for rr, a in ((1.00, 0.34), (0.93, 0.16)):
            rad = r * rr
            p.setPen(QPen(blend(main, a), 1))
            p.drawEllipse(QRectF(cx - rad, cy - rad, rad * 2, rad * 2))

        # 5. Long, sparse graduations: 24 majors reaching well in from the rim,
        #    with shorter minors between them.
        major, minor = [], []
        for i in range(72):
            a = math.radians(i * 5.0)
            ca, sa = math.cos(a), math.sin(a)
            if i % 3 == 0:
                major.append(QLineF(cx + ca * r * 0.885, cy + sa * r * 0.885,
                                    cx + ca * r * 0.985, cy + sa * r * 0.985))
            else:
                minor.append(QLineF(cx + ca * r * 0.945, cy + sa * r * 0.945,
                                    cx + ca * r * 0.985, cy + sa * r * 0.985))
        p.setPen(QPen(blend(main, 0.42), 1.3))
        p.drawLines(major)
        p.setPen(QPen(blend(main, 0.18), 1))
        p.drawLines(minor)

        # 6. Sweeping arcs. Long spans, not dashes — the original's grandeur
        #    came from a few big strokes. Speed is the state: idle drifts,
        #    thinking hurries, speaking runs.
        rate = 1.0 + (1.9 if self.state in ("THINKING", "PROCESSING") else 0.0) \
                   + (1.2 if self.speaking else 0.0)
        for k, (rr, span, count, dirn, col, a, wid) in enumerate((
                (0.955, 118, 2, +1, acc,  0.75, 2.0),
                (0.845, 82,  3, -1, main, 0.38, 1.3),
                (0.760, 150, 1, +1, acc,  0.45, 1.6),
                (0.660, 64,  4, -1, main, 0.26, 1.1),
                (0.545, 128, 2, +1, main, 0.30, 1.2))):
            rad = r * rr
            p.setPen(QPen(blend(col, a), wid))
            box = QRectF(cx - rad, cy - rad, rad * 2, rad * 2)
            base = (t * rate * (9 + k * 6) * dirn) % 360.0
            for sgm in range(count):
                p.drawArc(box, int((base + sgm * (360.0 / count)) * 16),
                          int(span * 16))

        # 7. The voice, as a ring of graduations that grow with it. Kept out at
        #    a wide radius so it never crowds the middle.
        n = 60
        ring = r * 0.415
        spikes = []
        for i in range(n):
            a = math.radians(i * (360.0 / n))
            ca, sa = math.cos(a), math.sin(a)
            wob = 0.5 + 0.5 * math.sin(t * 2.3 + i * 0.42)
            idle = 0.018 + 0.012 * math.sin(t * 1.2 + i * 0.7)
            h = r * (idle + (amp * 0.20 * wob if live else 0.0))
            spikes.append(QLineF(cx + ca * ring, cy + sa * ring,
                                 cx + ca * (ring + h), cy + sa * (ring + h)))
        p.setPen(QPen(blend(acc if live else main, 0.25 + 0.5 * amp), 1.6))
        p.drawLines(spikes)

        # 8. The inner ring the name sits in.
        inner = r * 0.355
        p.setPen(QPen(blend(acc, 0.30 + 0.45 * amp), 1.5))
        p.drawEllipse(QRectF(cx - inner, cy - inner, inner * 2, inner * 2))

        # 9. The name, sized from the string rather than from the radius alone:
        #    "J.A.R.V.I.S" and a name someone renamed to "MAX" are very
        #    different widths, and a fixed fraction of r spills one of them past
        #    the ring it is supposed to sit inside.
        name = self._assistant_name or ""
        if name:
            space = max(1.0, r * 0.018)
            fsz = max(8, int(min(r * 0.105,
                                 (inner * 1.75) / max(1, len(name)) * 1.6 - space)))
            f = QFont("Segoe UI", fsz, QFont.Weight.Bold)
            f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, space)
            p.setFont(f)
            p.setPen(QPen(blend(qcol(C.WHITE), 0.6 + 0.4 * min(1.0, amp * 2)), 1))
            p.drawText(QRectF(cx - r, cy - fsz, r * 2, fsz * 2),
                       Qt.AlignmentFlag.AlignCenter, name)

    def paintEvent(self, _):
        p = QPainter(self)
        try:
            if not p.isActive():
                return
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.fillRect(self.rect(), qcol(C.BG))

            W, H = self.width(), self.height()
            if W <= 0 or H <= 0:
                return
            cx, cy = W / 2, H / 2
            fw = min(W, H)

            # grid dots — blitted from a cached layer; rebuilt only when the size
            # or the theme's ghost colour changes (so live re-theming still works).
            _gkey = (W, H, C.PRI_GHO)
            if self._grid_cache is None or self._grid_key != _gkey:
                self._grid_cache = self._make_grid(W, H)
                self._grid_key   = _gkey
            p.drawPixmap(0, 0, self._grid_cache)

            _sy_status = cy + fw * 0.40
            if self._avatar is not None and self.hud_style == "face":
                _band_t = 12.0
                _band_h = max(60.0, _sy_status - 12.0 - _band_t)
                _r_head = min(fw * 0.355, _band_h / (self._avatar.SPAN + 0.08))
                _head_cy = _band_t + (_band_h - self._avatar.SPAN * _r_head) / 2.0 + _r_head

                if self.muted:
                    _main = _acc = qcol(C.MUTED_C)
                else:
                    _main = qcol(C.PRI)
                    if self.speaking:
                        _acc = qcol(C.ACC)
                    elif self.state in ("THINKING", "PROCESSING"):
                        _acc = qcol(C.ACC2)
                    elif self.state == "LISTENING":
                        _acc = qcol(C.GREEN)
                    else:
                        _acc = qcol(C.PRI)
                self._avatar.paint(p, cx, _head_cy, _r_head, _main, _acc, qcol(C.BG))

            # reactor core — the other centrepiece, and the fallback if the head
            # could not be built. There is no third path: the old face.png branch
            # was unreachable (no such file ships) and the bare orb it fell through
            # to is what this replaces.
            else:
                _band_t = 12.0
                _band_h = max(60.0, _sy_status - 12.0 - _band_t)
                _r = min(W * 0.46, _band_h / 2.0)
                self._paint_core(p, cx, _band_t + _band_h / 2.0, _r, W, _band_h)

            # status text
            sy = _sy_status
            if self.muted:
                txt, col = "⊘  MUTED",     qcol(C.MUTED_C)
            elif self.speaking:
                txt, col = "●  SPEAKING",  qcol(C.ACC)
            elif self.state == "THINKING":
                sym = "◈" if self._blink else "◇"
                txt, col = f"{sym}  THINKING",   qcol(C.ACC2)
            elif self.state == "PROCESSING":
                sym = "▷" if self._blink else "▶"
                txt, col = f"{sym}  PROCESSING", qcol(C.ACC2)
            elif self.state == "LISTENING":
                sym = "●" if self._blink else "○"
                txt, col = f"{sym}  LISTENING",  qcol(C.GREEN)
            else:
                sym = "●" if self._blink else "○"
                txt, col = f"{sym}  {self.state}", qcol(C.PRI)

            p.setPen(QPen(col, 1))
            p.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
            p.drawText(QRectF(0, sy, W, 26), Qt.AlignmentFlag.AlignCenter, txt)

            # waveform — reacts to the real audio level (mic while listening,
            # Assistant Worker's own voice while speaking). Falls back to a gentle idle
            # ripple when there's no sound. _amp_disp is the smoothed 0–1 level.
            wy = sy + 30
            N, bw = 36, 8
            wx0 = (W - N * bw) / 2
            amp = self._amp_disp
            mid = (N - 1) / 2.0
            for i in range(N):
                if self.muted:
                    hgt, cl = 2, qcol(C.MUTED_C)
                else:
                    env     = (1.0 - abs(i - mid) / mid) ** 0.7      # center-weighted hump
                    shimmer = 0.55 + 0.45 * math.sin(self._tick * 0.18 + i * 0.7)
                    idle    = 3.0 + 2.0 * math.sin(self._tick * 0.09 + i * 0.6)
                    hgt     = int(max(2, min(24, idle + amp * 22.0 * env * shimmer)))
                    if amp > 0.05:
                        cl = qcol(C.PRI) if hgt > 12 else qcol(C.PRI_DIM)
                    else:
                        cl = qcol(C.BORDER_B)
                p.fillRect(QRectF(wx0 + i * bw, wy + 20 - hgt, bw - 1, hgt), cl)
        finally:
            p.end()

class MetricBar(QWidget):

    def __init__(self, label: str, color: str = C.PRI, parent=None):
        super().__init__(parent)
        self._label = label
        self._color = color
        self._value = 0.0       # 0–100
        self._text  = "--"
        self.setFixedHeight(38)
        self.setMinimumWidth(80)

    def set_value(self, pct: float, text: str):
        v = max(0.0, min(100.0, pct))
        if v == self._value and text == self._text:
            return          # unchanged — skip the repaint
        self._value = v
        self._text  = text
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        try:
            if not p.isActive():
                return
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            W, H = self.width(), self.height()
            if W <= 0 or H <= 0:
                return

            p.setBrush(QBrush(qcol(C.PANEL2)))
            p.setPen(QPen(qcol(C.BORDER_A), 1))
            p.drawRoundedRect(QRectF(1, 1, W - 2, H - 2), 4, 4)

            bar_h   = 4
            bar_y   = H - bar_h - 5
            bar_w   = W - 12
            bar_x   = 6
            fill_w  = int(bar_w * self._value / 100)

            p.setBrush(QBrush(qcol(C.BAR_BG)))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(bar_x, bar_y, bar_w, bar_h), 2, 2)

            if self._value > 85:
                bar_col = qcol(C.RED)
            elif self._value > 65:
                bar_col = qcol(C.ACC)
            else:
                bar_col = qcol(self._color)

            if fill_w > 0:
                p.setBrush(QBrush(bar_col))
                p.drawRoundedRect(QRectF(bar_x, bar_y, fill_w, bar_h), 2, 2)

            p.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
            p.setPen(QPen(qcol(C.TEXT_DIM), 1))
            p.drawText(QRectF(8, 5, 50, 14), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._label)

            p.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            p.setPen(QPen(bar_col if self._text != "--" else qcol(C.TEXT_DIM), 1))
            p.drawText(QRectF(0, 4, W - 6, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self._text)
        finally:
            p.end()

from widgets.camera_view import CameraView
from widgets.clipboard_card import ClipboardCard, is_secret
from widgets.composer import Composer, dropped_file
from widgets.conversation_log import ASSISTANT, NOTE, PROBLEM, YOU, LogWidget
from widgets.icons import IconButton
from widgets.look_sheet import HueWheel, LookSheet
from widgets.models_sheet import _MODEL_DOWNLOADS, OfflineModelsOverlay, _finish_model_downloads
from widgets.sheet import open_sheets
from widgets.stage import Stage
from widgets.ui_kit import push, set_kind

_AT_WORK = ("THINKING", "PROCESSING", "ACTING", "SPEAKING")  # the user may stop it
_ON_PHONE = {YOU: "user", ASSISTANT: "assistant", NOTE: "note", PROBLEM: "problem"}


_FILE_ICONS = {
    "image":   ("🖼", "#00d4ff"), "video":   ("🎬", "#ff6b00"),
    "audio":   ("🎵", "#cc44ff"), "pdf":     ("📄", "#ff4444"),
    "word":    ("📝", "#4488ff"), "excel":   ("📊", "#44bb44"),
    "code":    ("💻", "#ffcc00"), "archive": ("📦", "#ff8844"),
    "pptx":    ("📊", "#ff6622"), "text":    ("📃", "#aaaaaa"),
    "data":    ("🔧", "#88ddff"), "unknown": ("📎", "#888888"),
}
_EXT_TO_CAT = {
    **dict.fromkeys(["jpg","jpeg","png","gif","webp","bmp","tiff","svg","ico"], "image"),
    **dict.fromkeys(["mp4","avi","mov","mkv","wmv","flv","webm","m4v"],         "video"),
    **dict.fromkeys(["mp3","wav","ogg","m4a","aac","flac","wma","opus"],        "audio"),
    **dict.fromkeys(["pdf"],                                                     "pdf"),
    **dict.fromkeys(["doc","docx"],                                              "word"),
    **dict.fromkeys(["xls","xlsx","ods"],                                        "excel"),
    **dict.fromkeys(["ppt","pptx"],                                              "pptx"),
    **dict.fromkeys(["py","js","ts","jsx","tsx","html","css","java","c","cpp",
                     "cs","go","rs","rb","php","swift","kt","sh","sql","lua"],   "code"),
    **dict.fromkeys(["zip","rar","tar","gz","7z","bz2","xz"],                   "archive"),
    **dict.fromkeys(["txt","md","rst","log"],                                    "text"),
    **dict.fromkeys(["csv","tsv","json","xml"],                                  "data"),
}

def _file_category(path: Path) -> str:
    return _EXT_TO_CAT.get(path.suffix.lower().lstrip("."), "unknown")

def _fmt_size(size: int) -> str:
    if   size < 1024:    return f"{size} B"
    elif size < 1024**2: return f"{size/1024:.1f} KB"
    elif size < 1024**3: return f"{size/1024**2:.1f} MB"
    else:                return f"{size/1024**3:.1f} GB"


def _saved_user_name() -> str:
    """What to call the user: from the settings, or else what the assistant remembers."""
    from memory.config_manager import get_user_name
    from memory.memory_manager import load_memory
    remembered = (load_memory().get("identity") or {}).get("name")
    if isinstance(remembered, dict):
        remembered = remembered.get("value")
    return str(get_user_name() or remembered or "").strip()


class AssistantWorkerWindow(QMainWindow):
    _quit_sig       = pyqtSignal()           # quit asked for off the window's thread
    _log_sig        = pyqtSignal(str)
    _state_sig      = pyqtSignal(str)
    _content_sig    = pyqtSignal(str, str)   # (title, text) — thread-safe content display
    _reconfig_sig   = pyqtSignal()           # trigger setup overlay from any thread
    _camera_sig     = pyqtSignal(bytes)      # show camera frame preview (small overlay)
    _cam_stream_sig = pyqtSignal(bool)       # True=start live stream, False=stop
    _cam_frame_sig  = pyqtSignal(bytes)      # live camera frame → HUD area
    _video_open_sig  = pyqtSignal(str, str, bool, str)  # video, title, muted, audio
    _wake_btns_sig   = pyqtSignal()          # wake state resolved off-thread
    _video_close_sig = pyqtSignal()
    _video_mute_sig  = pyqtSignal(bool)
    _phone_sig      = pyqtSignal()           # a phone has connected (thread-safe)
    _phone_ready_sig = pyqtSignal(object)    # control from the phone has started (thread-safe)
    _phone_file_sig = pyqtSignal(str)        # a file has come from the phone (thread-safe)
    _ask_sig        = pyqtSignal(str)        # what the user typed somewhere else (thread-safe)
    _confirm_sig    = pyqtSignal(str, str)   # (title, detail) — irreversible-action gate
    _confirm_hide_sig = pyqtSignal()
    _wake_dl_sig    = pyqtSignal(bool, str)  # wake-word install finished (ok, message)
    _quiz_sig       = pyqtSignal(str, object, object)  # (topic, questions, grader)
    _quiz_hide_sig  = pyqtSignal()
    _review_sig     = pyqtSignal(str, str, object, object)  # document review payload
    _transcript_sig = pyqtSignal(str)                  # live transcription text (thread-safe)
    _caption_sig    = pyqtSignal(str, str)             # (who, words so far) while they are spoken
    _audio_sig      = pyqtSignal(float)
    _floating_sig   = pyqtSignal()
    _mode_sig       = pyqtSignal(object)               # online/offline/connecting/reconnecting mode badge (thread-safe)
    _provider_problem_sig = pyqtSignal(str)            # why the chosen AI service is not answering, or ""
    _sample_sig     = pyqtSignal(bool)                 # the voice sample ended (whether it could be played)

    def __init__(self, face_path: str):
        super().__init__()
        self._face_path = face_path

        # Load customization from config
        _cfg = _read_full_config()
        self._assistant_name: str = (_cfg.get("assistant_name") or "Jarvis").strip()

        # Apply the saved UI colour BEFORE panels/stylesheets are built
        _ui_color = (_cfg.get("ui_color") or "").strip()
        if _ui_color and _ui_color.lower() != DEFAULT_UI_COLOR:
            apply_ui_accent(_ui_color)

        self.setWindowTitle(self._assistant_name)
        from core.paths import get_icon_path
        icon_path = str(get_icon_path())
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))
        self.setAcceptDrops(True)
        self._open_inside(QApplication.primaryScreen().availableGeometry())

        self.on_text_command   = None
        self.on_remote_clicked = None   # callable: () -> (url, key) | None
        self.on_interrupt      = None   # callable: () -> None — stop Assistant Worker mid-speech
        self.on_voice_change   = None   # callable: () -> None — rebuild session with new voice
        self.on_audio_device_change = None  # callable: () -> None — reopen audio streams
        self.on_volume_change  = None   # callable: (pct: int) -> None — live PCM volume scaling
        self._confirm_overlay  = None   # the QuestionSheet, while one is on screen
        self.get_plugins       = None   # callable: () -> list[dict], set by JarvisLive
        self.get_plugin_settings = None # callable: () -> list[dict] settings schemas, set by JarvisLive
        self.on_plugins_changed = None  # callable: () -> None — connect again with the plugins as they are now
        self.on_wake_toggle    = None   # callable: (enable: bool) -> str, set by JarvisLive
        self.on_wake_manual    = None   # callable: () -> None — manual sleep/wake
        self.on_push_to_talk   = None   # callable: (enable: bool) -> str scope
        self.ptt_hold          = None   # callable: (held: bool) -> None — windowed chord
        self.wake_get_state    = None   # callable: () -> dict {enabled, awake, ready}
        self._muted            = False
        self._under_mute       = "READY"  # what the voice would be doing if the microphone were on
        self._mode             = ""       # CLOUD, OFFLINE, CONNECTING or RECONNECTING, once known
        self._current_file: str | None = None
        self._phone = None     # the panel that connects a phone, while it is open
        self._show_on_phone = None  # called with what connected phones show too
        self._status = dict(state="READY", words="", busy=False)  # the voice state, as phones get it

        # Instantiate HUD, but don't add to layout (it's hidden for now)
        self.hud = HudCanvas(face_path, self._assistant_name)
        self.hud._tmr.stop()
        self._init_tray()

        # Re-initialize the stack for camera/video calls (even if not in layout)
        self._hud_cam_stack = QStackedWidget()
        self._hud_cam_stack.addWidget(self.hud)
        self._hud_cam_stack.hide()

        # Camera & video playback state
        self._video_player = None
        self._video_sound = None
        self._video_sound_out = None
        self._video_audio = None
        self._video_sync = None
        self._video_title = QLabel()
        self._video_mute_btn = QPushButton()
        self._video_item = None
        self._video_widget = None
        self._video_scene = None
        self._video_split = False
        self._video_on = False
        self._video_auto_muted = False

        # Load avatar
        self._avatar_path = face_path
        self._avatar = None
        if os.path.exists(face_path):
            px = QPixmap(face_path)
            if not px.isNull():
                self._avatar = QLabel()
                self._avatar.setFixedSize(48, 48)
                self._avatar.setScaledContents(True)
                # Circular mask
                mask = QBitmap(48, 48)
                mask.fill(Qt.GlobalColor.white)
                p = QPainter(mask)
                try:
                    p.setRenderHint(QPainter.RenderHint.Antialiasing)
                    p.setBrush(Qt.GlobalColor.black)
                    p.drawEllipse(0, 0, 48, 48)
                finally:
                    p.end()
                self._avatar.setMask(mask)
                self._avatar.setPixmap(px.scaled(48, 48, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation))
        if self._avatar is None:
            self._avatar = QLabel("AW")
            self._avatar.setFixedSize(48, 48)
            self._avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._avatar.setStyleSheet(f"background: {C.DARK}; border-radius: 24px; color: {C.PRI}; font-weight: bold;")

        self._assistant_state = "READY"
        self._resting_state = "READY"  # what the voice goes back to after a turn or a task

        central = QWidget()
        central.setObjectName("central")
        central.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        central.setStyleSheet(f"QWidget#central {{ background: {C.BG}; }}")
        self.setCentralWidget(central)

        # Main layout: Header at top, Horizontal split in center
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 1. The top bar, and under it the sidebar beside the place that is open
        self._provider_problem = ""
        root.addWidget(self._build_header())
        self._show_provider()
        body = QHBoxLayout()
        body.setSpacing(0)
        self._narrow = False
        self._sidebar = AppSidebar()
        body.addWidget(self._sidebar)
        self._pages = QStackedWidget()
        body.addWidget(self._pages, 1)
        root.addLayout(body, 1)

        # 2. The conversation, and the voice pane that opens on its right
        self._splitter = QSplitter(Qt.Orientation.Horizontal)
        self._splitter.setHandleWidth(1)
        self._splitter.setStyleSheet(f"QSplitter::handle {{ background: {C.BORDER}; }}")
        left_col = QWidget()
        left_lay = QVBoxLayout(left_col)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.setSpacing(0)
        self._status_label = QLabel()  # only there when something needs the user's attention
        self._status_label.setTextFormat(Qt.TextFormat.PlainText)
        self._status_label.setWordWrap(True)
        self._status_label.setFont(QFont(TEXT_FONT, 10))
        self._status_label.setStyleSheet(f"color: {C.RED}; background: transparent; padding: 6px 24px;")
        self._status_label.hide()
        left_lay.addWidget(self._status_label)
        from widgets.app_chat import AttachmentCard, ChatToolbar
        self._chat_tools = QWidget()  # filled once the agent controls exist
        QVBoxLayout(self._chat_tools).setContentsMargins(0, 0, 0, 0)
        left_lay.addWidget(self._chat_tools)
        self._attachment = AttachmentCard()

        said = QWidget()
        said_lay = QVBoxLayout(said)
        said_lay.setContentsMargins(0, 0, 0, 0)
        said_lay.setSpacing(0)
        self._log = LogWidget()
        said_lay.addWidget(self._log, stretch=1)
        from widgets.result_cards import build_content_card, build_quiz_card
        self._content_panel = build_content_card(self)
        self._quiz_panel = build_quiz_card(self)
        said_lay.addWidget(self._content_panel)
        said_lay.addWidget(self._quiz_panel)
        self._stage = Stage(said)
        self._voice_orb = self._stage.line
        left_lay.addWidget(self._stage, stretch=1)

        from widgets.agent_controls import AgentControls
        self._agent_controls = AgentControls(self)
        self._toolbar = ChatToolbar(self)
        self._chat_tools.layout().addWidget(self._toolbar)
        attached = QHBoxLayout()
        attached.setContentsMargins(24, 0, 24, 0)
        attached.addWidget(self._attachment)
        left_lay.addLayout(attached)
        left_lay.addWidget(self._build_composer())

        self._voice_panel = self._build_voice_panel()
        self._voice_panel.hide()
        self._splitter.addWidget(left_col)
        self._splitter.addWidget(self._voice_panel)
        self._splitter.setStretchFactor(0, 1)
        self._splitter.setStretchFactor(1, 0)
        self._splitter.setCollapsible(0, False)
        self._splitter.setCollapsible(1, False)
        self._places: dict = {"assistant": self._splitter}
        self._pages.addWidget(self._splitter)
        self._place = ""

        self._stage.name = _saved_user_name()
        self._stage.refresh()
        self._stage.chosen.connect(self._take_idea)
        self._stage.stop.clicked.connect(self._agent_controls.stop)
        self._stage.pause.clicked.connect(self._agent_controls.pause_or_continue)
        self._agent_controls.task_changed.connect(self._stage.show_task)
        self._agent_controls.task_changed.connect(self._tell_phone_task)
        self._log.textChanged.connect(self._words_arrived)
        self._audio_sig.connect(self._receive_audio)
        self._floating_sig.connect(self._agent_controls.visit)
        self._log.said.connect(self._show_final_words)
        self._confirm_over = QTimer(self)
        self._confirm_over.setSingleShot(True)
        self._confirm_over.setInterval(int(confirm.TIMEOUT_SECONDS * 1000))
        self._confirm_over.timeout.connect(self._confirm_expired)
        self._log.setAccessibleName("Conversation")
        self._settings = None  # the settings menu while it is open
        self._wake_busy = False  # the wake word is being downloaded
        self._warm_wake_state()

        self._current_mic_level = 0.0
        self._displayed_mic_pct = -1

        self._quit_sig.connect(self.exit_app)
        self._log_sig.connect(self._log.append_log)
        self._state_sig.connect(self._apply_state)
        self._content_sig.connect(self._show_content)
        self._reconfig_sig.connect(self._key_rejected)
        self._phone_sig.connect(self._phone_connected)
        self._phone_ready_sig.connect(self._phone_ready)
        self._phone_file_sig.connect(self._file_from_phone)
        self._ask_sig.connect(self._ask)
        self._camera_sig.connect(self._show_camera_frame)
        self._confirm_sig.connect(self._show_confirm_banner)
        self._confirm_hide_sig.connect(self._hide_confirm_banner)
        self._cam_stream_sig.connect(self._on_cam_stream)
        self._cam_frame_sig.connect(self._on_cam_frame)
        self._wake_btns_sig.connect(self._refresh_settings)
        self._video_open_sig.connect(self._on_video_open)
        self._video_close_sig.connect(self._on_video_close)
        self._video_mute_sig.connect(self._on_video_mute)
        self._wake_dl_sig.connect(self._on_wake_install_done)
        self._quiz_sig.connect(self._show_quiz)
        self._quiz_hide_sig.connect(self._hide_quiz)
        self._review_sig.connect(self._show_review)
        self._transcript_sig.connect(self._apply_transcript)
        self._caption_sig.connect(self._show_caption)
        self._mode_sig.connect(self._apply_mode)
        self._provider_problem_sig.connect(self._show_provider_problem)
        self._sample_sig.connect(self._on_sample_over)
        self._cam_stop = threading.Event()

        self._sidebar.chosen.connect(self.show_page)
        self._header.searched.connect(self._search_everything)
        self._header.theme_asked.connect(self._switch_theme)
        self.on_language_change = None  # callable: () -> None — connect again with the new language
        self.show_page("home")
        i18n.subscribe(self._retranslate)

        self._camera_view = CameraView(self._stage)
        self._camera_view.turned_off.connect(self.stop_camera_stream)

        self._clipboard_card = ClipboardCard(self._stage)
        self._clipboard_card.chosen.connect(self._ask)
        QApplication.clipboard().dataChanged.connect(self._on_clipboard_changed)

        self._overlay = None  # the SetupSheet, while it is open
        self._ready = self._check_config()
        if not self._ready:
            self._show_setup()

        sc_mute = QShortcut(QKeySequence("F4"), self)
        sc_mute.activated.connect(self._toggle_mute)
        sc_mute2 = QShortcut(QKeySequence("Ctrl+M"), self)
        sc_mute2.activated.connect(self._toggle_mute)
        from memory.config_manager import get_push_to_talk_enabled
        self._talk_key = QShortcut(QKeySequence("Ctrl+Space"), self)
        self._talk_key.activated.connect(self._on_talk_clicked)
        self._talk_key.setEnabled(not get_push_to_talk_enabled())
        sc_full = QShortcut(QKeySequence("F11"), self)
        sc_full.activated.connect(self._toggle_fullscreen)
        sc_work = QShortcut(QKeySequence("Ctrl+Shift+W"), self)
        sc_work.activated.connect(self._open_workspace)
        sc_intr = QShortcut(QKeySequence("Escape"), self)
        sc_intr.activated.connect(self._escape)
        localize.install(QApplication.instance())
        saved_theme = theme_mode()
        if saved_theme != "Dark":
            set_theme(saved_theme)
        self._retranslate(i18n.language())
        if self._ready:
            self._places["home"].entry.setFocus()  # typing can start at once

    # ── Places ───────────────────────────────────────────────────────────────

    def show_page(self, key: str) -> None:
        """Open one of the sidebar's places. Each is built the first time it is asked for."""
        if key not in self._places:
            if key == "home":
                place = Dashboard(self)
            elif key == "voice":
                place = VoiceScreen(self)
            elif key == "settings":
                place = SettingsScreen(self)
            else:
                place = section(self, key)
            self._places[key] = place
            self._pages.addWidget(place)
        self._place = key
        place = self._places[key]
        self._pages.setCurrentWidget(place)
        if key != "assistant":
            place.refresh()
        elif self._ready:
            self._input.setFocus()
        self._sidebar.select(key)
        self._header.page.setText(title_of(key))

    def _search_everything(self, words: str) -> None:
        """Memory, documents, conversation notes and the rest, answered in the conversation."""
        if not words:
            return
        from core.knowledge import recall
        self.show_page("assistant")
        found = recall.search(words, limit=8)
        self._log.add(NOTE, i18n.tr("Search results for {words}", words=words))
        for item in found:
            self._log.add(NOTE, f"{item.get('kind', '')}: {item.get('title') or item.get('text', '')}"[:200])
        if not found:
            self._log.add(NOTE, i18n.tr("Nothing was found."))

    def _switch_theme(self) -> None:
        light = C.BG == current_palette()["BG"] and QColor(C.BG).lightness() > 128
        save_theme("Dark" if light else "Light")
        self._header.theme.show_as("sun" if light else "moon", "Switch between light and dark")

    def _retranslate(self, _code: str = "") -> None:
        """What is painted or put together in code, which the translation filter cannot see."""
        for item in self._sidebar.items.values():
            item.setToolTip(i18n.tr(item.english))
            item.setAccessibleName(i18n.tr(item.english))
            item.update()
        self._stage.refresh()
        self._apply_state(self._assistant_state)
        if self._place and self._place != "assistant":
            self._places[self._place].refresh()

    def _language_changed(self) -> None:
        """The conversation's language changed. The connection is renewed once nothing is being done,
        keeping what was said."""
        if self._assistant_state in _AT_WORK:
            QTimer.singleShot(1500, self._language_changed)
        elif self.on_language_change:
            self.on_language_change()


    def _init_tray(self):
        from core import autostart
        from core.paths import get_icon_path
        self._tray = QSystemTrayIcon(self)
        icon_path = str(get_icon_path())
        if os.path.exists(icon_path):
            self._tray.setIcon(QIcon(icon_path))
        else:
            self._tray.setIcon(self.style().standardIcon(QApplication.style().StandardPixmap.SP_ComputerIcon))
        self._tray.setToolTip(self._assistant_name)
        menu = QMenu()
        menu.addAction("Open").triggered.connect(self._restore_from_tray)
        menu.addSeparator()
        start = menu.addAction("Start with Windows" if _OS == "Windows" else "Start with the computer")
        start.setCheckable(True)
        start.triggered.connect(self._set_autostart)
        menu.aboutToShow.connect(lambda: start.setChecked(autostart.is_enabled()))
        menu.addSeparator()
        menu.addAction("Quit").triggered.connect(self.exit_app)
        self._tray.setContextMenu(menu)
        self._tray.activated.connect(self._on_tray_activated)
        self._tray.show()

    def _open_inside(self, screen):
        """In the middle of the screen, and smaller than usual on a scaled laptop screen without room for more."""
        room = screen.adjusted(8, 40, -8, -8)  # above the window comes its title bar
        size = QSize(_DEFAULT_W, _DEFAULT_H).boundedTo(room.size())
        self.setMinimumSize(QSize(_MIN_W, _MIN_H).boundedTo(size))
        place = QRect(room.topLeft(), size)
        place.moveCenter(room.center())
        self.setGeometry(place)

    def _restore_from_tray(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self._restore_from_tray()

    def _tell_presence(self, away):
        if hasattr(self, "_agent_controls") and not getattr(self, "_is_quitting", False):
            self._agent_controls.window_away(away)

    def showEvent(self, event):
        super().showEvent(event)
        own_title_bar(self)
        self._tell_presence(self.isMinimized())

    def hideEvent(self, event):
        super().hideEvent(event)
        self._tell_presence(True)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self._tell_presence(self.isMinimized() or not self.isVisible())

    def closeEvent(self, event):
        if getattr(self, "_is_quitting", False):
            if hasattr(self, "_tray") and self._tray:
                self._tray.hide()
            if hasattr(self, "on_shutdown") and callable(self.on_shutdown):
                try:
                    self.on_shutdown()
                except Exception as e:
                    print(f"[Exit] Shutdown error: {e}")
            event.accept()
        else:
            event.ignore()
            self.hide()
            if hasattr(self, "_tray") and self._tray and self._tray.isVisible():
                self._tray.showMessage(
                    "JARVIS 2.0",
                    i18n.tr("JARVIS 2.0 is running in the background."),
                    QSystemTrayIcon.MessageIcon.Information,
                    2000,
                )

    def exit_app(self):
        """Full clean application shutdown."""
        self._is_quitting = True
        if hasattr(self, "_tray") and self._tray:
            self._tray.hide()
        if hasattr(self, "on_shutdown") and callable(self.on_shutdown):
            try:
                self.on_shutdown()
            except Exception as e:
                print(f"[Exit] Shutdown error: {e}")
        self.close()
        app = QApplication.instance()
        if app:
            app.quit()

    # --- Live camera stream in HUD area ------------------------------------
    def _show_camera_frame(self, img_bytes: bytes) -> None:
        self._camera_view.show_frame(img_bytes, seconds=6)

    def _on_cam_stream(self, start: bool) -> None:
        if start:
            self.show_page("assistant")
        else:
            self._camera_view.hide()

    def _on_cam_frame(self, data: bytes) -> None:
        if not self._cam_stop.is_set():
            self._camera_view.show_frame(data)

    def start_camera_stream(self) -> None:
        self._cam_stop.clear()
        self._cam_stream_sig.emit(True)
        t = threading.Thread(target=self._cam_loop, daemon=True, name="cam-stream")
        t.start()

    def _cam_loop(self) -> None:
        try:
            import cv2
            # Reuse camera index detected by screen_processor (cached in api_keys.json)
            cam_idx = 0
            try:
                import json as _j
                cfg = _j.loads((CONFIG_DIR / "api_keys.json").read_text(encoding="utf-8"))
                cam_idx = int(cfg.get("camera_index", 0))
            except Exception:
                pass
            try:
                backend = cv2.CAP_DSHOW if _OS == "Windows" else cv2.CAP_ANY
            except AttributeError:
                backend = 0
            cap = cv2.VideoCapture(cam_idx, backend)
            if not cap.isOpened():
                cap = cv2.VideoCapture(0)
            if not cap.isOpened():
                return
            # warm-up frames
            for _ in range(5):
                cap.read()
            while not self._cam_stop.wait(0.033) and cap.isOpened():
                ret, frame = cap.read()
                if ret and frame is not None:
                    _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 65])
                    self._cam_frame_sig.emit(buf.tobytes())
            cap.release()
        except Exception as e:
            print(f"[Camera] Stream error: {e}")
        finally:
            self._cam_stream_sig.emit(False)

    def stop_camera_stream(self) -> None:
        self._cam_stop.set()

    # --- Video in the HUD area ---------------------------------------------
    #
    # Everything below runs on the Qt thread. Plugins and the assistant reach it
    # through the signals above, the same way every other panel is driven, so a
    # background thread never touches a widget.
    def _on_video_open(self, source: str, title: str, muted: bool,
                       audio_source: str = "") -> None:
        try:
            if not HAVE_VIDEO or not getattr(self, "_video_player", None):
                self.write_log("SYS: Embedded video playback is not available.")
                return
            self._cam_stop.set()
            if getattr(self, "_video_title", None):
                self._video_title.setText(f"▶  {(title or 'VIDEO')[:44].upper()}")
            self._video_split = bool(audio_source)
            self._set_video_muted(bool(muted))

            url = (QUrl.fromLocalFile(source) if Path(source).exists()
                   else QUrl(source))
            if getattr(self, "_video_player", None):
                self._video_player.setSource(url)
            if self._video_split and getattr(self, "_video_sound", None):
                self._video_sound.setSource(QUrl(audio_source))
            stack = getattr(self, "_hud_cam_stack", None)
            if stack and stack.count() > 2:
                stack.setCurrentIndex(2)
            self._video_on = True
            self._sync_mic_for_video()
            if getattr(self, "_video_player", None):
                self._video_player.play()
            if self._video_split and getattr(self, "_video_sound", None):
                self._video_sound.play()
                if getattr(self, "_video_sync", None):
                    self._video_sync.start()
        except Exception as e:
            self.write_log(f"SYS: Video error: {e}")

    def _fit_video(self, *_a) -> None:
        """Size the picture to the panel, keeping its shape."""
        item = getattr(self, '_video_item', None)
        widget = getattr(self, '_video_widget', None)
        scene = getattr(self, '_video_scene', None)
        if not (item and widget and scene):
            return
        try:
            native = item.nativeSize()
            if native.isEmpty():
                return
            view = widget.viewport().size()
            scale = min(view.width() / max(1.0, native.width()),
                        view.height() / max(1.0, native.height()))
            w, h = native.width() * scale, native.height() * scale
            item.setSize(QSizeF(w, h))
            scene.setSceneRect(0, 0, w, h)
            widget.centerOn(item)
        except Exception:
            pass

    def _on_video_close(self) -> None:
        try:
            if getattr(self, "_video_sync", None):
                self._video_sync.stop()
            for p in (getattr(self, "_video_player", None), getattr(self, "_video_sound", None)):
                if p:
                    p.stop()
                    p.setSource(QUrl())
            self._video_split = False
            self._video_on = False
            stack = getattr(self, "_hud_cam_stack", None)
            if stack and stack.count() > 0:
                stack.setCurrentIndex(0)
            self._sync_mic_for_video()      # gives the microphone back
        except Exception:
            pass

    def _set_video_muted(self, muted: bool) -> None:
        """Silence whichever output is carrying the sound for this video."""
        muted = bool(muted)
        try:
            audio = getattr(self, "_video_audio", None)
            if audio:
                audio.setMuted(muted)
            sound_out = getattr(self, "_video_sound_out", None)
            if sound_out:
                sound_out.setMuted(muted)
        except Exception:
            pass
        self._sync_video_mute_btn()
        self._sync_mic_for_video()

    def _on_video_mute(self, muted: bool) -> None:
        self._set_video_muted(muted)

    def _sync_mic_for_video(self) -> None:
        try:
            video_on = getattr(self, "_video_on", False)
            sound_out = getattr(self, "_video_sound_out", None)
            sound_on = bool(video_on and sound_out and not sound_out.isMuted())
            if sound_on and not getattr(self, "_muted", False):
                self._video_auto_muted = True
                self._set_muted(True, "The video's sound is on — silence it, close "
                                      "it, or press F4 to talk. Typing still works.")
            elif not sound_on and getattr(self, "_video_auto_muted", False):
                self._video_auto_muted = False
                self._set_muted(False, "The video is quiet again.")
        except Exception:
            pass

    def _sync_video_sound(self) -> None:
        try:
            if not (getattr(self, "_video_split", False) and getattr(self, "_video_sound", None) and getattr(self, "_video_player", None)):
                return
            if QMediaPlayer is not None and self._video_player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
                return
            drift = self._video_sound.position() - self._video_player.position()
            if abs(drift) > 300:
                self._video_sound.setPosition(self._video_player.position())
        except Exception:
            pass

    def _sync_video_mute_btn(self) -> None:
        btn = getattr(self, "_video_mute_btn", None)
        if not btn:
            return
        out = getattr(self, "_video_sound_out", None) if getattr(self, "_video_split", False) else getattr(self, "_video_audio", None)
        muted = bool(out and out.isMuted())
        btn.setText("🔇  SOUND OFF" if muted else "🔊  SOUND ON")

    def _toggle_video_mute(self) -> None:
        out = getattr(self, "_video_sound_out", None) if getattr(self, "_video_split", False) else getattr(self, "_video_audio", None)
        if out:
            try:
                self._set_video_muted(not out.isMuted())
            except Exception:
                pass

    def _on_video_error(self, *_a) -> None:
        err = ""
        try:
            player = getattr(self, "_video_player", None)
            if player:
                err = player.errorString()
        except Exception:
            pass
        self.write_log(f"SYS: The video could not be played{(' — ' + err) if err else ''}.")
        self._on_video_close()

    def stop_video(self) -> None:
        self._video_close_sig.emit()

    def video_is_playing(self) -> bool:
        return bool(self._video_on)

    def write_log(self, text: str) -> None:
        if hasattr(self, "_log_sig"):
            self._log_sig.emit(str(text))
        elif hasattr(self, "_log") and hasattr(self._log, "append_log"):
            self._log.append_log(str(text))

    # ------------------------------------------------------------------
    # Icon generation — arc-reactor style, rendered with Pillow
    # ------------------------------------------------------------------

    @staticmethod
    def _get_desktop_dir() -> Path:
        """
        Resolve the user's REAL desktop directory instead of assuming
        ~/Desktop, which breaks when:
          • OneDrive "Known Folder Move" relocates the desktop
            (C:/Users/x/OneDrive/Desktop) — very common on Win 10/11;
          • the XDG desktop is localized on Linux (~/Masaüstü,
            ~/Schreibtisch, ~/Bureau, …).
        Falls back to ~/Desktop only as a last resort.
        """
        home = Path.home()
        _os = platform.system()

        if _os == "Windows":
            # ── 1) SHGetKnownFolderPath(FOLDERID_Desktop) — the canonical
            #       answer; follows OneDrive redirection. No dependencies. ──
            try:
                import ctypes
                from ctypes import wintypes

                class _GUID(ctypes.Structure):
                    _fields_ = [("Data1", wintypes.DWORD),
                                ("Data2", wintypes.WORD),
                                ("Data3", wintypes.WORD),
                                ("Data4", ctypes.c_ubyte * 8)]

                # FOLDERID_Desktop {B4BFCC3A-DB2C-424C-B029-7FE99A87C641}
                fid = _GUID(0xB4BFCC3A, 0xDB2C, 0x424C,
                            (ctypes.c_ubyte * 8)(0xB0, 0x29, 0x7F, 0xE9,
                                                 0x9A, 0x87, 0xC6, 0x41))
                buf = ctypes.c_wchar_p()
                if ctypes.windll.shell32.SHGetKnownFolderPath(
                        ctypes.byref(fid), 0, None, ctypes.byref(buf)) == 0:
                    p = Path(buf.value)
                    ctypes.windll.ole32.CoTaskMemFree(buf)
                    if p.is_dir():
                        return p
            except Exception:
                pass

            # ── 2) Registry: User Shell Folders (may contain %VARS%) ──────
            try:
                import winreg
                with winreg.OpenKey(
                        winreg.HKEY_CURRENT_USER,
                        r"Software\Microsoft\Windows\CurrentVersion"
                        r"\Explorer\User Shell Folders") as key:
                    val, _t = winreg.QueryValueEx(key, "Desktop")
                p = Path(os.path.expandvars(val))
                if p.is_dir():
                    return p
            except Exception:
                pass

        elif _os == "Linux":
            # ── xdg-user-dir honours localized names (~/Masaüstü, …) ──────
            try:
                out = subprocess.run(["xdg-user-dir", "DESKTOP"],
                                     capture_output=True, text=True, timeout=5)
                p = Path(out.stdout.strip())
                if out.stdout.strip() and p != home and p.is_dir():
                    return p
            except Exception:
                pass
            try:
                cfg = home / ".config" / "user-dirs.dirs"
                for line in cfg.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if line.startswith("XDG_DESKTOP_DIR"):
                        val = line.split("=", 1)[1].strip().strip('"')
                        p = Path(val.replace("$HOME", str(home)))
                        if p != home and p.is_dir():
                            return p
            except Exception:
                pass

        # macOS: ~/Desktop is always the real path (localization is
        # display-only). Everything else lands here as a last resort.
        return home / "Desktop"

    def _create_desktop_shortcut(self):
        """
        Create a desktop shortcut on Windows / macOS / Linux.
        Never opens a terminal, console, or PowerShell window on any platform.
        """
        import stat as _stat
        script  = Path(__file__).resolve().parent / "main.py"
        python  = Path(sys.executable)
        desktop = self._get_desktop_dir()
        ico_path = Path(__file__).resolve().parent / "config" / "jarvis.ico"

        try:
            _os = platform.system()

            # ── Windows ───────────────────────────────────────────────────────
            if _os == "Windows":
                from core.windows_startup import make_shortcut
                make_shortcut(desktop / "JARVIS 2.0.lnk")
                (desktop / "J.A.R.V.I.S.lnk").unlink(missing_ok=True)  # from an earlier version

            # ── macOS — proper .app bundle (no Terminal window) ───────────────
            elif _os == "Darwin":
                app     = desktop / "JARVIS 2.0.app"
                legacy_app = desktop / "J.A.R.V.I.S.app"
                if legacy_app.exists():
                    try: import shutil; shutil.rmtree(legacy_app)
                    except Exception: pass
                mac_dir = app / "Contents" / "MacOS"
                res_dir = app / "Contents" / "Resources"
                mac_dir.mkdir(parents=True, exist_ok=True)
                res_dir.mkdir(exist_ok=True)

                # Launcher executable (bash — runs as background process,
                # macOS does NOT open Terminal for executables inside .app bundles)
                launcher = mac_dir / "JARVIS 2.0"
                launcher.write_text(
                    "#!/usr/bin/env bash\n"
                    f'cd "{script.parent}"\n'
                    f'exec "{python}" "{script}"\n'
                )
                launcher.chmod(launcher.stat().st_mode
                               | _stat.S_IEXEC | _stat.S_IXGRP | _stat.S_IXOTH)

                # Minimal Info.plist (required for .app recognition)
                (app / "Contents" / "Info.plist").write_text(
                    '<?xml version="1.0" encoding="UTF-8"?>\n'
                    '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
                    '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                    '<plist version="1.0"><dict>\n'
                    '  <key>CFBundleExecutable</key><string>JARVIS 2.0</string>\n'
                    '  <key>CFBundleIdentifier</key>'
                    '<string>com.assistantworker.assistant</string>\n'
                    '  <key>CFBundleName</key><string>JARVIS 2.0</string>\n'
                    '  <key>CFBundlePackageType</key><string>APPL</string>\n'
                    '  <key>CFBundleVersion</key><string>1.0</string>\n'
                    '</dict></plist>\n'
                )

                # Optional: copy icon as .icns (skip silently if Pillow is missing)
                try:
                    import PIL.Image
                    icns = res_dir / "AppIcon.icns"
                    PIL.Image.open(ico_path).save(icns, format="ICNS")
                    # Inject icon reference into plist
                    plist = app / "Contents" / "Info.plist"
                    txt = plist.read_text()
                    plist.write_text(
                        txt.replace(
                            '</dict></plist>',
                            '  <key>CFBundleIconFile</key>'
                            '<string>AppIcon</string>\n</dict></plist>\n',
                        )
                    )
                except Exception:
                    pass  # icon is optional

            # ── Linux — .desktop file (Terminal=false, no console) ────────────
            else:
                # Export .ico → .png for better desktop integration
                png_path = ico_path.with_suffix(".png")
                if not png_path.exists() and ico_path.exists():
                    try:
                        import PIL.Image
                        PIL.Image.open(ico_path).resize(
                            (256, 256), PIL.Image.LANCZOS
                        ).save(png_path, format="PNG")
                    except Exception:
                        png_path = ico_path  # fallback to .ico

                icon_line = f"Icon={png_path}\n" if png_path.exists() else ""
                (desktop / "J.A.R.V.I.S.desktop").unlink(missing_ok=True)  # from an earlier version
                desk = desktop / "JARVIS 2.0.desktop"
                desk.write_text(
                    "[Desktop Entry]\n"
                    "Name=JARVIS 2.0\n"
                    f"Exec={python} {script}\n"
                    f"Path={script.parent}\n"
                    "Type=Application\n"
                    "Terminal=false\n"
                    "Categories=Utility;\n"
                    + icon_line
                )
                desk.chmod(desk.stat().st_mode | 0o755)

            self._log.add(NOTE, "There is a shortcut on your desktop now.")
        except Exception as e:
            self._log.add(PROBLEM, f"The shortcut could not be made. {e}")

    def _toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        narrow = self.width() < 1060
        if narrow != self._narrow:  # only on crossing, so a fold the user chose stays
            self._narrow = narrow
            self._sidebar.set_folded(narrow, animate=False)
        self._fit_video()

    def _update_metrics(self):
        snap = _metrics.snapshot()

        # CPU
        cpu = snap["cpu"]
        self._bar_cpu.set_value(cpu, f"{cpu:.0f}%")

        # MEM
        mem = snap["mem"]
        self._bar_mem.set_value(mem, f"{mem:.0f}%")

        # NET
        net = snap["net"]
        if net < 1.0:
            net_str = f"{net*1024:.0f}KB/s"
        else:
            net_str = f"{net:.1f}MB/s"
        net_pct = min(100, net * 10)  # 10 MB/s = %100
        self._bar_net.set_value(net_pct, net_str)

        # GPU
        gpu = snap["gpu"]
        if gpu >= 0:
            self._bar_gpu.set_value(gpu, f"{gpu:.0f}%")
        else:
            self._bar_gpu.set_value(0, "N/A")

        # TMP
        tmp = snap["tmp"]
        if tmp >= 0:
            tmp_pct = min(100, (tmp / 100) * 100)
            self._bar_tmp.set_value(tmp_pct, f"{tmp:.0f}°C")
        else:
            self._bar_tmp.set_value(0, "N/A")

        try:
            boot_t  = psutil.boot_time()
            elapsed = time.time() - boot_t
            h = int(elapsed // 3600)
            m = int((elapsed % 3600) // 60)
            self._uptime_lbl.setText(f"UP  {h:02d}:{m:02d}")
        except Exception:
            self._uptime_lbl.setText("UP  --:--")

        try:
            proc_count = len(psutil.pids())
            self._proc_lbl.setText(f"PROC  {proc_count}")
        except Exception:
            self._proc_lbl.setText("PROC  --")


    def _build_header(self):
        from widgets.window_header import build_header
        return build_header(self)

    def _tick_mic_meter(self):
        for orb in self._orbs():
            orb.set_audio_level(self._current_mic_level)
        if hasattr(self, "_mic_level_bar") and self._mic_level_bar:
            pct = int(self._current_mic_level * 100)
            if pct != self._displayed_mic_pct:
                self._displayed_mic_pct = pct
                self._mic_level_bar.setValue(pct)
                if hasattr(self, "_mic_level_pct") and self._mic_level_pct:
                    self._mic_level_pct.setText(f"{pct}%")

    def _build_left_panel(self) -> QWidget:
        w = QWidget()
        w.setFixedWidth(_LEFT_W)
        w.setStyleSheet(f"background: {C.DARK}; border-right: 1px solid {C.BORDER};")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 10, 8, 10)
        lay.setSpacing(6)

        hdr = QLabel("◈ SYS MONITOR")
        hdr.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
        hdr.setStyleSheet(f"color: {C.PRI}; background: transparent; "
                          f"border-bottom: 1px solid {C.BORDER}; padding-bottom: 4px;")
        lay.addWidget(hdr)
        lay.addSpacing(2)

        self._bar_cpu = MetricBar("CPU", C.PRI)
        self._bar_mem = MetricBar("MEM", C.ACC2)
        self._bar_net = MetricBar("NET", C.GREEN)
        self._bar_gpu = MetricBar("GPU", C.ACC)
        self._bar_tmp = MetricBar("TMP", "#ff6688")

        for bar in [self._bar_cpu, self._bar_mem, self._bar_net,
                    self._bar_gpu, self._bar_tmp]:
            lay.addWidget(bar)

        lay.addSpacing(4)

        info_panel = QWidget()
        info_panel.setStyleSheet(
            f"background: {C.PANEL2}; border: 1px solid {C.BORDER}; border-radius: 4px;"
        )
        ip_lay = QVBoxLayout(info_panel)
        ip_lay.setContentsMargins(6, 5, 6, 5)
        ip_lay.setSpacing(3)

        self._uptime_lbl = QLabel("UP  --:--")
        self._uptime_lbl.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        self._uptime_lbl.setStyleSheet(f"color: {C.GREEN}; background: transparent; border: none;")
        ip_lay.addWidget(self._uptime_lbl)

        self._proc_lbl = QLabel("PROC  --")
        self._proc_lbl.setFont(QFont("Segoe UI", 8))
        self._proc_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent; border: none;")
        ip_lay.addWidget(self._proc_lbl)

        os_name = {"Windows": "WIN", "Darwin": "macOS", "Linux": "LINUX"}.get(_OS, _OS.upper())
        os_lbl = QLabel(f"OS  {os_name}")
        os_lbl.setFont(QFont("Segoe UI", 8))
        os_lbl.setStyleSheet(f"color: {C.ACC2}; background: transparent; border: none;")
        ip_lay.addWidget(os_lbl)

        lay.addWidget(info_panel)
        lay.addSpacing(4)

        lay.addStretch()

        for txt, col in [
            ("AI CORE\nACTIVE",  C.GREEN),
            ("SEC\nCLEARED",     C.PRI),
            ("PROTOCOL\n" + APP_PROTOCOL,   C.TEXT_DIM),
        ]:
            lbl = QLabel(txt)
            lbl.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setStyleSheet(
                f"color: {col}; background: {C.PANEL2};"
                f"border: 1px solid {C.BORDER_A}; border-radius: 3px; padding: 4px;"
            )
            lay.addWidget(lbl)

        return w
    def _build_voice_panel(self):
        from widgets.voice_panel import build_voice_panel
        return build_voice_panel(self)

    def _build_right_panel(self) -> QWidget:
        """Backward compatibility shim."""
        return self._build_voice_panel()

    def _build_composer(self) -> QWidget:
        """Type, talk, share the screen, attach a file, send."""
        controls = self._agent_controls
        self._composer = Composer(self._assistant_name)
        self._input = self._input_field = self._composer.edit
        self._send_btn = self._composer.send
        self._composer.sent.connect(self._send)
        self._input.file_given.connect(self._on_file_selected)
        self._mic_btn = IconButton("mic", "", self._toggle_mute)
        for control in (self._mic_btn, controls.chip, controls.live):
            self._composer.add(control)
        self._attach_btn = IconButton("attach", "Open a file for the assistant", self._browse_file)
        self._float_btn = IconButton("float", "Float above other apps", controls.show_floating)
        for control in (self._attach_btn, self._float_btn):
            control.quiet = True
            self._composer.add(control, at_end=True)
        return self._composer

    def _take_idea(self, words: str, whole: bool):
        """An idea from the home screen: ask it, or start the sentence for the user."""
        self._input.setText(i18n.translate(words))
        if whole:
            self._send()
        else:
            self._input.setFocus()

    def _words_arrived(self):
        if not self._stage.docked() and self._log.messages():
            self._stage.dock()

    def _toggle_voice_panel(self):
        opening = self._voice_panel.isHidden() or self._place != "assistant"
        if opening:
            self.show_page("assistant")
        self._voice_panel.setVisible(opening)
        self._voice_btn.show_as(kind="on" if opening else "quiet")
        if opening:
            self._splitter.setSizes([max(1, self._splitter.width() - 300), 300])

    # ── A file dragged onto the window ───────────────────────────────────────

    def dragEnterEvent(self, event):
        if dropped_file(event.mimeData()) or event.mimeData().hasText():
            event.acceptProposedAction()
            self._composer.invite(bool(dropped_file(event.mimeData())))

    def dragLeaveEvent(self, _event):
        self._composer.invite(False)

    def dropEvent(self, event):
        self._composer.invite(False)
        path = dropped_file(event.mimeData())
        if path:
            self._on_file_selected(path)
        elif event.mimeData().hasText():
            self._input.insertPlainText(event.mimeData().text())
        event.acceptProposedAction()

    def _browse_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open a file for the assistant", str(Path.home()))
        if path:
            self._on_file_selected(path)

    def _on_talk_clicked(self):
        """Talk, or stop what the voice is doing."""
        from memory.config_manager import get_push_to_talk_enabled
        state = self._assistant_state
        if self._mode in ("CONNECTING", "RECONNECTING"):
            return
        if state in _AT_WORK:
            self._agent_controls.stop()
        elif self._muted:
            self._set_muted(False)
        elif get_push_to_talk_enabled():
            self._ptt_hold(state != "LISTENING")
        elif self._wake_state()["enabled"]:
            self._tap_wake_manual()  # asleep: wake up; awake: back to sleep
        elif state == "LISTENING":
            self._set_muted(True)
        else:
            self._apply_state("LISTENING")

    def _on_test_voice_clicked(self):
        """Read a sentence aloud with the Edge voice closest to the chosen Gemini voice."""
        from memory.config_manager import get_tts_speed, get_tts_volume, get_voice
        voice = {"Charon": "en-US-GuyNeural", "Puck": "en-US-ChristopherNeural", "Kore": "en-US-JennyNeural",
                 "Fenrir": "en-US-EricNeural", "Aoede": "en-US-AriaNeural"}.get(get_voice(), "en-US-GuyNeural")
        rate, volume = round((get_tts_speed() - 1) * 100), get_tts_volume() - 100
        name = _saved_user_name()
        words = f"Hello{', ' + name if name else ''}. This is {self._assistant_name}."
        if languages.resolved(languages.SPEAK) == "ml":  # only a Malayalam voice can read Malayalam
            voice = languages.EDGE_VOICES["ml"][voice not in ("en-US-JennyNeural", "en-US-AriaNeural")]
            words = f"നമസ്കാരം{', ' + name if name else ''}. ഞാൻ {self._assistant_name}."
        self._test_voice_btn.setEnabled(False)
        self._apply_state("SPEAKING")

        def speak():
            try:
                from core.tts import EdgeTTSEngine
                EdgeTTSEngine(voice=voice, rate=f"{rate:+d}%", volume=f"{volume:+d}%").speak(words)
                self._sample_sig.emit(True)
            except Exception as error:
                print(f"[Voice] Sample failed: {error}")
                self._sample_sig.emit(False)
        threading.Thread(target=speak, daemon=True).start()

    def _on_sample_over(self, played: bool):
        self._test_voice_btn.setEnabled(True)
        if self._assistant_state == "SPEAKING":
            self._apply_state(self._resting_state)
        if not played:
            self._log.add(PROBLEM, "The sample could not be played. It needs an internet connection and a speaker.")

    def _on_voice_combo_changed(self, voice_name: str):
        """Persist selected voice and trigger session rebuild if connected."""
        if not voice_name:
            return
        try:
            from memory.config_manager import save_voice
            save_voice(voice_name)
        except Exception as e:
            print(f"[VoicePanel] Failed to save voice: {e}")
        self._log.append_log(f"SYS: Voice set to {voice_name}")
        if self.on_voice_change:
            self.on_voice_change()

    def _on_vol_changed(self, val: int):
        if hasattr(self, "_vol_lbl"):
            self._vol_lbl.setText(f"Volume: {val}%")
        try:
            from memory.config_manager import save_tts_volume
            save_tts_volume(val)
        except Exception:
            pass
        if self.on_volume_change:
            try:
                self.on_volume_change(val)
            except Exception:
                pass

    def _on_speed_changed(self, text: str):
        """Preview speed combo changed (e.g. '0.8x', '1.0x', '1.2x', '1.5x').
        This speed applies to the EdgeTTS test voice preview only.
        The Gemini Live production voice speed is fixed by Google's API.
        """
        spd_val = 1.0
        if "0.8" in text:
            spd_val = 0.8
        elif "1.2" in text:
            spd_val = 1.2
        elif "1.5" in text:
            spd_val = 1.5
        try:
            from memory.config_manager import save_tts_speed
            save_tts_speed(spd_val)
        except Exception:
            pass
        self._log.append_log(f"SYS: Speech rate set to {spd_val:.1f}x")

    def _apply_transcript(self, text: str):
        """Thread-safe slot: update live transcription display in voice panel."""
        if hasattr(self, "_transcript_area") and self._transcript_area:
            self._transcript_area.append(text)
            sb = self._transcript_area.verticalScrollBar()
            if sb:
                sb.setValue(sb.maximum())

    def _show_caption(self, speaker: str, words: str):
        """Words appear in the conversation and on the live bar while they are being spoken."""
        who = YOU if speaker == "you" else ASSISTANT
        self._log.set_live(who, words)
        self._agent_controls.floating.caption(speaker, words)
        self._tell_phone("caption", speaker=_ON_PHONE[who], text=words)

    def _show_final_words(self, who: int, words: str):
        if who in (YOU, ASSISTANT):
            self._agent_controls.floating.caption("you" if who == YOU else "assistant", words)
        self._tell_phone("log", speaker=_ON_PHONE[who], text=words)

    def _apply_mode(self, mode: object):
        """Where the voice comes from, and whether the cloud can be reached."""
        if isinstance(mode, bool):
            mode = "CLOUD" if mode else "OFFLINE"
        self._mode = str(mode or "CLOUD").upper().strip()
        from core.providers.bridge import uses_other_provider
        elsewhere = uses_other_provider()
        words, more, place = {
            "CONNECTING": ("Connecting to Gemini", "Connecting to Gemini Live", "Connecting to Gemini Live"),
            "RECONNECTING": ("The connection was lost. Reconnecting.", "Reconnecting to cloud services",
                             "Reconnecting to cloud services"),
            "OFFLINE": ("Offline voice. Your speech is recognised on this PC, and only the text goes to your AI "
                        "provider.", "Your voice stays on this PC", "Speech on this PC") if elsewhere else
                       ("Offline voice. Your speech is recognised on this PC, and nothing is sent.",
                        "Offline mode active. Simple commands work without the internet.", "Offline Mode"),
        }.get(self._mode, ("Cloud voice. Gemini hears you and answers.", "Cloud voice active", "Cloud Mode"))
        self._voice_indicator_dot.setText(words)
        self._voice_indicator_dot.setToolTip(more)
        self._tray.setToolTip(f"{self._assistant_name}: {place}")
        self._show_provider()
        if self._mode in ("CONNECTING", "RECONNECTING"):
            self._apply_state(self._assistant_state)  # says so instead of "Thinking"

    def _show_provider(self):
        """Who answers, in the header. Another one starts without the last one's trouble."""
        from core.providers import describe
        name, more = describe(_read_full_config())
        if (name, more) != getattr(self, "_provider_shown", None):  # the button's own words get translated
            self._provider_shown = (name, more)
            self._provider_problem = ""
            self._provider_btn.setText(name)
            self._provider_btn.setToolTip(more)
            self._provider_btn.setAccessibleName(f"AI provider: {name}. Change")
            self._provider_btn.updateGeometry()
        self._show_connection()

    def _show_provider_problem(self, words: str):
        self._provider_problem = words
        self._show_connection()

    def _show_connection(self):
        """Says something beside the name only when whoever should answer cannot."""
        from core.providers.bridge import uses_other_provider
        offline = getattr(self, "_mode", "") == "OFFLINE" and not uses_other_provider()
        words, more = (("Not answering", self._provider_problem) if self._provider_problem else
                       ("Offline", "Gemini cannot be reached or is switched off. Simple commands still work."))
        self._connection_lbl.setText(words)
        self._connection_lbl.setToolTip(more)
        self._connection_lbl.setVisible(bool(self._provider_problem) or offline)
        self._header.make_room()

    def _open_provider(self):
        from widgets.ai_provider_dialog import open_ai_provider_dialog
        if open_ai_provider_dialog(self, getattr(self, "on_ai_provider_changed", None)):
            self._show_provider()

    def set_audio_level(self, level: float) -> None:
        try:
            level = float(level)
        except (TypeError, ValueError):
            return
        if math.isfinite(level):
            # Sound arrives on the audio threads; the signal hops to the Qt thread.
            self._audio_sig.emit(max(0.0, min(1.0, level)))

    def _receive_audio(self, level):
        self._current_mic_level = level
        self._tick_mic_meter()

    def _orbs(self):
        controls = getattr(self, "_agent_controls", None)
        return (self._voice_orb, controls.floating.orb) if controls else (self._voice_orb,)

    def _warm_wake_state(self) -> None:
        """Work out the wake-word state off the UI thread, once.

        It used to be resolved when the drawer opened, and that made opening the
        drawer take two seconds the first time — measured at 2.10s, all of it
        `import openwakeword` dragging in onnxruntime behind it. The button
        count had nothing to do with it; the Qt thread was simply waiting on an
        import. Afterwards the same check costs about a millisecond, so it only
        ever needed to happen somewhere other than in front of the user.
        """
        def work():
            try:
                self._wake_state()
            except Exception:
                pass
            try:
                self._wake_btns_sig.emit()
            except Exception:
                pass
        threading.Thread(target=work, daemon=True, name="wake-state-warm").start()

    # ── Settings ─────────────────────────────────────────────────────────────

    def _toggle_settings(self):
        if self._settings is not None:
            self._settings.dismiss()
            return
        from widgets.settings_panel import SettingsPanel
        self._settings = SettingsPanel(self)
        self._settings.closed.connect(self._settings_closed)
        self._drawer_btn.show_as(kind="on")
        self._settings.open()

    def _settings_closed(self):
        self._settings = None
        self._drawer_btn.show_as(kind="quiet")

    def _refresh_settings(self):
        if self._settings is not None:
            self._settings.refresh()

    def _build_input_row(self) -> QHBoxLayout:
        row = QHBoxLayout(); row.setSpacing(5)
        self._input = QLineEdit()
        self._input.setPlaceholderText("Type a command or question…")
        self._input.setFont(QFont("Segoe UI", 9))
        self._input.setFixedHeight(30)
        self._input.setStyleSheet(f"""
            QLineEdit {{
                background: #000d14; color: {C.WHITE};
                border: 1px solid {C.BORDER}; border-radius: 3px; padding: 3px 7px;
            }}
            QLineEdit:focus {{ border: 1px solid {C.PRI}; }}
        """)
        self._input.returnPressed.connect(self._send)
        row.addWidget(self._input)

        send = QPushButton("▸")
        send.setFixedSize(30, 30)
        send.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        send.setCursor(Qt.CursorShape.PointingHandCursor)
        send.setStyleSheet(f"""
            QPushButton {{
                background: {C.PANEL}; color: {C.PRI};
                border: 1px solid {C.PRI_DIM}; border-radius: 3px;
            }}
            QPushButton:hover {{ background: {C.PRI_GHO}; border: 1px solid {C.PRI}; }}
        """)
        send.clicked.connect(self._send)
        row.addWidget(send)
        return row

    def _show_content(self, title: str, text: str):
        """Slot, on the Qt thread: a search result, the news or a briefing."""
        self.show_page("assistant")
        self._content_display.setPlainText(text)
        self._show_card(title)

    def _show_card(self, title: str):
        self._content_title_lbl.setText(title)
        self._content_ts_lbl.setText(time.strftime("%H:%M"))
        self._content_display.moveCursor(self._content_display.textCursor().MoveOperation.Start)
        self._stage.dock()
        self._content_panel.show()

    # ── document review ──────────────────────────────────────────────────────
    # Rendered as rich text into the content panel that already exists, rather
    # than into a panel of its own. A review is read, not clicked, so QTextEdit
    # gives scrolling, selection and copy for nothing, and the HUD gains no
    # widget it has to lay out. Severity decides colour and order here because
    # that is presentation; the plugin supplies no styling and knows no palette,
    # which is also what lets a re-theme repaint a review correctly.

    # Severity is marked by a symbol and a colour, not by a word. The findings
    # themselves are in the user's language, and "[SERIOUS]" sitting inside a
    # Turkish sentence is the kind of seam this project tries not to have —
    # while translating the tag would mean a table per language, which is worse.
    # A shape carries it in every language, and shape plus colour still reads
    # for someone who cannot separate red from amber. What the marks mean
    # arrives the way everything else does: Assistant Worker says it out loud.
    _REVIEW_MARKS = {"serious": ("RED", "▲"), "caution": ("ACC2", "●"), "note": ("PRI_DIM", "·")}

    @staticmethod
    def _esc(s) -> str:
        return (str(s or "").replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;").replace("\n", "<br>"))

    def _show_review(self, title: str, summary: str, findings, unclear=None):
        """Slot, on the Qt thread: a document review, laid out in the content card."""
        self.show_page("assistant")
        e = self._esc
        parts = [f'<div style="color:{C.TEXT};">']
        if summary:
            parts.append(f'<div style="color:{C.WHITE}; margin-bottom:10px;">{e(summary)}</div>')
        for f in (findings or []):
            key, mark = self._REVIEW_MARKS.get(f.get("severity"), ("PRI_DIM", "·"))
            parts.append(
                f'<div style="margin-bottom:11px;">'
                f'<span style="color:{getattr(C, key)}; font-weight:600;">{mark}</span> '
                f'<span style="color:{C.WHITE}; font-weight:600;">{e(f.get("heading"))}</span>')
            if f.get("detail"):
                parts.append(f'<div style="margin-left:16px;">{e(f["detail"])}</div>')
            if f.get("quote"):  # the document's own words, never to be mistaken for the explanation
                parts.append(f'<div style="margin-left:16px; color:{C.TEXT_DIM};">&ldquo;{e(f["quote"])}&rdquo;</div>')
            if f.get("suggestion"):
                parts.append(f'<div style="margin-left:16px; color:{C.PRI};">{e(f["suggestion"])}</div>')
            parts.append('</div>')
        if unclear:
            parts.append(f'<div style="margin-top:6px; color:{C.TEXT_MED};">The document does not settle:</div>')
            parts += [f'<div style="margin-left:16px; color:{C.TEXT_MED};">{e(u)}</div>' for u in unclear]
        parts.append('</div>')
        self._content_display.setHtml("".join(parts))
        self._show_card((title or "Document")[:48])

    # ── quiz panel ───────────────────────────────────────────────────────────
    # An interactive twin of the content panel. The plugin only ever hands over
    # questions; everything about asking, marking and reporting happens here,
    # and the finished result is pushed back into the conversation the same way
    # a dropped file is — as a message Assistant Worker reads and responds to. That keeps
    # the tool call short (it returns the moment the board is up) and leaves the
    # talking to the assistant, in the user's own language.

    def _show_quiz(self, topic: str, questions, grader=None):
        """Slot, on the Qt thread: puts a fresh quiz on the board."""
        self.show_page("assistant")
        if not questions:
            return
        self._quiz = {
            "topic": topic or "",
            "questions": list(questions),
            "grader": grader,
            "i": 0,
            "results": [],
            "answered": False,
        }
        self._quiz_title_lbl.setText((topic or "Quiz")[:60])
        self._stage.dock()
        self._quiz_panel.show()
        self._quiz_render()

    def _hide_quiz(self):
        self._quiz = None
        self._quiz_panel.hide()

    def _quiz_clear_answers(self):
        while self._quiz_answers_lay.count():
            item = self._quiz_answers_lay.takeAt(0)
            child = item.widget()
            if child is not None:
                child.setParent(None)
                child.deleteLater()

    def _quiz_render(self):
        q = self._quiz["questions"][self._quiz["i"]]
        n, total = self._quiz["i"] + 1, len(self._quiz["questions"])
        self._quiz_count_lbl.setText(f"Question {n} of {total}")
        self._quiz_q_lbl.setText(q.get("question", ""))
        self._quiz_note_lbl.hide()
        self._quiz_next_btn.hide()
        self._quiz["answered"] = False
        self._quiz_clear_answers()

        opts = q.get("options") or []
        for text in opts:
            answer = push(text.replace("&", "&&"), lambda t=text: self._quiz_submit(t))
            answer.setStyleSheet("text-align: left;")
            self._quiz_answers_lay.addWidget(answer)
        if not opts:
            line = QWidget()
            h = QHBoxLayout(line)
            h.setContentsMargins(0, 0, 0, 0)
            field = QLineEdit()
            field.setPlaceholderText("Your answer")
            field.setAccessibleName("Your answer")
            field.returnPressed.connect(lambda: self._quiz_submit(field.text()))
            h.addWidget(field, stretch=1)
            h.addWidget(push("Answer", lambda: self._quiz_submit(field.text()), "primary"))
            self._quiz_answers_lay.addWidget(line)
            field.setFocus()

    def _quiz_submit(self, given: str):
        if self._quiz is None or self._quiz["answered"]:
            return
        self._quiz["answered"] = True
        q = self._quiz["questions"][self._quiz["i"]]
        grader = self._quiz.get("grader")
        verdict = None
        if callable(grader):
            try:
                verdict = grader(q, given)
            except Exception:
                verdict = None
        self._quiz["results"].append({
            "question": q.get("question", ""),
            "type": q.get("type", ""),
            "given": str(given or "").strip(),
            "answer": q.get("answer", ""),
            "correct": verdict,
        })

        for i in range(self._quiz_answers_lay.count()):
            wdg = self._quiz_answers_lay.itemAt(i).widget()
            if wdg is not None:
                wdg.setEnabled(False)

        if verdict is True:
            mark, colour = "Correct", C.GREEN
        elif verdict is False:
            mark, colour = f"Not quite. The answer is {str(q.get('answer', '')).rstrip('.')}.", C.RED
        else:
            # Open answers and near-miss gap-fills are the assistant's to judge. Saying
            # so is honest; marking it wrong here would be a guess.
            mark, colour = "Noted. We go over this one together at the end.", C.ACC
        note = q.get("note") or ""
        self._quiz_note_lbl.setText(mark + (("\n" + note) if note else ""))
        self._quiz_note_lbl.setStyleSheet(f"color: {colour}; background: transparent;")
        self._quiz_note_lbl.show()

        last = self._quiz["i"] >= len(self._quiz["questions"]) - 1
        self._quiz_next_btn.setText("See the result" if last else "Next question")
        self._quiz_next_btn.show()
        self._quiz_next_btn.setFocus()

    def _quiz_next(self):
        if self._quiz is None:
            return
        if self._quiz["i"] >= len(self._quiz["questions"]) - 1:
            self._quiz_finish()
        else:
            self._quiz["i"] += 1
            self._quiz_render()

    def _quiz_finish(self):
        if self._quiz is None:
            return
        topic = self._quiz["topic"]
        results = self._quiz["results"]
        right = sum(1 for r in results if r["correct"] is True)
        unsure = sum(1 for r in results if r["correct"] is None)
        total = len(results)
        self._quiz_panel.hide()
        self._quiz = None

        self._log.add(NOTE, f"{topic or 'Quiz'}: {right} of {total} correct"
                            + (f", {unsure} still to be marked" if unsure else "") + ".")

        # Hand it back to Assistant Worker as a message, not as a tool return: the tool
        # call ended minutes ago. This is the same channel a dropped file uses.
        lines = [f"[QUIZ_DONE] topic={topic or 'general'} | "
                 f"auto-marked {right}/{total} correct"
                 + (f", {unsure} still need your marking" if unsure else "")]
        for i, r in enumerate(results, 1):
            state = ("correct" if r["correct"] is True
                     else "wrong" if r["correct"] is False else "NEEDS MARKING")
            lines.append(
                f"{i}. [{r['type']}] {r['question']} | they answered: "
                f"{r['given'] or '(blank)'} | expected: {r['answer']} | {state}")
        lines.append(
            "Mark every question flagged NEEDS MARKING yourself — accept an answer "
            "that means the same thing. Then tell them how they did in their own "
            "language: the score, what they got wrong and why, in a couple of "
            "sentences. Offer another round only if it fits. "
            "Remember something only if it would still matter next week — that they "
            "are working through a subject, or keep missing the same thing. A score "
            "from one session is not worth a memory, and a memory per quiz would "
            "bury the things that are.")
        msg = "\n".join(lines)
        if self.on_text_command:
            threading.Thread(target=self.on_text_command, args=(msg,), daemon=True).start()

    def _build_footer(self) -> QWidget:
        w = QWidget()
        w.setFixedHeight(22)
        w.setStyleSheet(f"background: {C.DARK}; border-top: 1px solid {C.BORDER};")
        lay = QHBoxLayout(w); lay.setContentsMargins(14, 0, 14, 0)

        def _fl(txt, color=C.TEXT_MED):
            l = QLabel(txt); l.setFont(QFont("Segoe UI", 7))
            l.setStyleSheet(f"color: {color}; background: transparent;")
            return l

        lay.addWidget(_fl("[F4] Mute  ·  [F11] Fullscreen"))
        lay.addStretch()
        lay.addWidget(_fl("By FatihMakes", C.PRI_DIM))
        return w

    def _on_file_selected(self, path: str):
        self._current_file = path
        file = Path(path)
        size = _fmt_size(file.stat().st_size)
        self.show_page("assistant")
        self._attachment.show_file(path)
        self._log.add(NOTE, i18n.tr("Opened {name}, {size}. Say what to do with it.", name=file.name, size=size))
        if self.on_text_command:
            msg = (
                f"[FILE_UPLOADED] path={path} | name={file.name} | "
                f"type={file.suffix.lstrip('.')} | size={size} | "
                f"Briefly tell the user you can see the file '{file.name}' "
                f"({size}) has been uploaded and ask what they'd like to do with it."
            )
            threading.Thread(target=self.on_text_command, args=(msg,), daemon=True).start()

    def _phone_connected(self):
        self._note_here("A phone is connected and can control the assistant.")
        if self._phone is not None:
            self._phone.show_connected()

    def _phone_ready(self, show):
        """Phones see the conversation so far, and from now on what happens here."""
        self._show_on_phone = show
        for who, words, live in self._log.messages():
            if who in (YOU, ASSISTANT):
                self._tell_phone("caption" if live else "log", speaker=_ON_PHONE[who], text=words)
        self._tell_phone("status", **self._status)
        self._tell_phone_task(self._agent_controls._task)
        self._open_remote()

    def _note_here(self, words):
        """About the phone, which knows it already."""
        show, self._show_on_phone = self._show_on_phone, None
        self._log.add(NOTE, words)
        self._show_on_phone = show

    def _tell_phone(self, kind, **about):
        if self._show_on_phone:
            self._show_on_phone(dict(type=kind, **about))

    def _tell_phone_task(self, task):
        self._tell_phone("task", **(task or dict(words="", step=0, total=0, paused=False)))

    def _file_from_phone(self, path):
        """It may be one of many holiday pictures, so the assistant waits for a word about it."""
        self._current_file = path
        file = Path(path)
        self._note_here(f"{file.name}, {_fmt_size(file.stat().st_size)}, has come from your phone. "
                        "Say what to do with it.")

    def _open_remote(self):
        """Show the code that connects a phone. If that has to start first, it comes up by itself then."""
        if not self.on_remote_clicked:
            self._log.add(PROBLEM, "Control from your phone is not available yet. Try again when the assistant is connected.")
            return
        keys = self.on_remote_clicked()
        if not keys:
            return  # the reason is in the conversation
        from widgets.phone_sheet import PhoneSheet
        if self._phone is not None:
            self._phone.dismiss()
        self._phone = PhoneSheet(self.centralWidget(), keys, self.on_remote_clicked)
        self._phone.closed.connect(self._phone_closed)
        self._phone.open()

    def _phone_closed(self):
        self._phone = None

    def _set_autostart(self, on: bool):
        from core import autostart
        try:
            autostart.set_enabled(on)
        except Exception as error:  # pywin32 raises its own kinds
            print(f"[Autostart] {error}")
            self._log.add(PROBLEM, "Windows did not allow the change, so nothing about the start was changed.")

    def _wake_state(self) -> dict:
        """Combined state for the two wake-word buttons. Readiness is a cheap,
        deterministic on-disk check now (see core.wake_word.is_ready), so there
        is nothing to cache — the button never flickers to a stale value."""
        if self.wake_get_state:
            try:
                s = self.wake_get_state()
                return {"ready": bool(s.get("ready")),
                        "enabled": bool(s.get("enabled")),
                        "awake": bool(s.get("awake"))}
            except Exception:
                pass
        # Before JarvisLive has wired its callback (drawer built at startup).
        ready, enabled = False, False
        try:
            from core.wake_word import is_ready
            from memory.config_manager import get_wake_word_enabled
            ready, enabled = is_ready(), get_wake_word_enabled()
        except Exception:
            pass
        return {"ready": ready, "enabled": enabled, "awake": True}

    def _toggle_ptt(self):
        from memory.config_manager import (get_push_to_talk_enabled,
                                           save_push_to_talk_enabled)
        want = not get_push_to_talk_enabled()
        save_push_to_talk_enabled(want)
        scope = None
        if self.on_push_to_talk:
            try:
                scope = self.on_push_to_talk(want)
            except Exception as e:
                print(f"[Push to talk] {e}")
                self._log.add(PROBLEM, "Push to talk could not be switched on.")
                save_push_to_talk_enabled(False)
                want = False
        self._talk_key.setEnabled(not want)  # the same keys: held they talk, pressed they would stop
        self._apply_ptt_shortcut(want and scope != "global")
        self._refresh_settings()

    def _apply_ptt_shortcut(self, needed: bool):
        """Bind the chord inside the window when no global hook is available.

        On macOS and Linux there is no dependency-free way to read global key
        state, so the chord is at least live whenever this window has focus.
        Qt gives no key-release for a QShortcut, so a press latches the mic open
        and a short timer closes it; held down, auto-repeat keeps pushing that
        timer out, which behaves like holding a key.
        """
        from PyQt6.QtGui import QKeySequence, QShortcut
        from core.hotkey import qt_sequence

        if not needed:
            sc = getattr(self, "_ptt_sc", None)
            if sc is not None:
                sc.setEnabled(False)
                self._ptt_sc = None
            self._ptt_hold(False)
            return
        if getattr(self, "_ptt_sc", None) is not None:
            return

        self._ptt_release = QTimer(self)
        self._ptt_release.setSingleShot(True)
        self._ptt_release.setInterval(420)
        self._ptt_release.timeout.connect(lambda: self._ptt_hold(False))

        def _press():
            self._ptt_hold(True)
            self._ptt_release.start()

        self._ptt_sc = QShortcut(QKeySequence(qt_sequence()), self)
        self._ptt_sc.setAutoRepeat(True)
        self._ptt_sc.activated.connect(_press)

    def _ptt_hold(self, held: bool):
        """Report a windowed press/release to whoever owns the microphone."""
        cb = getattr(self, "ptt_hold", None)
        if cb:
            try:
                cb(bool(held))
            except Exception:
                pass

    def _toggle_wake_word(self):
        state = self._wake_state()
        if not state["ready"]:
            self._wake_busy = True
            self._refresh_settings()

            def work():
                try:
                    from core.wake_word import install_and_download
                    ok, message = install_and_download(logger=lambda m: self._log_sig.emit(f"SYS: {m}"))
                    if ok and self.on_wake_toggle:
                        self.on_wake_toggle(True)
                except Exception as error:
                    ok, message = False, str(error)
                self._wake_dl_sig.emit(ok, message)
            threading.Thread(target=work, daemon=True).start()
            return
        if self.on_wake_toggle:
            try:
                self.on_wake_toggle(not state["enabled"])
            except Exception as error:
                print(f"[Wake] {error}")
        self._refresh_settings()

    def _on_wake_install_done(self, ok: bool, msg: str):
        from core.wake_word import WAKE_PHRASE
        self._wake_busy = False
        self._log.add(*((NOTE, f"The wake word is on. Say “{WAKE_PHRASE}” to wake me up.") if ok
                        else (PROBLEM, f"The wake word could not be set up: {msg}")))
        self._refresh_settings()

    def _tap_wake_manual(self):
        if self.on_wake_manual:
            try:
                self.on_wake_manual()
            except Exception as error:
                print(f"[Wake] {error}")
        self._refresh_settings()

    # ── Customization ────────────────────────────────────────────────────────────

    def _open_customize(self):
        config = _read_full_config()
        sheet = LookSheet(self.centralWidget(), self._assistant_name, config.get("user_name") or "",
                          config.get("ui_color"), config.get("voice_name"), self._preview_ui_color)
        sheet.saved.connect(self._apply_name_update)
        sheet.open()

    def _preview_ui_color(self, hex_color: str):
        """Live preview — paints the whole interface the new colour (does NOT write to config)."""
        old = current_palette()
        if apply_ui_accent(hex_color):
            retheme_all_widgets(old, current_palette())

    def _apply_name_update(self, name: str, user_name: str, ui_color: str = "",
                           voice: str = ""):
        """Update all name/theme-dependent UI elements and persist to config."""
        self._assistant_name = name.strip() or "Jarvis"
        self._show_names(user_name.strip())

        color_changed = False
        if ui_color:
            old = current_palette()
            if apply_ui_accent(ui_color):
                # Live-paint the whole interface (panels, buttons, borders, HUD)
                retheme_all_widgets(old, current_palette())
                color_changed = old["PRI"] != C.PRI

        # Voice change → persist and, if it actually changed, rebuild the Live
        # session so the new voice takes effect (it's fixed at connect time).
        voice_changed = False
        if voice:
            from memory.config_manager import get_voice, save_voice
            if voice != get_voice():
                save_voice(voice)
                voice_changed = True

        def change(data):
            data["assistant_name"] = self._assistant_name
            data["user_name"] = user_name.strip()
            if ui_color:
                data["ui_color"] = ui_color.strip().lower()

        try:
            safe_store.update_json(API_FILE, change)
            self._log.append_log(f"SYS: Identity updated — {self._assistant_name}")
            if color_changed:
                self._log.append_log(f"SYS: UI colour applied — {ui_color}")
            if voice_changed:
                self._log.append_log(f"SYS: Voice set — {voice}")
        except Exception as e:
            self._log.add(PROBLEM, f"The settings could not be saved. {e}")

        if voice_changed and self.on_voice_change:
            self.on_voice_change()

    def _show_names(self, user_name: str):
        """What the assistant is called, and who it greets."""
        self.setWindowTitle(self._assistant_name)
        self._title_lbl.setText(self._assistant_name)
        self._composer.rename(self._assistant_name)
        self._log._ai_name_lc = self._assistant_name.lower()
        self.hud._assistant_name = self._assistant_name
        self._stage.name = user_name
        self._stage.refresh()

    # ── Audio devices ────────────────────────────────────────────────────────

    def _open_audio_devices(self):
        from widgets.audio_sheet import AudioSheet
        sheet = AudioSheet(self.centralWidget(), self._open_offline_models)
        sheet.picked.connect(self._on_audio_devices_applied)
        sheet.open()

    def _open_offline_models(self):
        sheet = OfflineModelsOverlay(self.centralWidget(), self._on_model_loaded)
        sheet.chosen.connect(self._restart_offline_voice)
        return sheet.open()

    def _on_model_loaded(self, key: str, ok: bool, message: str):
        """A speech model was downloaded, or not. By now its panel may be closed."""
        from core.offline_fallback import ModelManager
        from memory.config_manager import get_offline_stt_model, save_offline_stt_model
        if ok:
            if not ModelManager().is_installed(get_offline_stt_model()):
                save_offline_stt_model(key)
            self._log.add(NOTE, "The speech model is there. I understand you without the internet now.")
            self._restart_offline_voice()
        elif not any(isinstance(sheet, OfflineModelsOverlay) for sheet in open_sheets(self.centralWidget())):
            self._log.add(PROBLEM, f"The speech model was not downloaded. {message}")

    def _restart_offline_voice(self):
        """Speech recognised on this PC begins again with the chosen model. Gemini's voice is not affected."""
        if self._mode == "OFFLINE" and self.on_audio_device_change:
            self.on_audio_device_change()

    def _on_audio_devices_applied(self):
        self._log.append_log("SYS: Audio devices updated.")
        if self.on_audio_device_change:
            self.on_audio_device_change()

    # ── Memory panel ─────────────────────────────────────────────────────────

    def _open_workspace(self):
        from widgets.workspace import open_workspace
        open_workspace(self)

    def _open_planner(self):
        from widgets.planner_dialog import open_planner
        open_planner(self)

    def _open_memory_panel(self):
        from widgets.memory_sheet import MemorySheet
        MemorySheet(self.centralWidget()).open()

    # ── Irreversible-action confirmation ─────────────────────────────────────

    def _show_confirm_banner(self, title: str, detail: str):
        from widgets.question_sheet import QuestionSheet
        self._hide_confirm_banner()
        question = QuestionSheet(self.centralWidget(), title, detail)
        question.answered.connect(self._on_confirm_answered)
        self._confirm_overlay = question.open()
        self._confirm_over.start()
        self._agent_controls.ask(title, detail)
        self._tell_phone("question", text=title)  # it can only be answered here

    def _confirm_expired(self):
        """Nobody answered. The action can no longer run, so the question must not stay."""
        self._on_confirm_answered(False)
        self._log.add(NOTE, "Nobody answered the question, so nothing was done.")

    def _hide_confirm_banner(self):
        self._confirm_over.stop()
        self._agent_controls.floating.end_question()
        question, self._confirm_overlay = self._confirm_overlay, None
        if question is not None:
            question.dismiss()
            self._tell_phone("question", text="")

    def _on_confirm_answered(self, accepted: bool):
        # Tear the banner down first: core.confirm.resolve() may be about to
        # shut the machine down, and a live widget mid-callback is not where you
        # want to be when that happens.
        self._hide_confirm_banner()
        self._agent_controls.answered(bool(accepted))
        try:
            confirm.resolve(bool(accepted))
        except Exception as e:
            self._log.add(PROBLEM, f"Your answer could not be passed on. {e}")

    def _open_plugin_manager(self):
        from widgets.plugins_sheet import PluginsSheet
        sheet = PluginsSheet(self.centralWidget(), self.get_plugins() if self.get_plugins else [],
                             self.get_plugin_settings() if self.get_plugin_settings else [])
        sheet.changed.connect(self._plugins_changed)
        sheet.open()

    def _plugins_changed(self):
        """The assistant learns which plugins there are when it connects."""
        if self.on_plugins_changed:
            self.on_plugins_changed()

    # ── Clipboard intelligence ───────────────────────────────────────────────────

    def _on_clipboard_changed(self):
        try:
            data = QApplication.clipboard().mimeData()
            text = "" if data is None or is_secret(data) else data.text().strip()
        except RuntimeError:  # it changed again in the meantime
            return
        if len(text) >= 10 and self._ready and not open_sheets(self.centralWidget()):
            self._clipboard_card.show_text(text)

    # ────────────────────────────────────────────────────────────────────────────

    def _do_interrupt(self):
        if self.on_interrupt:
            self.on_interrupt()

    def _escape(self):
        """Close what is on top; with nothing on top, stop the assistant."""
        sheets = open_sheets(self.centralWidget())
        if sheets:
            sheets[-1].leave()
        else:
            self._do_interrupt()

    def _toggle_mute(self):
        # A deliberate press settles the question: whatever the video did, or is
        # about to do, the user has now said what they want.
        self._video_auto_muted = False
        self._set_muted(not self._muted)

    def _set_muted(self, muted: bool, note: str = ""):
        muted = bool(muted)
        if muted == self._muted:
            return
        self._muted = muted
        self.hud.muted = muted
        self._style_mute_btn()
        if muted:
            self._under_mute = self._resting_state
            self._apply_state("MUTED")
        else:
            self._apply_state(self._under_mute)
        self._log.append_log(f"SYS: Microphone {'muted' if muted else 'active'}." + (f" {note}" if note else ""))

    def _style_mute_btn(self):
        name = "Turn the microphone on (Ctrl+M)" if self._muted else "Turn the microphone off (Ctrl+M)"
        self._mic_btn.show_as("mic_off" if self._muted else "mic", name, "danger" if self._muted else "plain")
        self._mic_status_badge.setText("Microphone muted" if self._muted else "Microphone active")

    def _send(self):
        text = self._input.text().strip()
        if text:
            self._input.clear()
            self._ask(text)

    def _ask(self, text: str):
        """Pass on what the user wants without having said it."""
        self._log.add(YOU, text)
        self._apply_transcript(f"You: {text}")
        if self.on_text_command:
            threading.Thread(target=self.on_text_command, args=(text,), daemon=True).start()

    def assistant_is_present(self) -> bool:
        """Whether the assistant can hear the user right now."""
        return self._ready and self._resting_state in ("READY", "LISTENING")

    def _resting_words(self) -> str:
        """While the assistant sleeps: how to wake it."""
        from core.hotkey import chord_label
        from core.wake_word import WAKE_PHRASE
        from memory.config_manager import get_push_to_talk_enabled
        wake = self._wake_state()
        if wake["enabled"] and not wake["awake"]:
            return f"Say “{WAKE_PHRASE}”"
        return f"Hold {chord_label()} to talk" if get_push_to_talk_enabled() else ""

    def _apply_state(self, state: str, words: str = ""):
        """Show a voice state; `words` replaces its usual name on screen."""
        st = (state or "READY").upper()
        if self._muted and st in ("READY", "LISTENING", "SLEEPING"):
            self._under_mute, st = st, "MUTED"
        if st in ("READY", "LISTENING", "SLEEPING", "MUTED"):
            self._resting_state = st
        connecting = self._mode in ("CONNECTING", "RECONNECTING") and st in ("THINKING", "SLEEPING")
        busy = st in _AT_WORK and not connecting
        there = words  # a phone also has a connection of its own, so it is told which one this is about
        if connecting:
            words, there = words or self._mode.capitalize(), words or f"{self._mode.capitalize()} to Gemini"
        self._status = dict(state=st, words=there, busy=busy)
        self._tell_phone("status", **self._status)
        if st == "SLEEPING":
            words = words or self._resting_words()
        self._assistant_state = st
        self._agent_controls.voice_state(st, words)
        self.hud.state    = st
        self.hud.speaking = (st == "SPEAKING")
        self._stage.show_state(st, i18n.translate(words), busy=busy)
        if "voice" in getattr(self, "_places", {}):
            self._places["voice"].show_state(st, i18n.translate(words))
        self._voice_state_label.setText(
            words or ("Muted" if st == "MUTED" else state_words(self._voice_orb.state())))
        stops = st == "LISTENING" or busy
        self._talk_btn.setText("Stop" if stops else "Talk")
        self._talk_btn.setAccessibleName("Stop" if stops else "Talk")
        set_kind(self._talk_btn, "" if stops else "primary")

    def _check_config(self) -> bool:
        if not API_FILE.exists(): return False
        try:
            d = json.loads(API_FILE.read_text(encoding="utf-8"))
            other_provider = d.get("ai_provider") in ("openai", "claude", "ollama")
            return bool(d.get("os_system")) and (
                d.get("voice_mode") == "offline" or other_provider
                or bool(secret_store.reveal(d.get("gemini_api_key"))))
        except Exception:
            return False

    def _show_setup(self, rejected: bool = False):
        """Ask for a key, or for the way to go on without one. The opening waits until that is done."""
        from widgets.setup_sheet import SetupSheet
        system = {"Darwin": "mac", "Windows": "windows"}.get(_OS, "linux")
        if self._overlay is not None:
            self._overlay.dismiss()
        self._stage.hold()
        sheet = SetupSheet(self.centralWidget(), _saved_user_name(), rejected)
        sheet.done.connect(lambda key, name: self._on_setup_done(key, system, name))
        sheet.offline.connect(lambda name: self._on_offline_setup(system, name))
        sheet.other.connect(lambda name: self._on_other_setup(system, name))
        self._overlay = sheet.open()

    def _key_rejected(self):
        self._show_setup(rejected=True)

    def _on_setup_done(self, key: str, os_name: str, name: str = ""):
        if self._save_setup_config(os_name, key=key, name=name):
            self._finish_setup(os_name)

    def _on_offline_setup(self, os_name: str, name: str = ""):
        if self._save_setup_config(os_name, offline=True, name=name):
            self._finish_setup(os_name)

    def _on_other_setup(self, os_name: str, name: str = ""):
        """OpenAI, Claude or Ollama: the dialog for it asks what it needs."""
        from widgets.ai_provider_dialog import open_ai_provider_dialog
        if (self._save_setup_config(os_name, name=name)
                and open_ai_provider_dialog(self, getattr(self, "on_ai_provider_changed", None))):
            self._finish_setup(os_name)

    def _save_setup_config(self, os_name, key=None, offline=False, name=""):
        """Merge setup/recovery choices without resetting the user's preferences."""
        try:
            with safe_store.lock:  # nothing else may change the settings between the read and the write
                config = json.loads(API_FILE.read_text(encoding="utf-8")) if API_FILE.exists() else {}
                if not isinstance(config, dict):
                    raise ValueError("Invalid settings document")
                config["os_system"] = os_name
                if key is not None:
                    config["gemini_api_key"] = secret_store.protect(key)
                if offline:
                    config["voice_mode"] = "offline"
                if name:
                    config["user_name"] = name
                safe_store.write_json(API_FILE, config)
            return True
        except (OSError, ValueError):
            problem = f"Setup could not save the settings. Nothing was changed. Check that this file can be written: {API_FILE}"
            self._status_label.setText(problem)
            self._status_label.show()
            if self._overlay is not None:
                self._overlay.show_problem(problem)
            return False

    def _finish_setup(self, os_name):
        self._ready = True
        if self._overlay is not None:
            self._overlay.key.clear()
            self._overlay.dismiss()
            self._overlay = None
        from core.providers.bridge import uses_other_provider
        config = _read_full_config()
        here = config.get("voice_mode") == "offline" or uses_other_provider()  # speech is recognised on this PC
        self._apply_mode("OFFLINE" if here else "CONNECTING")
        self._apply_state("READY" if here else "THINKING")
        self._assistant_name = config.get("assistant_name") or "Jarvis"
        self._show_names(_saved_user_name())
        self._status_label.hide()
        self._log.append_log(f"SYS: Initialised. OS={os_name.upper()}. {self._assistant_name} online.")
        self._input.setFocus()
        if here and self._speech_model_is_missing():
            self._open_offline_models().closed.connect(self._stage.open)
        else:
            self._stage.open()
        if not config.get("onboarded"):
            self._open_setup_guide()

    def _open_setup_guide(self):
        from widgets.setup_guide import SetupGuide
        SetupGuide(self, open_provider=self._open_provider, open_screen=self._agent_controls.settings,
                   open_audio=self._open_audio_devices).show()

    def _speech_model_is_missing(self) -> bool:
        from core.offline_fallback import ModelManager
        from memory.config_manager import get_offline_stt_model
        return not ModelManager().is_installed(get_offline_stt_model())


class _RootShim:
    def __init__(self, app: QApplication):
        self._app = app
    def mainloop(self):
        self._app.exec()
    def protocol(self, *_):
        pass


def _delete_window(window_ref) -> None:
    from PyQt6 import sip
    window = window_ref()
    if window is not None and QApplication.instance() is not None and not sip.isdeleted(window):
        sip.delete(window)


# Held until Python exits. Releasing the application object makes PyQt free every open
# window at once, which can crash on Windows; at exit _delete_window has run by then.
_application = None


class AssistantWorkerUI:
    def __init__(self, face_path: str, size=None):
        global _application
        _application = self._app = QApplication.instance() or QApplication(sys.argv)
        self._app.setStyle("Fusion")
        from core.paths import get_icon_path
        icon_path = str(get_icon_path())
        if os.path.exists(icon_path):
            self._app.setWindowIcon(QIcon(icon_path))
        self._win = AssistantWorkerWindow(face_path)
        # Runs before PyQt's own exit cleanup, which can crash Python on Windows
        # by touching widgets that a still open window has already freed.
        atexit.register(_delete_window, weakref.ref(self._win))
        self.root = _RootShim(self._app)
        self._win.show()

    @property
    def on_shutdown(self):
        return getattr(self._win, "on_shutdown", None)

    @on_shutdown.setter
    def on_shutdown(self, cb):
        self._win.on_shutdown = cb

    @property
    def muted(self) -> bool:
        return self._win._muted

    @muted.setter
    def muted(self, v: bool):
        if v != self._win._muted:
            self._win._toggle_mute()

    @property
    def current_file(self) -> str | None:
        return self._win._current_file

    @property
    def on_text_command(self):
        return self._win.on_text_command

    @on_text_command.setter
    def on_text_command(self, cb):
        self._win.on_text_command = cb

    @property
    def on_remote_clicked(self):
        return self._win.on_remote_clicked

    @on_remote_clicked.setter
    def on_remote_clicked(self, cb):
        self._win.on_remote_clicked = cb

    @property
    def on_interrupt(self):
        return self._win.on_interrupt

    @on_interrupt.setter
    def on_interrupt(self, cb):
        self._win.on_interrupt = cb

    @property
    def on_language_change(self):
        return self._win.on_language_change

    @on_language_change.setter
    def on_language_change(self, cb):
        self._win.on_language_change = cb

    @property
    def on_voice_change(self):
        return self._win.on_voice_change

    @on_voice_change.setter
    def on_voice_change(self, cb):
        self._win.on_voice_change = cb

    @property
    def on_audio_device_change(self):
        return self._win.on_audio_device_change

    @on_audio_device_change.setter
    def on_audio_device_change(self, cb):
        self._win.on_audio_device_change = cb

    @property
    def on_volume_change(self):
        return self._win.on_volume_change

    @on_volume_change.setter
    def on_volume_change(self, cb):
        self._win.on_volume_change = cb

    def show_confirm(self, title: str, detail: str) -> None:
        """Thread-safe: raise the irreversible-action gate. Called from action
        handlers running in executor threads, so it goes through a signal."""
        self._win._confirm_sig.emit(str(title)[:120], str(detail))

    def hide_confirm(self) -> None:
        """Thread-safe: take the gate down."""
        self._win._confirm_hide_sig.emit()

    @property
    def get_plugins(self):
        return self._win.get_plugins

    @get_plugins.setter
    def get_plugins(self, cb):
        self._win.get_plugins = cb

    @property
    def get_plugin_settings(self):
        return self._win.get_plugin_settings

    @get_plugin_settings.setter
    def get_plugin_settings(self, cb):
        self._win.get_plugin_settings = cb

    @property
    def on_wake_toggle(self):
        return self._win.on_wake_toggle

    @on_wake_toggle.setter
    def on_wake_toggle(self, cb):
        self._win.on_wake_toggle = cb

    @property
    def on_wake_manual(self):
        return self._win.on_wake_manual

    @on_wake_manual.setter
    def on_wake_manual(self, cb):
        self._win.on_wake_manual = cb

    @property
    def wake_get_state(self):
        return self._win.wake_get_state

    @wake_get_state.setter
    def wake_get_state(self, cb):
        self._win.wake_get_state = cb

    def set_audio_level(self, level: float) -> None:
        """Thread-safe: feed a 0.0–1.0 live audio level to HUD, VoiceOrb, and mic level bar."""
        try:
            self._win.set_audio_level(level)
        except Exception:
            pass

    def set_transcript(self, text: str) -> None:
        """Thread-safe: append text to live transcription display in voice panel."""
        self._win._transcript_sig.emit(str(text))

    def set_caption(self, speaker: str, words: str) -> None:
        """Thread-safe: words so far from "you" or the "assistant"; empty words drop the line."""
        self._win._caption_sig.emit(str(speaker), str(words))

    def set_provider_problem(self, words: str) -> None:
        """Thread-safe: why the chosen AI service is not answering; "" when it does."""
        self._win._provider_problem_sig.emit(str(words))

    def set_cloud_mode(self, mode: bool | str, detail: str = "") -> None:
        """Thread-safe: update cloud/offline mode indicator badge."""
        if isinstance(mode, bool):
            mode_str = "CLOUD" if mode else "OFFLINE"
        else:
            mode_str = str(mode or "CLOUD").upper().strip()
        self._win._mode_sig.emit(mode_str)

    def set_voice_state(self, state: str) -> None:
        """Thread-safe: update assistant voice state."""
        self.set_state(state)

    @staticmethod
    def clean_tts_text(text: str) -> str:
        from core.tts import clean_tts_text
        return clean_tts_text(text)

    def glance(self, dx: float, dy: float, hold: float = 1.1) -> None:
        """Ask the avatar to look somewhere for a moment (see HoloAvatar.glance)."""
        try:
            if self._avatar is not None:
                self._avatar.glance(dx, dy, hold)
        except Exception:
            pass

    @property
    def ptt_hold(self):
        return self._win.ptt_hold

    @ptt_hold.setter
    def ptt_hold(self, cb):
        self._win.ptt_hold = cb

    @property
    def on_push_to_talk(self):
        return self._win.on_push_to_talk

    @on_push_to_talk.setter
    def on_push_to_talk(self, cb):
        self._win.on_push_to_talk = cb

    def push_visemes(self, frames, hop: float, at: float) -> None:
        """Thread-safe: post a schedule of (level, openness, width) mouth frames
        for Assistant Worker's own speech. `at` is the wall-clock time the batch begins to
        sound, not the time of the call. See HudCanvas.push_visemes()."""
        try:
            for orb in self._win._orbs():
                orb.push_visemes(frames, hop, at)
        except Exception:
            pass

    def notify_phone_connected(self) -> None:
        self._win._phone_sig.emit()

    def phone_control_ready(self, show) -> None:
        """Thread-safe: control from the phone has started, so its code can be shown.
        From now on `show(message)` gets what connected phones show too."""
        self._win._phone_ready_sig.emit(show)

    def home_words(self) -> dict:
        """Greeting and outlook for this moment, as the phone shows them too."""
        from widgets.stage import greeting, outlook
        return dict(greeting=greeting(self._win._stage.name), outlook=outlook())

    def ask(self, text: str) -> None:
        """Thread-safe: words from the phone, as if they were typed in the window."""
        self._win._ask_sig.emit(text)

    def file_from_phone(self, path: str) -> None:
        """Thread-safe: a file has arrived. Requests about "this file" mean it from now on."""
        self._win._phone_file_sig.emit(path)

    def set_state(self, state: str):
        self._win._state_sig.emit(state)

    def write_log(self, text: str):
        self._win._log_sig.emit(text)

    def quit_app(self):
        """Quit as the tray menu does; safe to call from any thread."""
        self._win._quit_sig.emit()

    def wait_for_api_key(self):
        while not self._win._ready:
            time.sleep(0.1)

    def show_content(self, title: str, text: str):
        """Thread-safe: display content in the panel below the HUD."""
        self._win._content_sig.emit(title[:48], text[:4000])

    def show_quiz(self, topic: str, questions, grade=None) -> None:
        """Thread-safe: put an interactive quiz on the board.

        `grade(question, given)` decides each answer — the plugin supplies it so
        the marking rules live with the questions rather than being duplicated
        here. Returning None from it means "Assistant Worker should judge this one", which
        is how open answers and near-miss gap-fills are handled.

        Returns immediately: the user answers at their own pace and the finished
        result is delivered back through on_text_command.
        """
        self._win._quiz_sig.emit(str(topic or ""), list(questions or []), grade)

    def hide_quiz(self) -> None:
        """Thread-safe: clear any quiz currently on the board."""
        self._win._quiz_hide_sig.emit()

    def show_review(self, title: str, summary: str, findings, unclear=None) -> None:
        """Thread-safe: lay a document review into the panel below the HUD.

        `findings` is a list of {heading, detail, severity, quote, suggestion};
        severity is one of 'serious' / 'caution' / 'note' and decides colour and
        order here, so the caller supplies no styling of its own.
        """
        self._win._review_sig.emit(str(title or ""), str(summary or ""),
                                   list(findings or []), list(unclear or []))

    def prompt_reconfig(self):
        """Thread-safe: show the API key setup overlay (e.g. after an auth error)."""
        self._win._ready = False
        self._win._reconfig_sig.emit()

    def show_camera_frame(self, img_bytes: bytes):
        """Thread-safe: show a webcam frame in the small overlay (screen captures)."""
        self._win._camera_sig.emit(img_bytes)

    def show_video(self, source: str, title: str = "", muted: bool = True,
                   audio_source: str = "") -> None:
        """Thread-safe: play a video where the avatar normally is.

        `source` is a local path or a direct media URL. `audio_source` is for
        the case where the sound arrives as its own stream — YouTube serves no
        combined format any more — and when it is given the two are played
        together and kept in step.

        Muted by default, and that is a decision rather than a default: a
        soundtrack talking over Assistant Worker is the one way this could make the
        assistant worse. The user turns sound on from the header button or by
        asking, and closes it the same two ways.
        """
        self._win._video_open_sig.emit(str(source or ""), str(title or ""),
                                       bool(muted), str(audio_source or ""))

    def stop_video(self) -> None:
        """Thread-safe: close the video and give the HUD back to the avatar."""
        self._win._video_close_sig.emit()

    def set_video_muted(self, muted: bool) -> None:
        """Thread-safe: silence or unsilence whatever is playing."""
        self._win._video_mute_sig.emit(bool(muted))

    def video_is_playing(self) -> bool:
        return bool(self._win.video_is_playing())

    def video_available(self) -> bool:
        return bool(HAVE_VIDEO and getattr(self._win, "_video_player", None))

    def start_camera_stream(self) -> None:
        """Thread-safe: start live camera feed in the full HUD area."""
        self._win.start_camera_stream()

    def stop_camera_stream(self) -> None:
        """Thread-safe: stop the live camera feed."""
        self._win.stop_camera_stream()

    @property
    def assistant_name(self) -> str:
        return self._win._assistant_name

    def start_speaking(self):
        self.set_state("SPEAKING")

    def stop_speaking(self):
        if not self.muted:
            self.set_state("LISTENING")
