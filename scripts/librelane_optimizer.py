#!/usr/bin/env python3
"""
LibreLane Metrics Optimizer
Parses metrics.json, visualizes timing across corners, tracks run history,
and auto-tunes config.json to fix violations ranked by severity.

Usage:
  python3 scripts/librelane_optimizer.py --metrics runs/<timestamp>/final/metrics.json
  python3 scripts/librelane_optimizer.py --latest runs/
  python3 scripts/librelane_optimizer.py --latest runs/ --config config.json --run
  python3 scripts/librelane_optimizer.py --history runs/          # trend across all runs
"""

import json
import argparse
import subprocess
import shutil
import sys
import os
from pathlib import Path
from datetime import datetime
from copy import deepcopy

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    HAS_MPL = True
except ImportError:
    HAS_MPL = False

HISTORY_FILE = Path("librelane_run_history.json")

CORNERS = [
    ("nom_tt_025C_1v80", "tt", "typical", "25°C",  "1.80V"),
    ("nom_ss_100C_1v60", "ss", "slow",   "100°C", "1.60V"),
    ("nom_ff_n40C_1v95", "ff", "fast",   "−40°C", "1.95V"),
    ("min_tt_025C_1v80", "tt", "typical", "25°C",  "1.80V (min)"),
    ("min_ss_100C_1v60", "ss", "slow",   "100°C", "1.60V (min)"),
    ("min_ff_n40C_1v95", "ff", "fast",   "−40°C", "1.95V (min)"),
    ("max_tt_025C_1v80", "tt", "typical", "25°C",  "1.80V (max)"),
    ("max_ss_100C_1v60", "ss", "slow",   "100°C", "1.60V (max)"),
    ("max_ff_n40C_1v95", "ff", "fast",   "−40°C", "1.95V (max)"),
]

# All slow-slow corners for setup analysis
SS_CORNERS = ["nom_ss_100C_1v60", "min_ss_100C_1v60", "max_ss_100C_1v60"]
# All fast-fast corners for hold analysis (primary)
FF_CORNERS = ["nom_ff_n40C_1v95", "min_ff_n40C_1v95", "max_ff_n40C_1v95"]
# All corner keys for global hold analysis
ALL_CORNER_KEYS = [c[0] for c in CORNERS]


def load_metrics(path: str) -> dict:
    with open(path) as f:
        return json.load(f)


def get(m: dict, key: str, default=None):
    return m.get(key, default)


def find_latest_metrics(runs_dir: str) -> str | None:
    """Return the path to the most recent metrics.json under runs_dir/*/final/."""
    found = sorted(Path(runs_dir).glob("*/final/metrics.json"))
    return str(found[-1]) if found else None


def get_metrics_clock_period(metrics_path: str) -> float | None:
    """Return the CLOCK_PERIOD that was actually used to generate these metrics.

    Reads the last synthesis step config in the run directory, which is more
    reliable than resolved.json (which is overwritten on every librelane invocation).
    Falls back to None if not found.
    """
    run_dir = Path(metrics_path).parent.parent
    synth_dirs = sorted(run_dir.glob("*yosys-synthesis"), key=lambda p: p.name)
    if not synth_dirs:
        return None
    synth_config = synth_dirs[-1] / "config.json"
    if synth_config.exists():
        with open(synth_config) as f:
            return json.load(f).get("CLOCK_PERIOD")
    return None


# ─────────────────────────────────────────────
# SECTION 1: Parse & display metrics
# ─────────────────────────────────────────────

def fmt_ns(v):
    if v is None:
        return "N/A"
    color = "\033[92m" if v >= 0 else "\033[91m"
    return f"{color}{v:+.3f} ns\033[0m"


def fmt_int(v):
    if v is None:
        return "N/A"
    color = "\033[91m" if v > 0 else "\033[92m"
    return f"{color}{int(v)}\033[0m"


def print_header(title):
    print(f"\n\033[1m{'─'*60}\033[0m")
    print(f"\033[1m  {title}\033[0m")
    print(f"\033[1m{'─'*60}\033[0m")


