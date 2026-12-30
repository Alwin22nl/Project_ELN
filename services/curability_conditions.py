import hashlib
import json
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from statistics import mean, stdev


def calculate_conditions(rows):
    stages = {}
    for attempt_id, stage, prepared_at, removed_at, recorded_at, temperature, humidity in rows:
        if stage not in stages:
            stages[stage] = {
                "attempt_id": attempt_id,
                "prepared_at": prepared_at,
                "removed_at": removed_at,
                "readings": [],
            }
        if recorded_at is not None:
            stages[stage]["readings"].append((recorded_at, temperature, humidity))

    if set(stages) != {"24h", "7d"} or any(
        stage["removed_at"] is None for stage in stages.values()
    ):
        raise ValueError("Beide actieve stappen moeten zijn afgerond.")

    result = {}
    snapshot = []
    for name, duration in (("24h", timedelta(hours=24)), ("7d", timedelta(days=7))):
        stage = stages[name]
        start = stage["prepared_at"]
        end = start + duration
        readings = stage["readings"]
        snapshot.append([
            stage["attempt_id"], name, start.isoformat(),
            stage["removed_at"].isoformat(),
            [[date.isoformat(), str(temp), str(rh)] for date, temp, rh in readings],
        ])
        values = {
            "start": start.strftime("%d-%m-%Y %H:%M"),
            "end": end.strftime("%d-%m-%Y %H:%M"),
            "count": len(readings),
            "temperature": None,
            "humidity": None,
        }
        if len(readings) >= 2:
            for key, index in (("temperature", 1), ("humidity", 2)):
                numbers = [reading[index] for reading in readings]
                avg = mean(numbers).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
                deviation = stdev(numbers).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
                values[key] = f"{avg:.1f} ± {deviation:.1f}"
        result[name] = values

    result["token"] = hashlib.sha256(
        json.dumps(snapshot, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    ).hexdigest()
    return result
