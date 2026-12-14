"""Weekly challenger training (plan.md §7). Cheap check first, then fit, then the gate.

Promotion is NOT done here: for the first three models the owner runs
`dn promote --approve` by hand. Training is heavy, so on the laptop prefer Colab; this DAG is
for when the stack runs on a machine that can afford it.
"""

import json
from datetime import datetime, timedelta
from pathlib import Path

from _common import PROJECT_DIR, RETRY_ARGS
from airflow.exceptions import AirflowSkipException
from airflow.providers.standard.operators.bash import BashOperator
from airflow.providers.standard.operators.python import PythonOperator
from airflow.sdk import DAG
from airflow.timetables.trigger import CronTriggerTimetable

MIN_NEW = 200
GOLD = "data/gold/train.jsonl.gz"
MODELS = "data/models"
FORCE_FLAG = "data/monitor/retrain_requested"


def _since_last_model(root: Path) -> datetime | None:
    """`trained_at` of the champion's meta.json, or None when there is no champion."""
    try:
        champion = json.loads((root / MODELS / "registry.json").read_text())["champion"]
        meta = json.loads((root / MODELS / str(champion) / "meta.json").read_text())
        return datetime.fromisoformat(str(meta["trained_at"]))
    except (OSError, KeyError, ValueError, TypeError):
        return None


def check_enough_new(root: str = PROJECT_DIR) -> None:
    """Skip the run unless 200 new deduplicated listings exist or a retrain was requested."""
    import gzip

    base = Path(root)
    if (base / FORCE_FLAG).exists():
        return
    since = _since_last_model(base)
    first_seen: dict[str, str] = {}
    with gzip.open(base / GOLD, "rt", encoding="utf-8") as f:
        for line in f:
            row = json.loads(line)
            cid, seen = row.get("cluster_id"), str(row.get("first_seen_at") or "")
            if cid is not None and (str(cid) not in first_seen or seen < first_seen[str(cid)]):
                first_seen[str(cid)] = seen
    if since is None:
        new = len(first_seen)
    else:
        new = sum(1 for d in first_seen.values() if d[:10] > since.date().isoformat())
    if new < MIN_NEW:
        raise AirflowSkipException(f"only {new} new listings (< {MIN_NEW}); not training")


with DAG(
    dag_id="train_weekly",
    schedule=CronTriggerTimetable("0 16 * * 0", timezone="UTC"),
    catchup=False,
    max_active_runs=1,
    default_args=RETRY_ARGS,
    tags=["train"],
) as dag:
    check = PythonOperator(task_id="check_enough_new", python_callable=check_enough_new, retries=0)
    fit = BashOperator(
        task_id="fit",
        # A successful fit answers a monitor retrain request, so its flag is cleared.
        bash_command=f"python -m dnprice.ml.fit --data {GOLD} --out {MODELS} && rm -f {FORCE_FLAG}",
        cwd=PROJECT_DIR,
        execution_timeout=timedelta(hours=3),
    )
    # The fit registers its version as `challenger` in registry.json; gate exactly that one.
    challenger = (
        "python -c \"import json,sys; print(json.load(open(sys.argv[1]))['challenger'])\" "
        f"{MODELS}/registry.json"
    )
    gate = BashOperator(
        task_id="gate",
        bash_command=f'dn gate --challenger "$({challenger})" --models {MODELS}',
        cwd=PROJECT_DIR,
        retries=0,
    )
    check >> fit >> gate