def print_summary(m: dict):
    print_header("DESIGN SUMMARY")
    area   = get(m, "design__instance__area", 0)
    util   = get(m, "design__instance__utilization", 0)
    cells  = get(m, "design__instance__count__stdcell", 0)
    power  = get(m, "power__total", 0)
    wl     = get(m, "route__wirelength", 0)
    vias   = get(m, "route__vias", 0)
    drc    = get(m, "route__drc_errors", 0)
    lvs    = get(m, "design__lvs_error__count", 0)
    irdrop = get(m, "ir__drop__worst", 0)
    ant    = get(m, "antenna__violating__nets", 0)
    die    = get(m, "design__die__area", 0)
    fanout = get(m, "design__max_fanout_violation__count", 0) or 0

    rows = [
        ("Standard cells",    f"{cells:,}"),
        ("Cell area",         f"{area:,.0f} μm²"),
        ("Die area",          f"{die:,.0f} μm²  ({die/1e6:.2f} mm²)"),
        ("Utilization",       f"{util*100:.2f}%"),
        ("Total power",       f"{power*1000:.2f} mW"),
        ("Wirelength",        f"{wl:,.0f} μm  ({wl/1000:.1f} mm)"),
        ("Vias",              f"{vias:,}"),
        ("DRC errors",        "\033[92m0\033[0m" if drc == 0 else f"\033[91m{drc}\033[0m"),
        ("LVS errors",        "\033[92m0\033[0m" if lvs == 0 else f"\033[91m{lvs}\033[0m"),
        ("IR drop (worst)",   f"{irdrop*1000:.3f} mV"),
        ("Antenna viol. nets", "\033[91m{}\033[0m".format(ant) if ant > 0 else "\033[92m0\033[0m"),
        ("Max fanout viols",  "\033[91m{}\033[0m".format(fanout) if fanout > 0 else "\033[92m0\033[0m"),
    ]
    for label, val in rows:
        print(f"  {label:<28} {val}")


def print_timing_table(m: dict):
    print_header("TIMING — SETUP & HOLD BY CORNER")
    print(f"  {'Corner':<26} {'Type':<6} {'WS (ns)':<16} {'TNS (ns)':<16} {'Violations'}")
    print(f"  {'─'*26} {'─'*6} {'─'*16} {'─'*16} {'─'*10}")

    for corner_key, *_ in CORNERS:
        for analysis in ("setup", "hold"):
            ws  = get(m, f"timing__{analysis}__ws__corner:{corner_key}")
            tns = get(m, f"timing__{analysis}__tns__corner:{corner_key}")
            vio = get(m, f"timing__{analysis}_vio__count__corner:{corner_key}")
            if ws is None:
                continue
            label = corner_key[:26]
            print(f"  {label:<26} {analysis:<6} {fmt_ns(ws):<25} {fmt_ns(tns) if tns is not None else 'N/A':<25} {fmt_int(vio)}")


def print_signal_integrity(m: dict):
    print_header("SIGNAL INTEGRITY (SLEW / CAP / FANOUT)")
    print(f"  {'Corner':<30} {'Max Slew':<12} {'Max Cap':<12} {'Max Fanout'}")
    print(f"  {'─'*30} {'─'*12} {'─'*12} {'─'*12}")
    for corner_key, *_ in CORNERS:
        slew = get(m, f"design__max_slew_violation__count__corner:{corner_key}")
        cap  = get(m, f"design__max_cap_violation__count__corner:{corner_key}")
        fan  = get(m, f"design__max_fanout_violation__count__corner:{corner_key}")
        if slew is None and cap is None:
            continue
        print(f"  {corner_key:<30} {fmt_int(slew):<21} {fmt_int(cap):<21} {fmt_int(fan)}")


# ─────────────────────────────────────────────
# SECTION 2: Violation severity ranking
# ─────────────────────────────────────────────

def _suggest_ss_setup_fix(wns: float, base_period: float, config: dict = None) -> dict:
    """Compute a new CLOCK_PERIOD to close the worst-case ss setup gap.

    Uses the period that produced the metrics (base_period), NOT the current
    config value, to avoid compounding increases across failed iterations.
    If PL_RESIZER_HOLD_SLACK_MARGIN is set high, reset it — an over-aggressive
    hold margin inserts excess buffers that steal from setup slack.
    """
    new_period = round(base_period + abs(wns) * 1.2, 2)
    changes = {"CLOCK_PERIOD": new_period}
    current_margin = (config or {}).get("PL_RESIZER_HOLD_SLACK_MARGIN", 0.0)
    if current_margin > 0.15:
        changes["PL_RESIZER_HOLD_SLACK_MARGIN"] = 0.1
    return changes


