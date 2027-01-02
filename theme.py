"""Design tokens and the dark and light palettes of JARVIS 2.0."""
import colorsys
import ctypes
import re
import weakref

from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QApplication

SPACING = (4, 8, 12, 16, 24, 32)
RADII = (8, 12, 16, 24)
RADIUS = {"control": 10, "card": 16}
DURATION = {"fast": 120, "normal": 220, "slow": 360}  # milliseconds
SIZE = {"sidebar": 236, "rail": 68, "topbar": 60, "control": 36, "icon": 20}
TYPOGRAPHY = {"caption": 9, "body": 11, "bodyStrong": 11, "title": 16, "display": 24}
# Windows 11 has cuts of Segoe for small and for large text; Windows 10 falls back.
TEXT_FONT = ["Segoe UI Variable Text", "Segoe UI"]
DISPLAY_FONT = ["Segoe UI Variable Display", "Segoe UI"]

class C:
    BG        = "#0d1016"
    PANEL     = "#141923"
    PANEL2    = "#1b2231"
    BORDER    = "#263044"
    BORDER_B  = "#3b4862"
    BORDER_A  = "#313d55"
    PRI       = "#8fa8ff"
    PRI_DIM   = "#6f87dd"
    PRI_GHO   = "#212a49"
    ACC       = "#e2b06c"
    ACC2      = "#e6c48e"
    GREEN     = "#5fd3b4"
    GREEN_D   = "#3f9c85"
    RED       = "#ff5c75"
    MUTED_C   = "#ff5c75"
    TEXT      = "#e6eaf4"
    TEXT_DIM  = "#9aa5bb"
    TEXT_MED  = "#bdc7da"
    WHITE     = "#f6f8fd"
    DARK      = "#10141c"
    BAR_BG    = "#1e2535"
    CYAN      = "#5fd3c8"


# Keys that follow the accent colour; status colours (ACC, GREEN, RED…) stay fixed.
_HUE_LINKED = (
    "BG", "PANEL", "PANEL2", "BORDER", "BORDER_B", "BORDER_A",
    "PRI", "PRI_DIM", "PRI_GHO", "TEXT", "TEXT_DIM", "TEXT_MED",
    "WHITE", "DARK", "BAR_BG", "CYAN",
)
_DARK = {key: getattr(C, key) for key in vars(C) if key.isupper()}
_LIGHT = dict(_DARK, BG="#f4f6fb", PANEL="#ffffff", PANEL2="#ebeff7", DARK="#e6ebf5",
              BORDER="#ccd3df", BORDER_B="#aab5c8", BORDER_A="#bdc8da", BAR_BG="#e2e7f0",
              TEXT="#222b3a", TEXT_DIM="#56637a", TEXT_MED="#43536b", WHITE="#172130",
              PRI="#405cb0", PRI_DIM="#6178b8", PRI_GHO="#e2e8fa", CYAN="#405cb0",
              GREEN="#26714b", RED="#b92f4b", MUTED_C="#b92f4b", ACC="#8d6122")

DEFAULT_UI_COLOR = C.PRI
_base, _accent = _DARK, DEFAULT_UI_COLOR


def _luminance(red, green, blue):
    """How bright a colour looks, 0 … 1 (WCAG)."""
    def linear(part):
        return part / 12.92 if part <= .04045 else ((part + .055) / 1.055) ** 2.4
    return .2126 * linear(red) + .7152 * linear(green) + .0722 * linear(blue)


def _tinted(base, accent):
    """The palette `base` in the hue of `accent`: brightness and saturation keep their design."""
    hue, vivid, _ = colorsys.rgb_to_hsv(*QColor(accent).getRgbF()[:3])
    turn = hue - colorsys.rgb_to_hsv(*QColor(DEFAULT_UI_COLOR).getRgbF()[:3])[0]
    grey = vivid < .08
    palette = dict(base)
    for key in _HUE_LINKED:
        original = QColor(base[key]).getRgbF()[:3]
        h, s, v = colorsys.rgb_to_hsv(*original)
        s *= .15 if grey else 1
        colour = colorsys.hsv_to_rgb((h + turn) % 1, s, v)
        # Yellow and green are brighter than blue. On a light ground words would fade away.
        while base is _LIGHT and _luminance(*original) < .3 and _luminance(*colour) > _luminance(*original) + .01:
            v *= .97
            colour = colorsys.hsv_to_rgb((h + turn) % 1, s, v)
        palette[key] = QColor.fromRgbF(*colour).name()
    return palette


