# matmul-accelerator — Matrix Multiply Accelerator

A parameterized, AXI-Stream matrix-matrix multiplier (`MMM`) written in SystemVerilog and hardened to GDS with [LibreLane](https://github.com/librelane/librelane) on the SkyWater sky130 PDK. The repo also includes `scripts/librelane_optimizer.py`, a Python tool that reads a run's metrics, ranks timing and signal-integrity violations, tunes `config.json`, and reruns the flow.

## Repository layout

```
.
├── rtl/                     SystemVerilog sources
│   ├── MMM.sv
│   ├── input_mems.sv
│   ├── Pipelined_MAC.sv
│   └── fifo.sv
├── scripts/                 Flow and analysis helpers
│   ├── librelane_optimizer.py
│   └── *.sh
├── config.json              LibreLane configuration
├── librelane_run_history.json
└── runs/                    LibreLane outputs (not committed)
```

## Hardware

`MMM` computes **C = A × B**, where A is M×K, B is K×N and K ≤ MAXK, all chosen at runtime. The default parameters are 12-bit signed inputs, 32-bit saturating outputs, M = 7, N = 9 and MAXK = 8.

```mermaid
flowchart LR
    IN([AXI-Stream in<br/>TDATA / TVALID / TUSER])

    subgraph MMM["MMM (top)"]
        direction LR
        subgraph IM["input_mems"]
            FSM1["Load FSM<br/>start → A → B → loaded"]
            MA[("memA<br/>M·MAXK words")]
            MB[("memB<br/>MAXK·N words")]
        end
        CTRL["Control FSM<br/>mem → compute → outfifo<br/>(m, n, k counters)"]
        MAC["mac_pipe<br/>pipelined multiply +<br/>saturating accumulate"]
        FIFO["fifo_out<br/>depth N, dual-port RAM"]
    end

    OUT([AXI-Stream out<br/>TDATA / TVALID])

    IN --> FSM1
    FSM1 --> MA & MB
    FSM1 -- matrices_loaded, K --> CTRL
    CTRL -- A_addr = m·K + k<br/>B_addr = N·k + n --> MA & MB
    MA -- A_data --> MAC
    MB -- B_data --> MAC
    CTRL -- valid_input, clear_acc --> MAC
    MAC -- C[m][n] --> FIFO
    CTRL -- wr_en --> FIFO
    FIFO -- capacity --> CTRL
    CTRL -- compute_finished --> FSM1
    FIFO --> OUT
```

| File | Module(s) | Role |
|---|---|---|
| `rtl/MMM.sv` | `MMM` | Top level. A three-state FSM (`mem` → `compute` → `outfifo`) steps through every (m, n) output, runs K MAC cycles for each one, then writes the result to the output FIFO. |
| `rtl/input_mems.sv` | `input_mems`, `memory` | Takes in A and then B over AXI-Stream and stores them in two single-port memories. `TUSER[0]` (`newA`) set to 0 skips loading A, so A is reused with a new B. `TUSER[K_BITS:1]` carries K. |
| `rtl/Pipelined_MAC.sv` | `mac_pipe` | Two-stage multiply-accumulate (a registered product, then an add). Overflow saturates at the signed 32-bit limits. |
| `rtl/fifo.sv` | `fifo_out`, `memory_dual_port` | Circular output buffer of depth N that drives the output AXI-Stream with back-pressure (`TREADY`). |

### Input protocol

1. Set `TUSER = {K, newA}` and stream the A elements in row-major order (M·K beats), then the B elements in row-major order (K·N beats). With `newA = 0`, send only B.
2. `INPUT_TREADY` goes low while the multiply runs. The M·N results come out of `OUTPUT_TDATA` in row-major order.

## Physical design flow

```mermaid
flowchart LR
    RTL[SystemVerilog RTL] --> CFG[config.json]
    CFG --> LL["LibreLane<br/>(Yosys → OpenROAD → Magic/KLayout)"]
    LL --> RUNS["runs/RUN_*/<br/>metrics.json, GDS, reports"]
    RUNS --> OPT["scripts/librelane_optimizer.py<br/>rank violations · auto-tune"]
    OPT -- backup + patched config --> CFG
    OPT --> HIST[(librelane_run_history.json)]
    OPT --> PNG[charts: corner_timing / slew_cap / run_trend]
```

The optimizer checks setup slack at the slow corners (ss, 100 °C, 1.60 V), hold slack at the fast corners (ff, −40 °C, 1.95 V), and slew, capacitance and fanout violations. It then adjusts settings such as `CLOCK_PERIOD`, the repair margins and the resizer options, and picks which LibreLane step to resume from.

### Latest results (`RUN_2026-05-05_21-24-17`)

| Metric | Value |
|---|---|
| Clock period | 21.79 ns (~46 MHz) |
| Setup WNS (tt / ss) | +12.19 ns / +3.35 ns |
| Hold WNS (tt) | +0.34 ns |
| Setup / hold violations | 0 / 0 |
| DRC / LVS errors | 0 / 0 |
| Power | 16.9 mW |
| Cell area | 240,902 µm² (2500 × 2500 µm die) |
| Remaining | 4 slew, 3 cap, 16 fanout violations (tt); 33 antenna nets |

## Usage

These scripts expect LibreLane's nix shell at `~/librelane/shell.nix`. You can run them from any directory, because each one switches to the repo root first.

| Script | What it does |
|---|---|
| `scripts/run.sh` | Full LibreLane run from scratch |
| `scripts/analyze.sh` | Print the latest run's violations ranked by severity (read-only) |
| `scripts/optimize.sh` | Analyze, patch `config.json` (with a backup), and resume LibreLane from the right step |
| `scripts/charts.sh` | Regenerate the three PNG charts |
| `scripts/history.sh` | Print the run-history table and the trend chart |
| `scripts/lastrun.sh` | Open the latest GDS in KLayout |

Run outputs go to `runs/` and are not committed.
