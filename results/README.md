# Results

Data from the five experiments. E1, E2, E3 and E5 were measured on AWS (3 x t3.large, three runs per
setup). E4 is an offline replay through the real voter.

| Experiment | Question |
| --- | --- |
| E1 | How quickly does the emergency service (C1) reach full capacity (10 ready pods)? |
| E2 | How many requests are answered within 0.5 s during the surge? |
| E3 | How much work do paused jobs lose, and how soon are they running again? |
| E4 | How many false alarms does the 2-of-3 vote avoid? |
| E5 | What happens when the active controller is killed mid-crisis? |

## Setups compared

All four use the same workloads, load and cool-down (autoscaler scale-down window of 60 s,
`LIFEBOAT_CALM_MINUTES=1`). `scripts/run_experiment.py` configures them.

| Setup | Autoscaler (HPA) | Lifeboat | Reserved capacity |
| --- | --- | --- | --- |
| `B0` | Yes: CPU target 70%, 2 to 20 pods | Off | None |
| `B1` | Yes | Off | 2 placeholder pods |
| `B2` | No | Reacts to measured slowness only (`LIFEBOAT_EARLY_WARNING=false`) | 2 placeholder pods |
| `lifeboat` | No | Full | 2 placeholder pods |

Never run the autoscaler next to Lifeboat: both would set the number of C1 pods.

## Files

| File | Made by | Columns |
| --- | --- | --- |
| `e1_e2_summary.csv` | `scripts/run_experiment.py` | `setup`, `run`; `e1_surge_to_capacity_s` (from the surge at t = 150 s until C1 has 10 ready pods; negative means ready before the surge, empty means never); `alert_to_ready_s` (first level change until all planned C1 pods are ready); `c1_ready_at_surge`; `c1_served_pct`, `p50_ms`, `p95_ms` (during the surge; served means status 200 within 0.5 s); `c2_served_pct` |
| `runs/<setup>-<run>/timeline.csv` | same | One row per second: `t`, `c1_ready`, `c1_spec`, `level`, `plan_steps`, `c3_suspend`, `c3_active`, `c4_suspend`, `c4_active`, `placeholder_ready`. The raw `locust.log` and `e3.log` are in the same folder |
| `e3_work_saved.csv` | same | `setup`, `run`, `workload`; `progress_lost_s` (work redone after resuming); `restore_s` (from the end of the crisis until the job runs again) |
| `e4_alerts.csv` | `scripts/export_e4.py` | `scenario`, `true_crisis`, `voter` (`naive` trusts any one source, `lifeboat` needs 2 of 3), `peak_level`, `false_l2_alarms`, `false_l2_s`, `missed`, `flips` |
| `e5_crash.csv` | `scripts/e5_crash_test.py` | `test`, `run`, `takeover_s`; plan steps in total, left half done and mismatched (target 0); `takeover_increment` (at least 1); level and steps before and after; `plan_kept`; Lifeboat CPU and memory |
| `figures/` | `scripts/plot_results.py` | Charts drawn from the files above |
| `aws_evidence/` | `scripts/aws/evidence.sh` | State of the AWS cluster during the runs |
| `p6/`, `p6_live/` | `scripts/demo_p6.py`, `scripts/p6_live_check.py` | Forecast tuning and a live monitoring check |
| `model/e1_e2_model.csv` | `scripts/run_p5_baseline.py` | A prediction made before the AWS runs, not a measurement |

## Repeat the experiments

On a running cluster (see [docs/CLUSTER.md](../docs/CLUSTER.md)):

```bash
make experiment RUNS=3                       # E1, E2 and E3 for all four setups (about 2.5 hours)
python scripts/e5_crash_test.py --runs 3     # E5, while `make demo` is at level 2 or 3
python scripts/export_e4.py                  # E4, no cluster needed
python scripts/plot_results.py               # redraw the figures
```
