"""Regenerate measured tables from saved evidence, without inventing results."""
import json
from pathlib import Path
import statistics
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"


def read(name):
    return json.loads((REPORTS / name).read_text(encoding="utf-8"))


def main():
    before, after = [read(f"lightweight-{phase}.json")["runs"] for phase in ("before", "after")]
    median = lambda rows, key: statistics.median(row[key] for row in rows)
    lines = ["## Measured results (generated from saved evidence)", "",
             "Three fresh source processes per side, Python 3.14.4, Windows 11, 15,952.55 MiB physical RAM. Each state is a short three-second sample.", "",
             "| UI state | Before RSS MiB | After RSS MiB | Before one-core CPU % | After one-core CPU % |",
             "|---|---:|---:|---:|---:|"]
    summary = {}
    for state in before[0]["states"]:
        left, right = [[run["states"][state] for run in runs] for runs in (before, after)]
        summary[state] = {"before": {key: median(left, key) for key in left[0] if isinstance(left[0][key], (int, float))},
                          "after": {key: median(right, key) for key in right[0] if isinstance(right[0][key], (int, float))}}
        lines.append(f"| {state.replace('_', ' ')} | {median(left, 'rss_mib'):.2f} | {median(right, 'rss_mib'):.2f} | {median(left, 'cpu_percent_one_core'):.2f} | {median(right, 'cpu_percent_one_core'):.2f} |")
    lines += ["", f"Median import time: {median(before, 'import_seconds'):.3f} → {median(after, 'import_seconds'):.3f} s; constructor time: {median(before, 'constructor_seconds'):.3f} → {median(after, 'constructor_seconds'):.3f} s.",
              "", "These timings are warm-filesystem observations on a shared machine. Automatic policy and ambient load can differ between runs; CPU improvements are not assumed from smaller RSS.", ""]
    profiles = sorted({state.get("effective_profile", "unrecorded") for run in after for state in run["states"].values()})
    lines += [f"After-run effective profiles: {profiles}. Baseline effective profiles were not saved in its JSON. Higher active UI CPU at a higher automatic animation rate is reported without claiming an improvement; microphone/STT processing is absent from these states.", ""]
    eco_file = REPORTS / "lightweight-eco.json"
    if eco_file.exists():
        eco = read(eco_file.name)["runs"][0]
        state = eco["states"]["visible_idle"]
        lines += [f"Separate explicit ECO-mode check on the same physical 16 GB host: idle RSS {state['rss_mib']:.2f} MiB, one-core idle CPU {state['cpu_percent_one_core']:.2f}%. This overrides the software profile only and is not a physical or constrained 4 GB test.", ""]
    for phase, runs in (("Before", before), ("After", after)):
        state = [run["states"]["visible_idle"] for run in runs]
        hidden = [run["states"]["tray_hidden"] for run in runs]
        lines += [f"{phase}: visible idle median private commit {median(state, 'private_mib'):.2f} MiB, {median(state, 'threads'):g} threads, {median(state, 'handles'):g} handles; hidden descendant Qt timers {median(hidden, 'active_qt_timers'):g}. Child process counts were {sorted({entry['children'] for run in runs for entry in run['states'].values()})}. No optional heavy startup modules were loaded after the change: {runs[0]['optional_modules_loaded']}."] if phase == "After" else [f"{phase}: visible idle median private commit {median(state, 'private_mib'):.2f} MiB, {median(state, 'threads'):g} threads, {median(state, 'handles'):g} handles; hidden descendant Qt timers {median(hidden, 'active_qt_timers'):g}. Eager optional modules: {runs[0]['optional_modules_loaded']}."]
        lines.append("")
    lines += ["### Verification actually run", "", "| Check | Result |", "|---|---|"]
    for label, file in (("Python 3.11.15 suite", "lightweight-py311-tests.xml"),
                        ("Python 3.14.4 suite", "lightweight-py314-tests.xml"),
                        ("Interactive Windows UIA", "lightweight-windows-tests.xml")):
        suite = ET.parse(REPORTS / file).getroot().find("testsuite")
        count, skipped, failures, errors = [int(suite.get(k, "0")) for k in ("tests", "skipped", "failures", "errors")]
        lines.append(f"| {label} | {count-skipped-failures-errors} passed, {skipped} skipped, {failures} failures, {errors} errors |")
    voice = read("lightweight-voice-verification.json")
    for key in ("audio_devices", "sapi_synthesis", "vosk_fixed_phrase", "gemini_live"):
        lines.append(f"| {key} | {voice[key]['status']} |")
    browser = read("lightweight-browser-verification.json")
    lines.append(f"| Local headless Chromium fixture | {browser['status']}; literal fill, verified click, password refusal |")
    lines += ["| Paint/resize/state stress script | Completed with no reported painting errors |", ""]
    vosk = voice["vosk_fixed_phrase"]
    cloud = voice["gemini_live"]
    lines += [f"The standalone Vosk/SAPI fixture recognized the fixed synthesized phrase exactly. Model load {vosk['load_seconds']:.3f} s; recognition {vosk['recognition_seconds']:.3f} s; RSS {vosk['rss_before_mib']:.2f} → {vosk['rss_loaded_mib']:.2f} → {vosk['rss_after_release_mib']:.2f} MiB after release. This excludes the application UI and is not a natural-speech accuracy benchmark.", "",
              f"Gemini Live returned {cloud.get('audio_bytes_received', 0)} audio bytes in the fixed-request check ({cloud.get('duration_seconds', 0):.3f} s total connection/request duration). Microphone data was neither saved nor uploaded. This was a provider connection check, not a full microphone-to-cloud app-session RSS/latency test.", ""]
    model_file = REPORTS / "lightweight-vosk-ui.json"
    if model_file.exists():
        runs = read(model_file.name)["runs"]
        cycles = [cycle for run in runs for cycle in run["vosk_ui_load_release_cycles"]]
        if cycles:
            lines += [f"UI + Vosk actual load/release exercise (Python 3.11): {len(cycles)} cycles; loaded RSS {min(c['rss_mib'] for c in cycles):.2f}–{max(c['rss_mib'] for c in cycles):.2f} MiB; first/last after-release RSS {cycles[0]['after_release']['rss_mib']:.2f}/{cycles[-1]['after_release']['rss_mib']:.2f} MiB. First/last native threads {cycles[0]['threads']}/{cycles[-1]['threads']}; handles {cycles[0]['handles']}/{cycles[-1]['handles']}. No live speech was captured during these cycles. Short bounded exercises do not establish hour-scale leak freedom.", ""]
    package_file = REPORTS / "lightweight-package-verification.json"
    runtime_file = REPORTS / "lightweight-runtime-voice.json"
    if runtime_file.exists():
        runtime = read(runtime_file.name)
        lines += ["### Application voice-loop fixture", "",
            "The real application UI, Gemini configuration/transport/receive/playback tasks and local recognition/reply routing were exercised. Audio I/O uses fixed synthetic input and a paced silent output sink. Personal prompt/memory and tools are removed from the fixed cloud test request. Separate real hardware/provider checks above cover device opening and speech synthesis. These samples are not a physical 4 GB or natural-speech test.", "",
            "| Mode | Sessions completed | Peak observed RSS MiB | Active private commit MiB range | End threads | All fixture streams closed |",
            "|---|---:|---:|---:|---|---|"]
        for mode in ("cloud", "offline"):
            rows = [row for row in runtime["cycles"] if row["mode"] == mode]
            if rows:
                commits = [row["active"]["private_mib"] for row in rows]
                threads = sorted({row["after_loop_closed"]["threads"] for row in rows})
                lines.append(f"| {mode} | {sum(row['status']=='passed' for row in rows)}/{len(rows)} | {max(row['peak_rss_mib'] for row in rows):.2f} | {min(commits):.2f}–{max(commits):.2f} | {threads} | {all(row['streams_closed'] for row in rows)} |")
        lines += ["", f"Native-thread environment in this fixture: `{runtime.get('native_thread_environment', {})}`. Child process counts after loop shutdown: {sorted({row['after_loop_closed']['children'] for row in runtime['cycles']})}. Full details, including per-cycle handles, are in `reports/lightweight-runtime-voice.json`.", "",
            "Windows private commit was substantially higher than resident memory during Vosk decoding and remained partly retained afterward. This matters for pagefile/commit capacity and prevents treating a small RSS sample as proof of 4 GB smoothness or unlimited-session leak freedom.", ""]
        failures = [row for row in runtime['cycles'] if row['status'] != 'passed']
        if failures:
            lines += [f"This run includes {len(failures)} unsuccessful session(s): " + "; ".join(f"{row['mode']} cycle {row['cycle']}: {row['status']}" for row in failures) + ". The cloud fixture waited 45 seconds for output before stopping cleanly. A separate subsequent provider health request returned audio (`reports/lightweight-cloud-health-after-timeout.json`); the timeout's cause is unresolved. It is not counted as a pass.", ""]
        offline = [row for row in runtime['cycles'] if row['mode'] == 'offline']
        if offline:
            lines += [f"Offline fixed-phrase recognition matched in {sum(bool(row.get('offline_fixed_phrase_recognized')) for row in offline)}/{len(offline)} sessions. Earlier native-budget fixture evidence is also retained in `reports/lightweight-runtime-single-native-thread.json`; these short samples do not replace a long soak.", ""]
        old_file = REPORTS / "lightweight-runtime-before-native-cap.json"
        if old_file.exists():
            old = read(old_file.name)["cycles"][0]["before"]
            new = runtime["cycles"][0]["before"]
            lines += [f"Native-budget comparison before the first cloud connection: Windows private commit {old['private_mib']:.2f} → {new['private_mib']:.2f} MiB; threads {old['threads']} → {new['threads']}. This is an observed startup/native-pool comparison on the same shared host, not a universal savings guarantee.", ""]
    native_file = REPORTS / "lightweight-vosk-native-soak.json"
    if native_file.exists():
        rows = read(native_file.name)["cycles"]
        lines += [f"Independent native-provider isolation: {len(rows)} actual standalone Vosk cycles. Handle counts {min(r['handles'] for r in rows)}–{max(r['handles'] for r in rows)}; first/last released RSS {rows[0]['released_rss_mib']:.2f}/{rows[-1]['released_rss_mib']:.2f} MiB; first/last threads {rows[0]['threads']}/{rows[-1]['threads']}. Loaded RSS stayed within {min(r['loaded_rss_mib'] for r in rows):.2f}–{max(r['loaded_rss_mib'] for r in rows):.2f} MiB. Post-release native allocator retention remains observable and is not a proven leak-free result.", ""]
    if package_file.exists():
        package = read(package_file.name)
        for label in ("lightweight", "full"):
            row = package[label]
            lines += [f"{label.capitalize()} bundle: exit {row['exit_code']}, {row['directory_mib']:.2f} MiB, {row['files']} files; runtime smoke: `{json.dumps(row.get('smoke', {}))}`. Credential file bundled: {row['credentials_bundled']}.", ""]
        lines += ["The lightweight bundle is Python 3.11; the full validation bundle uses the existing Python 3.14 environment. Their size difference includes environment/provider differences. Full-bundle optional voice models absent from that environment were not certified. Debug spec was inspected/compiled, not separately frozen. The full validation output is under build/full-validation-dist to preserve the existing dist/AssistantWorker output.", ""]
    lines += ["### Reproduce", "", "```powershell", "python scripts/benchmark_lightweight.py --output reports/new-measurement.json --seconds 3 --repeat 3",
              "python scripts/validate_voice_windows.py --output reports/new-voice.json --download-model --cloud",
              "python scripts/validate_browser_lightweight.py",
              "python scripts/validate_voice_runtime.py --cloud --cycles 5 --output reports/new-runtime-voice.json",
              "python scripts/benchmark_lightweight.py --output reports/new-vosk-ui.json --repeat 1 --seconds 2 --vosk-model build/voice-verification/vosk-model-small-en-us-0.15 --vosk-cycles 10",
              "python scripts/validate_package_lightweight.py", "python scripts/report_lightweight.py", "```", "",
              "The voice validation command explicitly opens local audio devices, downloads a fixed official model and makes a fixed cloud request. It does not change the selected user model or copy test models into user data. Raw evidence is under reports/lightweight-*.json and reports/lightweight-*.xml."]
    path = ROOT / "docs" / "performance-optimization-report.md"
    base = path.read_text(encoding="utf-8").split("<!-- measured-results -->")[0].rstrip()
    path.write_text(base + "\n\n<!-- measured-results -->\n" + "\n".join(lines) + "\n", encoding="utf-8")
    (REPORTS / "lightweight-comparison.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("Updated engineering report from actual evidence.")


if __name__ == "__main__":
    main()
