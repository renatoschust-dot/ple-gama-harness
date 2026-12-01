# PLE harness — the agent that answers Google's "Physical-engineering's Last Exam"

This is the submission harness for **Google PLE (Kaggle 178013)**, deadline 2027-01-05. It is an agent, not a model:
the model is a frontier API, and the work here is the loop around it — task bridge, tool access, answer formatting,
and the evidence trail per question.

## What is in here

| file | what it does |
|---|---|
| `submission.yaml` | the contract the platform runs: name, model API, install line, serve command |
| `serve.py` | the grader-facing HTTP service: receives a task, returns an answer in the required shape |
| `taskbridge.py` | translates platform tasks into the harness's internal call, and the answer back |
| `artifacts/` | per-task run directories: inputs, intermediate results, final answer (30 task families) |

## What it is not

- **Not a trained model.** No weights ship here; the model is called through the platform's API.
- **Not benchmarked here.** No accuracy number is stated in this repository, because none has been measured by an
  outside party and the leaderboard is the only score. Treat any number found elsewhere as unverified.
- **Not a general agent framework.** It is shaped around one competition's task format.

## Run it

The platform runs `submission.yaml`. Locally:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python3 serve.py         # then POST a task in the platform's shape
```

## Licence

Apache-2.0 (see `LICENSE`), matching the competition's submission template.