def rank_violations(m: dict, config: dict = None, base_period: float = None) -> list[dict]:
    """
    Returns violations sorted by severity (worst first).
    Each entry: {severity, category, detail, fix, config_changes}
    """
    config = config or {}
    # Use base_period (period that produced the metrics) to avoid stacking across failed runs.
    # Fall back to config value if base_period not available.
    _base_period = base_period if base_period is not None else config.get("CLOCK_PERIOD", 10.0)
    issues = []

    # 1. Setup violations — check all ss corners, use worst WNS
    ss_vio_total = 0
    ss_wns_worst = 0.0
    worst_ss_corner = "nom_ss_100C_1v60"
    for sc in SS_CORNERS:
        vio = get(m, f"timing__setup_vio__count__corner:{sc}", 0) or 0
        wns = get(m, f"timing__setup__ws__corner:{sc}", 0) or 0.0
        ss_vio_total += vio
        if wns < ss_wns_worst:
            ss_wns_worst = wns
            worst_ss_corner = sc

    if ss_vio_total > 0:
        gap = abs(ss_wns_worst)
        suggested = _suggest_ss_setup_fix(ss_wns_worst, _base_period, config)
        extra_note = ""
        if "PL_RESIZER_HOLD_SLACK_MARGIN" in suggested:
            extra_note = (" PL_RESIZER_HOLD_SLACK_MARGIN is being reset to 0.1 ns — "
                         "the previous high value caused hold buffers to consume setup slack.")
        issues.append({
            "severity": 1,
            "category": "Setup (ss corners)",
            "detail": f"{ss_vio_total} total violations, worst WNS = {ss_wns_worst:.3f} ns ({worst_ss_corner})",
            "fix": (f"Increase CLOCK_PERIOD by at least {gap:.2f} ns (×1.2 margin applied). "
                    f"Suggested: {suggested['CLOCK_PERIOD']} ns. "
                    f"Requires re-synthesis to regenerate SDC constraints.{extra_note}"),
            "config_changes": suggested,
        })

    # 2. Antenna violations
    ant_nets = get(m, "antenna__violating__nets", 0) or 0
    if ant_nets > 0:
        ant_changes = {}
        if not config.get("RUN_ANTENNA_REPAIR", False):
            ant_changes["RUN_ANTENNA_REPAIR"] = True
            ant_desc = "Enable RUN_ANTENNA_REPAIR."
        else:
            # Repair is already on — lower GRT_ADJUSTMENT to reduce routing congestion
            GRT_MIN = 0.05
            current_grt = config.get("GRT_ADJUSTMENT", 0.2)
            new_grt = round(max(GRT_MIN, current_grt - 0.05), 2)
            if new_grt < current_grt:
                ant_changes["GRT_ADJUSTMENT"] = new_grt
                ant_desc = (
                    f"Antenna repair is enabled but {ant_nets} nets still violate. "
                    f"Reducing GRT_ADJUSTMENT {current_grt} → {new_grt} lowers routing congestion "
                    "so the antenna fixer has more room."
                )
            else:
                # Already at minimum — suggest structural changes instead
                ant_desc = (
                    f"Antenna repair is on and GRT_ADJUSTMENT is at its floor ({GRT_MIN}), "
                    f"but {ant_nets} nets still violate. "
                    "Try increasing DIE_AREA or lowering FP_CORE_UTIL to reduce routing density. "
                    "If the violation count is small, it may be acceptable for the target PDK."
                )
        issues.append({
            "severity": 2,
            "category": "Antenna violations",
            "detail": f"{ant_nets} nets, {get(m, 'antenna__violating__pins', 0)} pins",
            "fix": ant_desc,
            "config_changes": ant_changes,
        })

    # 3. Hold violations — check ALL corners, split by type
    hold_vio_total = 0
    hold_wns_worst = 0.0
    worst_hold_corner = None
    ss_hold_vio = 0
    ss_hold_wns_worst = 0.0
    for ck in ALL_CORNER_KEYS:
        vio = get(m, f"timing__hold_vio__count__corner:{ck}", 0) or 0
        wns = get(m, f"timing__hold__ws__corner:{ck}", 0) or 0.0
        hold_vio_total += vio
        if wns < hold_wns_worst:
            hold_wns_worst = wns
            worst_hold_corner = ck
        if ck in SS_CORNERS:
            ss_hold_vio += vio
            if wns < ss_hold_wns_worst:
                ss_hold_wns_worst = wns

    if hold_vio_total > 0:
        is_ss_dominant = ss_hold_vio > 0 and worst_hold_corner in SS_CORNERS
        if is_ss_dominant:
            # SS corner hold violations mean setup slack is too tight to insert hold buffers.
            # Compute required extra setup headroom from the violation size directly.
            # Use _base_period (the period that produced the metrics) to avoid stacking
            # if the config was already updated but a run hasn't completed yet.
            ss_setup_wns = min(
                get(m, f"timing__setup__ws__corner:{sc}", 0) or 0.0
                for sc in SS_CORNERS
            )
            # Need: extra period >= abs(hold deficit) - current setup slack + safety margin
            extra_needed = abs(ss_hold_wns_worst) - ss_setup_wns + 0.2
            new_period = round(_base_period + max(extra_needed, 0.3), 2)
            # Margin = just enough to close the gap plus a small buffer (computed fresh each time)
            new_margin = round(abs(ss_hold_wns_worst) + 0.1, 3)
            issues.append({
                "severity": 3,
                "category": "Hold (ss corners — setup/hold conflict)",
                "detail": (f"{hold_vio_total} violation(s), worst WNS = {hold_wns_worst:.3f} ns ({worst_hold_corner}). "
                           f"SS setup slack is only {ss_setup_wns:+.3f} ns — no room for hold buffers."),
                "fix": (f"Increase CLOCK_PERIOD to {new_period} ns to give the ss corner more setup headroom "
                        "so the hold resizer can insert buffers without violating setup. "
                        "Also set PL_RESIZER_HOLD_SLACK_MARGIN."),
                "config_changes": {
                    "CLOCK_PERIOD": new_period,
                    "RUN_POST_CTS_RESIZER_TIMING": True,
                    "PL_RESIZER_HOLD_SLACK_MARGIN": new_margin,
                },
            })
        else:
            # FF corner hold violations: increase margin directly (computed fresh from violation size)
            new_margin = round(abs(hold_wns_worst) + 0.1, 3)
            issues.append({
                "severity": 3,
                "category": "Hold (ff corners)",
                "detail": f"{hold_vio_total} violation(s), worst WNS = {hold_wns_worst:.3f} ns ({worst_hold_corner})",
                "fix": "Increase PL_RESIZER_HOLD_SLACK_MARGIN to give hold-buffer insertion more margin.",
                "config_changes": {
                    "RUN_POST_CTS_RESIZER_TIMING": True,
                    "PL_RESIZER_HOLD_SLACK_MARGIN": new_margin,
                },
            })

    # 4. Max slew violations (tt corner)
    slew_tt = get(m, "design__max_slew_violation__count__corner:nom_tt_025C_1v80", 0) or 0
    if slew_tt > 0:
        current_pct = config.get("DESIGN_REPAIR_MAX_SLEW_PCT", 20)
        issues.append({
            "severity": 4,
            "category": "Max slew (tt corner)",
            "detail": f"{slew_tt} violations",
            "fix": "Increase DESIGN_REPAIR_MAX_SLEW_PCT to allow more aggressive buffering.",
            "config_changes": {"DESIGN_REPAIR_MAX_SLEW_PCT": min(current_pct + 10, 50)},
        })

    # 5. Max cap violations (tt corner)
    cap_tt = get(m, "design__max_cap_violation__count__corner:nom_tt_025C_1v80", 0) or 0
    if cap_tt > 0:
        current_pct = config.get("DESIGN_REPAIR_MAX_CAP_PCT", 20)
        issues.append({
            "severity": 5,
            "category": "Max cap (tt corner)",
            "detail": f"{cap_tt} violations",
            "fix": "Increase DESIGN_REPAIR_MAX_CAP_PCT.",
            "config_changes": {"DESIGN_REPAIR_MAX_CAP_PCT": min(current_pct + 10, 50)},
        })

    # 6. Max fanout violations (tt corner)
    fanout_tt = get(m, "design__max_fanout_violation__count__corner:nom_tt_025C_1v80", 0) or 0
    if fanout_tt > 0:
        issues.append({
            "severity": 6,
            "category": "Max fanout (tt corner)",
            "detail": f"{fanout_tt} violations",
            "fix": "Add MAX_FANOUT_CONSTRAINT to cap net fanout during synthesis.",
            "config_changes": {"MAX_FANOUT_CONSTRAINT": 16},
        })

    issues.sort(key=lambda x: x["severity"])
    return issues


