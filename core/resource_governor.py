"""
Adaptive Resource Governor and Performance Modes for Assistant Worker.
Monitors available RAM, process RSS, system CPU, and battery status to dynamically
adapt runtime resource pressure (NORMAL, CONSTRAINED, CRITICAL) with hysteresis.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum
import os
import time
import threading
from typing import Callable, List, Optional

import psutil


class ResourcePressure(str, Enum):
    NORMAL = "NORMAL"
    CONSTRAINED = "CONSTRAINED"
    CRITICAL = "CRITICAL"


class PerformanceMode(str, Enum):
    ECO = "ECO"
    BALANCED = "BALANCED"
    PERFORMANCE = "PERFORMANCE"


@dataclass(frozen=True)
class RuntimePerformancePolicy:
    mode: PerformanceMode
    pressure: ResourcePressure
    animation_fps_idle: int
    animation_fps_active: int
    system_monitor_interval_ms: int
    screen_max_dimension: int
    allow_model_preload: bool
    allow_browser_prewarm: bool
    vision_change_detection: bool
    effective_mode: PerformanceMode = PerformanceMode.BALANCED
    max_expensive_operations: int = 2
    history_turns: int = 120
    observation_interval_ms: int = 2000
    allow_background_work: bool = True


def build_runtime_policy(mode: PerformanceMode, pressure: ResourcePressure) -> RuntimePerformancePolicy:
    """Builds an immutable RuntimePerformancePolicy derived from mode + pressure constraints."""
    effective_mode = mode

    if pressure == ResourcePressure.CRITICAL:
        effective_mode = PerformanceMode.ECO
    elif pressure == ResourcePressure.CONSTRAINED:
        if mode == PerformanceMode.PERFORMANCE:
            effective_mode = PerformanceMode.BALANCED
        elif mode == PerformanceMode.BALANCED:
            effective_mode = PerformanceMode.ECO

    if effective_mode == PerformanceMode.ECO:
        return RuntimePerformancePolicy(
            mode=mode,
            pressure=pressure,
            animation_fps_idle=10,
            animation_fps_active=30,
            system_monitor_interval_ms=3000,
            screen_max_dimension=1080,
            allow_model_preload=False,
            allow_browser_prewarm=False,
            vision_change_detection=True,
            effective_mode=effective_mode,
            max_expensive_operations=1,
            history_turns=40,
            observation_interval_ms=6000,
            allow_background_work=False,
        )
    elif effective_mode == PerformanceMode.BALANCED:
        return RuntimePerformancePolicy(
            mode=mode,
            pressure=pressure,
            animation_fps_idle=20,
            animation_fps_active=60,
            system_monitor_interval_ms=2000,
            screen_max_dimension=1440,
            allow_model_preload=(pressure == ResourcePressure.NORMAL),
            allow_browser_prewarm=(pressure == ResourcePressure.NORMAL),
            vision_change_detection=True,
            effective_mode=effective_mode,
        )
    else:  # PERFORMANCE
        return RuntimePerformancePolicy(
            mode=mode,
            pressure=pressure,
            animation_fps_idle=30,
            animation_fps_active=60,
            system_monitor_interval_ms=1000,
            screen_max_dimension=1920,
            allow_model_preload=(pressure != ResourcePressure.CRITICAL),
            allow_browser_prewarm=(pressure != ResourcePressure.CRITICAL),
            vision_change_detection=True,
            effective_mode=effective_mode,
            max_expensive_operations=4,
            history_turns=240,
            observation_interval_ms=1000,
        )


def hardware_mode(total_ram_mb: float, logical_cpus: int) -> PerformanceMode:
    """Physical capability is stable; allow for RAM reserved by integrated GPUs."""
    if total_ram_mb <= 4608 or logical_cpus <= 2:
        return PerformanceMode.ECO
    if total_ram_mb < 14336 or logical_cpus < 4:
        return PerformanceMode.BALANCED
    return PerformanceMode.PERFORMANCE


class ResourceGovernor:
    """Central Adaptive Resource Governor with hysteresis and subscriber notification."""

    def __init__(
        self,
        mode: Optional[PerformanceMode] = None,
        enter_critical_mb: float = 1800.0,
        exit_critical_mb: float = 2400.0,
        enter_constrained_mb: float = 4000.0,
        exit_constrained_mb: float = 4800.0,
        sample_interval_sec: float = 3.0,
        total_ram_mb: Optional[float] = None,
        logical_cpus: Optional[int] = None,
    ):
        self.total_ram_mb = total_ram_mb or psutil.virtual_memory().total / 2**20
        self.logical_cpus = logical_cpus or psutil.cpu_count() or 2
        self.hardware_tier = hardware_mode(self.total_ram_mb, self.logical_cpus)
        self.minimum_hardware = self.hardware_tier == PerformanceMode.ECO
        self._automatic = mode is None
        self._mode = PerformanceMode(mode) if mode is not None else self.hardware_tier
        self.enter_critical_mb = min(enter_critical_mb, self.total_ram_mb * .12)
        self.exit_critical_mb = min(exit_critical_mb, self.total_ram_mb * .18)
        self.enter_constrained_mb = min(enter_constrained_mb, self.total_ram_mb * .25)
        self.exit_constrained_mb = min(exit_constrained_mb, self.total_ram_mb * .32)
        self.sample_interval_sec = sample_interval_sec

        self._current_pressure = ResourcePressure.NORMAL
        self._listeners: List[Callable[[ResourcePressure, RuntimePerformancePolicy], None]] = []
        self._process = psutil.Process(os.getpid())
        self._last_sample_time = 0.0
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._thread = None
        self._cpu_pressure = False
        self._cpu_high_hits = self._cpu_low_hits = 0
        self._on_battery = False
        self.metrics = {}

        # Initial assessment
        self.update_metrics(force=True)

    @property
    def mode(self) -> PerformanceMode:
        return self._mode

    def set_mode(self, mode: PerformanceMode) -> None:
        with self._lock:
            self._automatic = mode is None or str(mode).upper() == "AUTO"
            self._mode = self.hardware_tier if self._automatic else PerformanceMode(mode)
        self.notify_listeners()

    def add_listener(self, listener: Callable[[ResourcePressure, RuntimePerformancePolicy], None]) -> None:
        with self._lock:
            if listener not in self._listeners:
                self._listeners.append(listener)

    def remove_listener(self, listener: Callable[[ResourcePressure, RuntimePerformancePolicy], None]) -> None:
        with self._lock:
            if listener in self._listeners:
                self._listeners.remove(listener)

    def notify_listeners(self) -> None:
        policy = self.get_effective_policy()
        with self._lock:
            listeners = list(self._listeners)
        for cb in listeners:
            try:
                cb(self._current_pressure, policy)
            except Exception as e:
                print(f"[ResourceGovernor] Listener error: {e}")

    def get_available_ram_mb(self) -> float:
        return round(psutil.virtual_memory().available / 1024 / 1024, 2)

    def get_process_rss_mb(self) -> float:
        return round(self._process.memory_info().rss / 1024 / 1024, 2)

    def get_process_private_mb(self) -> Optional[float]:
        # Windows private commit, deliberately not mislabeled private working set.
        value = getattr(self._process.memory_info(), "private", None)
        return round(value / 2**20, 2) if value is not None else None

    def get_system_cpu_percent(self) -> float:
        return round(psutil.cpu_percent(interval=None), 2)

    def is_on_battery(self) -> bool:
        try:
            battery = getattr(psutil, "sensors_battery", lambda: None)()
            return bool(battery and not battery.power_plugged)
        except (OSError, psutil.Error):
            return False

    def get_pressure(self) -> ResourcePressure:
        return self._current_pressure

    def get_effective_policy(self) -> RuntimePerformancePolicy:
        # Getters never probe Windows/WMI on the GUI or real-time audio thread.
        with self._lock:
            modes = list(PerformanceMode)
            selected = modes[min(modes.index(self._mode), modes.index(self.hardware_tier))]
            if self._on_battery or self._cpu_pressure:
                selected = PerformanceMode.ECO
            policy = build_runtime_policy(selected, self._current_pressure)
            return replace(policy, mode=self._mode)

    def start_monitoring(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._monitor, daemon=True, name="resource-governor")
            self._thread.start()

    def stop_monitoring(self) -> None:
        self._stop_event.set()
        thread = self._thread
        if thread and thread is not threading.current_thread():
            thread.join(timeout=1)

    def _monitor(self):
        while not self._stop_event.wait(self.sample_interval_sec):
            try:
                self.update_metrics(force=True)
            except (OSError, psutil.Error):
                pass  # A failed sample retains the previous safe policy.

    def update_metrics(self, force: bool = False, ram_override_mb: Optional[float] = None,
                       cpu_override_percent: Optional[float] = None,
                       battery_override: Optional[bool] = None) -> bool:
        with self._lock:
            changed = self._update_metrics(force, ram_override_mb, cpu_override_percent, battery_override)
        if changed:
            self.notify_listeners()
        return changed

    def _update_metrics(self, force, ram_override_mb, cpu_override_percent, battery_override):
        """Evaluates RAM pressure with hysteresis. Returns True if pressure state changed."""
        now = time.monotonic()
        if not force and (now - self._last_sample_time) < self.sample_interval_sec:
            return False

        self._last_sample_time = now
        old_policy = self.get_effective_policy()
        avail_mb = ram_override_mb if ram_override_mb is not None else self.get_available_ram_mb()
        cpu = cpu_override_percent if cpu_override_percent is not None else self.get_system_cpu_percent()
        self._cpu_high_hits = self._cpu_high_hits + 1 if cpu >= 90 else 0
        self._cpu_low_hits = self._cpu_low_hits + 1 if cpu <= 65 else 0
        if self._cpu_high_hits >= 3:
            self._cpu_pressure = True
        elif self._cpu_low_hits >= 3:
            self._cpu_pressure = False
        self._on_battery = self.is_on_battery() if battery_override is None else battery_override
        self.metrics = {"total_ram_mb": self.total_ram_mb, "available_ram_mb": avail_mb,
                        "process_rss_mb": self.get_process_rss_mb(),
                        "process_private_mb": self.get_process_private_mb(),
                        "system_cpu_percent": cpu, "on_battery": self._on_battery,
                        "system_memory_percent": round(100 * (1 - avail_mb / self.total_ram_mb), 2),
                        "thermal_pressure": None}  # No reliable universal Windows thermal API.
        old_pressure = self._current_pressure
        new_pressure = old_pressure

        # Hysteresis transitions
        if old_pressure == ResourcePressure.NORMAL:
            if avail_mb < self.enter_critical_mb:
                new_pressure = ResourcePressure.CRITICAL
            elif avail_mb < self.enter_constrained_mb:
                new_pressure = ResourcePressure.CONSTRAINED

        elif old_pressure == ResourcePressure.CONSTRAINED:
            if avail_mb < self.enter_critical_mb:
                new_pressure = ResourcePressure.CRITICAL
            elif avail_mb >= self.exit_constrained_mb:
                new_pressure = ResourcePressure.NORMAL

        elif old_pressure == ResourcePressure.CRITICAL:
            if avail_mb >= self.exit_critical_mb:
                if avail_mb >= self.exit_constrained_mb:
                    new_pressure = ResourcePressure.NORMAL
                else:
                    new_pressure = ResourcePressure.CONSTRAINED

        if new_pressure != old_pressure:
            print(f"[ResourceGovernor] Pressure transition: {old_pressure.value} -> {new_pressure.value} (Available RAM: {avail_mb} MB)")
            self._current_pressure = new_pressure
        return old_policy != self.get_effective_policy()


_GOVERNOR_INSTANCE: Optional[ResourceGovernor] = None
_GOVERNOR_LOCK = threading.Lock()


def get_resource_governor() -> ResourceGovernor:
    global _GOVERNOR_INSTANCE
    with _GOVERNOR_LOCK:
        if _GOVERNOR_INSTANCE is None:
            _GOVERNOR_INSTANCE = ResourceGovernor()
    return _GOVERNOR_INSTANCE