def _apply():
    for key, value in (dict(_base) if _accent == DEFAULT_UI_COLOR else _tinted(_base, _accent)).items():
        setattr(C, key, value)


def apply_ui_accent(accent_hex: str) -> bool:
    """The whole interface in the hue of the chosen colour, in the dark and the light theme.

    Painted elements pick it up on their next frame; style sheets need `retheme_all_widgets`.
    """
    global _accent
    accent_hex = (accent_hex or "").strip().lower()
    if not re.fullmatch("#[0-9a-f]{6}", accent_hex):
        return False
    _accent = accent_hex
    _apply()
    return True


def current_palette() -> dict[str, str]:
    """A snapshot of the colours currently on class C."""
    return {key: getattr(C, key) for key in _DARK}


def retheme_all_widgets(old: dict[str, str], new: dict[str, str]) -> None:
    """
    LIVE full theme change. Replaces the old palette colours with the new ones
    in EVERY widget's stylesheet across the app and repaints them. This way the
    colour change applies INSTANTLY across the whole interface — panels, buttons,
    borders included — not just the painted elements. No restart needed.
    """
    for window in list(_framed):
        own_title_bar(window)
    mapping = {old[k].lower(): new[k].lower()
               for k in old if old[k].lower() != new.get(k, old[k]).lower()}
    if not mapping:
        return
    app = QApplication.instance()
    if app is None:
        return
    for w in app.allWidgets():
        try:
            ss = w.styleSheet()
            if ss:
                s2 = re.sub("|".join(map(re.escape, mapping)),
                            lambda match: mapping[match.group(0).lower()], ss, flags=re.I)
                if s2 != ss:
                    w.setStyleSheet(s2)
            w.update()
        except Exception:
            pass


_framed = weakref.WeakKeyDictionary()  # the windows with a title bar, and how far a question has veiled each, 0 … 1


def veil() -> QColor:
    """What lies over a window while it asks something."""
    return QColor(23, 33, 48, 92) if QColor(C.BG).lightnessF() > .5 else QColor(4, 6, 10, 150)


def own_title_bar(window, veiled=None) -> None:
    """The title bar in the window's own colours, and empty: its name is the heading right below.

    Windows takes its own light or dark colours there, whatever the window looks like.
    With `veiled` only the colour changes, as that comes with every step of an animation.
    """
    _framed[window] = _framed.get(window, 0.0) if veiled is None else veiled
    over = veil()
    part = over.alphaF() * _framed[window]
    red, green, blue = (round(a + (b - a) * part) for a, b in zip(QColor(C.BG).getRgb()[:3], over.getRgb()[:3]))
    ground = ctypes.c_int(red | green << 8 | blue << 16)
    dark = ctypes.c_int(QColor(C.BG).lightnessF() < .5)
    try:
        handle, dwm = ctypes.c_void_p(int(window.winId())), ctypes.windll.dwmapi
        dwm.DwmSetWindowAttribute(handle, 35, ctypes.byref(ground), 4)   # DWMWA_CAPTION_COLOR, from Windows 11
        if veiled is None:
            dwm.DwmSetWindowAttribute(handle, 20, ctypes.byref(dark), 4)  # DWMWA_USE_IMMERSIVE_DARK_MODE, for its buttons
            ctypes.windll.uxtheme.SetWindowThemeAttribute(handle, 1, (ctypes.c_uint * 2)(3, 3), 8)  # no name, no icon
    except (AttributeError, OSError, RuntimeError):
        pass  # not Windows, or the window is gone


def set_theme(mode="Dark"):
    """Dark, Light or System. The accent colour stays, and so does every import of C."""
    global _base
    if mode == "System":
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QGuiApplication
        mode = "Light" if QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Light else "Dark"
    old = current_palette()
    _base = _LIGHT if mode == "Light" else _DARK
    _apply()
    retheme_all_widgets(old, current_palette())


def qcol(h: str, a: int = 255) -> QColor:
    c = QColor(h); c.setAlpha(a); return c