def print_violations(issues: list[dict]):
    print_header("VIOLATIONS — RANKED BY SEVERITY")
    if not issues:
        print("  \033[92m✓ No violations found.\033[0m")
        return
    sev_colors = ["\033[91m", "\033[91m", "\033[93m", "\033[93m", "\033[93m", "\033[93m"]
    for i, issue in enumerate(issues, 1):
        color = sev_colors[min(i - 1, len(sev_colors) - 1)]
        print(f"\n  {color}[{i}] {issue['category']}\033[0m")
        print(f"      Detail : {issue['detail']}")
        print(f"      Fix    : {issue['fix']}")
        print(f"      Config : {json.dumps(issue['config_changes'])}")


# ─────────────────────────────────────────────
# SECTION 3: Config auto-tuner
# ─────────────────────────────────────────────

def load_config(path: str) -> dict:
    with open(path) as f:
        return json.load(f)


def apply_fixes(config: dict, issues: list[dict]) -> tuple[dict, int]:
    """Merge all suggested config changes into a copy of the current config.

    Returns (new_config, changes_made) where changes_made is the count of
    parameters that were actually updated.
    """
    new_config = deepcopy(config)
    changes_made = 0
    for issue in issues:
        for k, v in issue["config_changes"].items():
            old = new_config.get(k)
            # CLOCK_PERIOD must only ever increase — tightening would worsen setup violations
            if k == "CLOCK_PERIOD" and old is not None and isinstance(v, (int, float)):
                if v <= old:
                    print(f"  \033[90m  {k}: keeping {old} (suggested {v} would not help)\033[0m")
                    continue
            new_config[k] = v
            if old != v:
                print(f"  \033[93m  {k}: {old!r} → {v!r}\033[0m")
                changes_made += 1
    return new_config, changes_made


