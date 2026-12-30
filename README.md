# Lifeboat

[![CI](https://github.com/colossalcap/lifeboat/actions/workflows/ci.yml/badge.svg)](https://github.com/colossalcap/lifeboat/actions/workflows/ci.yml)

**A Kubernetes controller that makes room for emergency services before a traffic surge arrives.**

When a flash flood hits, emergency websites get a surge of visitors while sharing a cluster with
analytics jobs and backups. Kubernetes only reacts once those websites are already overloaded.
Lifeboat acts on early warnings instead: it combines public flood alerts, rainfall readings and a
traffic forecast, then pauses less important work so the emergency service can scale up in time.
Paused jobs save their progress first and resume when the crisis is over.

Built with Python, Kubernetes (k3s), Prometheus, Grafana and Amazon S3, and measured on a
three-server cluster on AWS.

## Results

Each setup faced the same 20x traffic surge three times. The flood warning came 60 seconds before
the surge, and only the full version of Lifeboat acts on it. Values are averages over the three runs.

| Setup | Emergency pods ready when the surge began | Time to full capacity | Emergency requests answered within 0.5 s |
| --- | ---: | ---: | ---: |
| Kubernetes autoscaling and pod priority (B0) | 2 | 163 s | 3,117 (33%) |
| B0 with spare capacity reserved (B1) | 2 | 170 s\* | 2,728 (29%) |
| Lifeboat without early warnings (B2) | 2 | 97 s | 7,074 (47%) |
| **Lifeboat** | **7** | **77 s** | **7,698 (47%)** |

\* One of the three B1 runs never reached full capacity, so this is the average of the other two.

- **Faster recovery:** Lifeboat reached full capacity in under half the time of standard
  autoscaling and answered about 2.5 times as many emergency requests on time.
- **Value of the warning:** early warnings saved a further 20 seconds compared with Lifeboat reacting
  on its own. Most of the gain in requests answered comes from freeing capacity quickly.
- **No lost work:** paused analytics and backup jobs resumed exactly where they stopped.
- **Survives a crash:** when the active controller was killed mid-crisis, the standby took over
  in 13 to 22 seconds and kept the plan, in all three tests.
- **Fewer false alarms:** in offline replays of three non-emergency scenarios, requiring two
  sources to agree gave no false emergencies. Trusting any single source gave six.

![Emergency pods ready over time for each setup. Lifeboat reaches seven pods before the surge starts.](results/figures/e1_timeline.png)

The raw data and the meaning of every column are in [results/](results/README.md).

## How it works

![Three warning sources vote on an alert level, the planner decides what to pause, and the active executor carries out the plan while a standby waits.](docs/report/architecture.png)

1. **Sense.** Three sources report a level: flood alerts from PUB, rainfall from NEA (both from
   data.gov.sg), and a forecast of the cluster's own traffic. Every reading is signed and expires.
2. **Vote.** One source is enough for a cautious first step. An emergency needs two of the three.
3. **Plan.** The planner picks the work that frees the most room for the least lost progress.
4. **Act.** The plan is saved in etcd before anything changes. Two controller replicas run at
   once, so if the active one crashes, the standby finishes the same plan.

Workloads are labelled by importance, from C1 (emergency service) to C4 (backups):

| Level | Trigger | What Lifeboat does |
| --- | --- | --- |
| 0 Normal | No warnings | Nothing |
| 1 Watch | One source reports a warning | Pauses backups (C4) that are not overdue and adds emergency capacity (C1) |
| 2 Emergency | Two of three sources agree | Scales C1 for the expected surge, releases reserved capacity, and pauses analytics (C3) if more room is needed |
| 3 Critical | C1 is measurably slow or its pods cannot be placed | Pauses all C3 and C4 work and turns off extra features in the citizen portal (C2) |

Lifeboat steps down one level at a time after a calm period (5 minutes by default), restoring each
workload to its original settings.

## My contribution

I built the cluster side of this five-person project:

- the three-server k3s setup, on a laptop and on AWS, with one-command deployment
- secrets handling and the live flood and rainfall feeds
- the CI pipeline and the redesigned Grafana dashboard
- the scripts that ran the AWS experiments
- fixes across the controller for bugs found on real clusters

This repository is my copy, with the full commit history. The team repository is
[aarrcane/lifeboat](https://github.com/aarrcane/lifeboat), where the submitted version is tagged
`v1.0-submission`.

## Getting started

### Run the tests

You only need Python 3.12.

```bash
git clone https://github.com/colossalcap/lifeboat && cd lifeboat
python3 -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m pytest -q
```

### Run the whole system on a laptop

You need Docker (at least 4 CPUs and 8 GB of memory), k3d, kubectl, Helm and make. On Windows, use
WSL2. The first start takes about 10 minutes.

```bash
make up                                     # cluster, controller, monitoring and demo workloads
make itest                                  # check takeover and recovery on the real cluster
make demo                                   # 20x surge with a warning 60 s ahead (about 8 minutes)
kubectl -n lifeboat get triageplans -w      # watch the plan change (in a second terminal)
make reset                                  # return to normal before the next run
make cluster-down                           # delete the cluster
```

`make help` lists every command.

| Guide | Covers |
| --- | --- |
| [docs/CLUSTER.md](docs/CLUSTER.md) | Laptop and AWS setup, secrets, troubleshooting |
| [docs/TESTING.md](docs/TESTING.md) | Step-by-step walkthrough with the expected output |
| [results/README.md](results/README.md) | Experiments, result files and how to repeat them |

## Human override

An operator can lock the alert level, for a drill or to stop Lifeboat acting. Either replica accepts
the request, both apply it, and it survives a crash. Every override is logged and counted.

```bash
TOKEN=$(kubectl -n lifeboat get secret lifeboat-secrets -o jsonpath='{.data.LIFEBOAT_HMAC_SECRET}' | base64 -d)
kubectl -n lifeboat port-forward deploy/lifeboat 8081:8081 &

# lock at level 2
curl -s -X POST localhost:8081/override -H "X-Lifeboat-Token: $TOKEN" -d '{"level": 2, "who": "alice"}'
# return to automatic voting
curl -s -X POST localhost:8081/override -H "X-Lifeboat-Token: $TOKEN" -d '{"level": null, "who": "alice"}'
```

`level` must be 0 to 3, or `null` to clear the lock. `make reset` also clears it.

## Project structure

| Path | Contents |
| --- | --- |
| `lifeboat/` | The controller |
| `lifeboat/voter.py`, `planner.py`, `executor.py` | The three core algorithms: vote, plan, act |
| `lifeboat/lease.py`, `k8s_plan_store.py` | Leader election and the saved plan |
| `lifeboat/forecast.py`, `monitor.py` | Traffic forecast and Prometheus health checks |
| `lifeboat/ingest.py`, `signing.py` | HTTP endpoint for signed readings and overrides |
| `feeds/` | PUB and NEA feeds, a replayer for recorded scenarios, and an example earthquake feed |
| `workloads/` | Demo web service and a batch worker that saves its progress |
| `deploy/` | Kubernetes manifests, Grafana dashboard and Prometheus alerts |
| `loadtest/` | Locust surge test and baseline definitions |
| `scripts/` | Cluster setup, experiments and plotting |
| `tests/` | Unit tests, and an integration check that runs on a real cluster |

## Known limitations

- Even with Lifeboat, just under half of the emergency requests met the 0.5 s target during the surge.
- Emergency capacity is sized from the traffic being served, so a sudden surge is followed in steps.
- The planner checks free CPU across the whole cluster, not whether each pod fits on a node.
- Leader election assumes the servers' clocks are synchronised.
- All feeds and the override share one signing key.
- The experiments used a calm period of 1 minute instead of the default 5.

## Team

Built for CSC3104 Cloud and Distributed Computing at the Singapore Institute of Technology, 2026.

| Member | Role |
| --- | --- |
| Hanzalah Bin Mohamad Hisam | Cluster, deployment, AWS and CI |
| Cheung Kai Chun Ronald | Planner, checkpoints, executor, high availability and crash tests |
| Lucas Leow | Signals, voter and feeds |
| Faris Zharfan | Web load and baselines |
| Muhammad 'Afif Bin Muhd Lotfi Jarhom | Observability, forecast, report and video |