def backup_and_write_config(config: dict, config_path: str):
    p = Path(config_path)
    backup = p.with_suffix(f".backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json")
    shutil.copy(p, backup)
    print(f"  Backed up original config to: {backup}")
    with open(p, "w") as f:
        json.dump(config, f, indent=2)
    print(f"  Written updated config to: {p}")


NIX_SHELL = os.path.expanduser("~/librelane/shell.nix")


def run_librelane(config_path: str, from_step: str = None):
    inner = ["librelane"]
    if from_step:
        inner += ["--from", from_step]
    inner += ["--last-run", config_path]
    # Wrap in nix-shell (without --pure so pipx-installed librelane stays in PATH,
    # but nix-provided yosys/openroad take precedence).
    if os.path.exists(NIX_SHELL):
        cmd = ["nix-shell", NIX_SHELL, "--run", " ".join(inner)]
    else:
        cmd = inner
    launch_str = " ".join(cmd)
    print(f"\n  \033[1mLaunching: {launch_str}\033[0m\n", flush=True)
    # Use sys.stdout/stderr directly so output is not swallowed by any parent pipe
    result = subprocess.run(cmd, stdout=sys.stdout, stderr=sys.stderr)
    return result.returncode


def determine_resume_step(issues: list[dict]) -> str | None:
    """Pick the earliest step needed to fix all violations.

    CLOCK_PERIOD changes require re-synthesis because the SDC timing constraints
    are generated from it and are baked into the synthesis artifacts.
    """
    if not issues:
        return None
    # If any fix changes CLOCK_PERIOD, must restart from synthesis regardless of what else changed
    clock_changed = any("CLOCK_PERIOD" in issue.get("config_changes", {}) for issue in issues)
    if clock_changed:
        return "Yosys.Synthesis"
    top = issues[0]["category"]
    if "Antenna" in top:
        return "OpenROAD.GlobalRouting"
    if "Hold" in top:
        return "OpenROAD.ResizerTimingPostCTS"
    return "OpenROAD.ResizerTimingPostCTS"


# ─────────────────────────────────────────────
# SECTION 4: Run history tracking
# ─────────────────────────────────────────────

def extract_key_metrics(m: dict, run_tag: str) -> dict:
    return {
        "run_tag":       run_tag,
        "timestamp":     datetime.now().isoformat(),
        "setup_ws_tt":   get(m, "timing__setup__ws__corner:nom_tt_025C_1v80"),
        "hold_ws_tt":    get(m, "timing__hold__ws__corner:nom_tt_025C_1v80"),
        "setup_ws_ss":   get(m, "timing__setup__ws__corner:nom_ss_100C_1v60"),
        "setup_vio_ss":  get(m, "timing__setup_vio__count__corner:nom_ss_100C_1v60"),
        "setup_vio_tt":  get(m, "timing__setup_vio__count__corner:nom_tt_025C_1v80"),
        "hold_vio_ff":   get(m, "timing__hold_vio__count__corner:max_ff_n40C_1v95"),
        "power_mw":      (get(m, "power__total") or 0) * 1000,
        "cell_area":     get(m, "design__instance__area"),
        "utilization":   get(m, "design__instance__utilization"),
        "antenna_nets":  get(m, "antenna__violating__nets"),
        "slew_vio_tt":   get(m, "design__max_slew_violation__count__corner:nom_tt_025C_1v80"),
        "cap_vio_tt":    get(m, "design__max_cap_violation__count__corner:nom_tt_025C_1v80"),
        "fanout_vio_tt": get(m, "design__max_fanout_violation__count__corner:nom_tt_025C_1v80"),
        "drc_errors":    get(m, "route__drc_errors"),
        "lvs_errors":    get(m, "design__lvs_error__count"),
        "wirelength":    get(m, "route__wirelength"),
    }


def save_to_history(entry: dict):
    history = []
    if HISTORY_FILE.exists():
        with open(HISTORY_FILE) as f:
            history = json.load(f)
    history.append(entry)
    with open(HISTORY_FILE, "w") as f:
        json.dump(history, f, indent=2)
    print(f"  Run saved to history: {HISTORY_FILE} ({len(history)} total runs)")


def load_history() -> list[dict]:
    if not HISTORY_FILE.exists():
        print(f"  No history file found at {HISTORY_FILE}")
        return []
    with open(HISTORY_FILE) as f:
        return json.load(f)


def print_history(history: list[dict]):
    print_header(f"RUN HISTORY ({len(history)} runs)")
    if not history:
        return
    header  = f"  {'Run':<30} {'Setup WS tt':>12} {'Hold WS tt':>11} "
    header += f"{'Setup WS ss':>12} {'SS Vio':>7} {'Power mW':>9} {'Ant':>5} {'DRC':>5}"
    print(header)
    print("  " + "─" * 95)
    for r in history:
        tag  = (r.get("run_tag") or "")[:28]
        sws  = f"{r['setup_ws_tt']:+.3f}" if r.get("setup_ws_tt") is not None else "N/A"
        hws  = f"{r['hold_ws_tt']:+.3f}"  if r.get("hold_ws_tt")  is not None else "N/A"
        ssws = f"{r['setup_ws_ss']:+.3f}" if r.get("setup_ws_ss") is not None else "N/A"
        vio  = str(r.get("setup_vio_ss") or 0)
        pwr  = f"{r['power_mw']:.1f}"     if r.get("power_mw")    is not None else "N/A"
        ant  = str(r.get("antenna_nets") or 0)
        drc  = str(r.get("drc_errors")  or 0)
        print(f"  {tag:<30} {sws:>12} {hws:>11} {ssws:>12} {vio:>7} {pwr:>9} {ant:>5} {drc:>5}")


# ─────────────────────────────────────────────
# SECTION 5: Matplotlib charts
# ─────────────────────────────────────────────

def plot_corner_comparison(m: dict, out_path: str = "corner_timing.png"):
    corners_plot = [
        ("nom_ff_n40C_1v95", "ff −40°C 1.95V"),
        ("nom_tt_025C_1v80", "tt  25°C 1.80V"),
        ("nom_ss_100C_1v60", "ss 100°C 1.60V"),
        ("max_ss_100C_1v60", "ss 100°C 1.60V(max)"),
    ]
    setup_ws, hold_ws, labels = [], [], []
    for key, label in corners_plot:
        setup_ws.append(get(m, f"timing__setup__ws__corner:{key}", 0) or 0)
        hold_ws.append(get(m, f"timing__hold__ws__corner:{key}", 0) or 0)
        labels.append(label)

    x = range(len(labels))
    fig, ax = plt.subplots(figsize=(10, 4))
    bars1 = ax.bar([i - 0.2 for i in x], setup_ws, width=0.35, label="Setup WS",
                   color=["#1D9E75" if v >= 0 else "#E24B4A" for v in setup_ws])
    bars2 = ax.bar([i + 0.2 for i in x], hold_ws,  width=0.35, label="Hold WS",
                   color=["#1D9E75" if v >= 0 else "#E24B4A" for v in hold_ws])
    ax.axhline(0, color="black", linewidth=0.8, linestyle="--")
    ax.set_xticks(list(x))
    ax.set_xticklabels(labels, fontsize=9, rotation=10)
    ax.set_ylabel("Worst slack (ns)")
    ax.set_title("Setup & Hold worst slack by PVT corner")
    ax.legend()
    for bar in list(bars1) + list(bars2):
        h = bar.get_height()
        ax.text(bar.get_x() + bar.get_width() / 2, h + (0.05 if h >= 0 else -0.15),
                f"{h:+.2f}", ha="center", va="bottom", fontsize=8)
    plt.tight_layout()
    plt.savefig(out_path, dpi=150)
    plt.close()
    print(f"  Chart saved: {out_path}")


def plot_history_trend(history: list[dict], out_path: str = "run_trend.png"):
    if len(history) < 2:
        print("  Need at least 2 runs for trend chart.")
        return
    tags  = [r.get("run_tag", f"run{i}")[:16] for i, r in enumerate(history)]
    setup = [r.get("setup_ws_tt") or 0 for r in history]
    hold  = [r.get("hold_ws_tt")  or 0 for r in history]
    power = [r.get("power_mw")    or 0 for r in history]
    ant   = [r.get("antenna_nets") or 0 for r in history]

    fig, axes = plt.subplots(2, 2, figsize=(12, 7))
    fig.suptitle("LibreLane run history trends", fontsize=13)

    def sparkline(ax, data, title, ylabel, threshold=None):
        ax.plot(data, marker="o", color="#378ADD", linewidth=1.5)
        if threshold is not None:
            ax.axhline(threshold, color="red", linestyle="--", linewidth=0.8)
        ax.set_title(title, fontsize=10)
        ax.set_ylabel(ylabel, fontsize=9)
        ax.set_xticks(range(len(tags)))
        ax.set_xticklabels(tags, rotation=25, fontsize=7)
        for i, v in enumerate(data):
            ax.annotate(f"{v:.2f}", (i, v), textcoords="offset points",
                        xytext=(0, 6), ha="center", fontsize=7)

    sparkline(axes[0][0], setup, "Setup slack (tt corner)", "ns", threshold=0)
    sparkline(axes[0][1], hold,  "Hold slack (tt corner)",  "ns", threshold=0)
    sparkline(axes[1][0], power, "Total power",             "mW")
    sparkline(axes[1][1], ant,   "Antenna violations",      "nets", threshold=0)

    plt.tight_layout()
    plt.savefig(out_path, dpi=150)
    plt.close()
    print(f"  Trend chart saved: {out_path}")


def plot_slew_cap_bar(m: dict, out_path: str = "slew_cap.png"):
    corners_plot = [
        ("nom_ff_n40C_1v95", "ff"),
        ("nom_tt_025C_1v80", "tt"),
        ("nom_ss_100C_1v60", "ss"),
        ("max_ss_100C_1v60", "ss(max)"),
    ]
    slew   = [get(m, f"design__max_slew_violation__count__corner:{k}",   0) or 0 for k, _ in corners_plot]
    cap    = [get(m, f"design__max_cap_violation__count__corner:{k}",    0) or 0 for k, _ in corners_plot]
    fanout = [get(m, f"design__max_fanout_violation__count__corner:{k}", 0) or 0 for k, _ in corners_plot]
    labels = [lbl for _, lbl in corners_plot]

    x = range(len(labels))
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.bar([i - 0.27 for i in x], slew,   width=0.25, label="Max Slew",   color="#BA7517")
    ax.bar([i        for i in x], cap,    width=0.25, label="Max Cap",    color="#533AB7")
    ax.bar([i + 0.27 for i in x], fanout, width=0.25, label="Max Fanout", color="#1D7D3A")
    ax.set_xticks(list(x))
    ax.set_xticklabels(labels)
    ax.set_ylabel("Violation count")
    ax.set_title("Max slew, cap & fanout violations by corner")
    ax.legend()
    plt.tight_layout()
    plt.savefig(out_path, dpi=150)
    plt.close()
    print(f"  Chart saved: {out_path}")


# ─────────────────────────────────────────────
# SECTION 6: Scan runs/ directory for history
# ─────────────────────────────────────────────

def scan_runs_directory(runs_dir: str) -> list[dict]:
    runs_path = Path(runs_dir)
    found = sorted(runs_path.glob("*/final/metrics.json"))
    if not found:
        print(f"  No metrics.json files found under {runs_dir}")
        return []
    print(f"  Found {len(found)} run(s). Importing into history...")
    history = []
    if HISTORY_FILE.exists():
        with open(HISTORY_FILE) as f:
            history = json.load(f)
    existing_tags = {r["run_tag"] for r in history}
    added = 0
    for mpath in found:
        tag = mpath.parts[-3]
        if tag in existing_tags:
            continue
        entry = extract_key_metrics(load_metrics(str(mpath)), tag)
        history.append(entry)
        added += 1
    history.sort(key=lambda r: r.get("timestamp", ""))
    with open(HISTORY_FILE, "w") as f:
        json.dump(history, f, indent=2)
    print(f"  Added {added} new run(s) to history.")
    return history


# ─────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="LibreLane metrics optimizer")
    parser.add_argument("--metrics", help="Path to metrics.json")
    parser.add_argument("--latest",  metavar="RUNS_DIR",
                        help="Auto-find the most recent metrics.json under RUNS_DIR (e.g. runs/)")
    parser.add_argument("--config",  help="Path to config.json (required for auto-tune)")
    parser.add_argument("--run",     action="store_true",
                        help="Auto-edit config and launch LibreLane after analysis")
    parser.add_argument("--history", metavar="RUNS_DIR",
                        help="Scan a runs/ directory and show trend history")
    parser.add_argument("--no-charts", action="store_true",
                        help="Skip matplotlib chart generation")
    parser.add_argument("--run-tag", default=None,
                        help="Tag for this run in history (default: derived from path)")
    args = parser.parse_args()

    if not HAS_MPL and not args.no_charts:
        print("  [info] matplotlib not found — install with: pip install matplotlib")
        print("         Charts will be skipped. Use --no-charts to suppress this message.\n")

    # History-only mode
    if args.history and not args.metrics and not args.latest:
        history = scan_runs_directory(args.history)
        if history:
            print_history(history)
            if HAS_MPL and not args.no_charts:
                plot_history_trend(history, "run_trend.png")
        return

    # Auto-find latest metrics
    if args.latest and not args.metrics:
        latest = find_latest_metrics(args.latest)
        if not latest:
            print(f"  \033[91mError: no metrics.json found under {args.latest}\033[0m")
            sys.exit(1)
        args.metrics = latest
        print(f"  Using latest metrics: {args.metrics}")

    if not args.metrics:
        parser.print_help()
        sys.exit(1)

    # Load config early so rank_violations can read current parameter values
    config = {}
    if args.config:
        config = load_config(args.config)

    m = load_metrics(args.metrics)
    parts = Path(args.metrics).parts
    run_tag = args.run_tag or (parts[-3] if len(parts) >= 3 else datetime.now().strftime("run_%Y%m%d_%H%M%S"))

    # Find the clock period that actually produced these metrics (avoids stacking on failed runs)
    base_period = get_metrics_clock_period(args.metrics)
    if base_period is not None:
        print(f"  Metrics clock period (from synthesis step): {base_period} ns")

    print_summary(m)
    print_timing_table(m)
    print_signal_integrity(m)

    issues = rank_violations(m, config, base_period=base_period)
    print_violations(issues)

    if HAS_MPL and not args.no_charts:
        print_header("GENERATING CHARTS")
        plot_corner_comparison(m, "corner_timing.png")
        plot_slew_cap_bar(m, "slew_cap.png")

    print_header("SAVING TO HISTORY")
    save_to_history(extract_key_metrics(m, run_tag))

    if args.history:
        history = scan_runs_directory(args.history)
        if history and HAS_MPL and not args.no_charts:
            plot_history_trend(history, "run_trend.png")

    # Auto-tune & run
    if args.run:
        if not args.config:
            print("\n  \033[91mError: --config required when using --run\033[0m")
            sys.exit(1)
        if not issues:
            print("\n  \033[92mNo violations to fix. Nothing to change.\033[0m")
            sys.exit(0)

        print_header("AUTO-TUNING CONFIG")
        new_config, changes_made = apply_fixes(config, issues)

        if changes_made == 0:
            print("\n  \033[93mNo config changes available for the remaining violations.\033[0m")
            print("  These violations require structural changes rather than parameter tuning:")
            for issue in issues:
                print(f"    • {issue['category']}: {issue['fix']}")
            print("\n  Skipping librelane rerun — running the same config again won't help.")
            sys.exit(0)

        backup_and_write_config(new_config, args.config)

        resume_step = determine_resume_step(issues)
        print(f"\n  Resuming from: {resume_step}")
        rc = run_librelane(args.config, from_step=resume_step)
        sys.exit(rc)


if __name__ == "__main__":
    main()
