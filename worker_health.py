"""Process-local worker observations. Sampling health never schedules work."""

from dataclasses import dataclass
from threading import Lock
import time


REGISTRY = {}
REGISTRY_LOCK = Lock()
DEADLINE_GRACE_S = 30
LABELS = {
    "idle": ("ok", "Healthy and idle"),
    "waiting": ("ok", "Waiting for the next scheduled check"),
    "running": ("notice", "Running"),
    "delayed": ("warning", "Scheduled deadline or expected task duration exceeded"),
    "failed": ("warning", "Last task failed"),
    "retry": ("warning", "Retry pending"),
    "stopped": ("warning", "Worker stopped"),
    "unavailable": ("unknown", "No worker observation in this process"),
}


@dataclass(frozen=True)
class Outcome:
    state: str
    error: str | None = None


IDLE = Outcome("idle")


class Worker:
    def __init__(self, key, name, *, monotonic=None, wall=None):
        self.name = name
        self.monotonic = monotonic or time.monotonic
        self.wall = wall or time.time
        self.lock = Lock()
        self.tasks = {}
        self.current = None
        self.heartbeat = None
        self.stopped = False
        with REGISTRY_LOCK:
            REGISTRY[key] = self

    def _observe(self):
        observed = self.monotonic(), self.wall()
        self.heartbeat = observed
        return observed

    def schedule(self, name, deadline, budget):
        with self.lock:
            self._observe()
            self.tasks[name] = {"deadline": deadline, "budget": budget, "outcome": None,
                                "checks": 0, "idle_checks": 0, "failures": 0}

    def begin(self, name):
        with self.lock:
            start, at = self._observe()
            task = self.tasks[name]
            task.update(start=start, started_at=at, schedule_delay_seconds=round(max(0, start - task["deadline"]), 3))
            self.current = name
            return start

    def finish(self, name, outcome, deadline):
        with self.lock:
            finish, at = self._observe()
            task = self.tasks[name]
            task.update(outcome=outcome, deadline=deadline, duration_seconds=round(max(0, finish-task["start"]), 3),
                        finished_at=at)
            task["checks"] += 1
            if outcome is None:
                task["last_success_at"] = at
            elif outcome.error:
                task.update(last_error=outcome.error, last_error_at=at)
                task["failures"] += 1
            elif outcome.state == "idle":
                task["idle_checks"] += 1
            self.current = None

    def stop(self):
        with self.lock:
            self._observe()
            self.stopped = True

    def snapshot(self):
        with self.lock:
            now, wall = self.monotonic(), self.wall()
            tasks = {}
            for name, task in self.tasks.items():
                current = self.current == name
                outcome = task["outcome"]
                if self.stopped:
                    state = "stopped"
                elif current:
                    state = "delayed" if now-task["start"] > task["budget"] else "running"
                elif now-task["deadline"] > DEADLINE_GRACE_S:
                    state = "delayed"
                else:
                    state = outcome.state if outcome else "waiting"
                result = {key: task[key] for key in ("started_at", "finished_at", "last_success_at", "duration_seconds",
                                                    "schedule_delay_seconds", "last_error", "last_error_at", "checks",
                                                    "idle_checks", "failures") if key in task}
                tasks[name] = dict(result, state=state, next_at=None if current or self.stopped else wall+task["deadline"]-now,
                                   elapsed_seconds=round(max(0, now-task["start"]), 3) if current else None)
            states = {task["state"] for task in tasks.values()}
            if self.current:
                state = tasks[self.current]["state"]
            else:
                state = next((item for item in ("stopped", "delayed", "failed", "retry", "idle", "waiting")
                              if item in states), "unavailable")
            level, message = LABELS[state]
            beat = self.heartbeat
            return dict(name=self.name, state=state, level=level, message=message, current_task=self.current,
                        heartbeat_at=beat[1] if beat else None,
                        heartbeat_age_seconds=max(0, now-beat[0]) if beat else None, tasks=tasks)


def snapshot(key):
    with REGISTRY_LOCK:
        worker = REGISTRY.get(key)
    if worker:
        return worker.snapshot()
    level, message = LABELS["unavailable"]
    return dict(state="unavailable", level=level, message=message, current_task=None,
                heartbeat_at=None, heartbeat_age_seconds=None, tasks={})


def all_workers():
    with REGISTRY_LOCK:
        keys = tuple(REGISTRY)
    return [snapshot(key) for key in keys]


def periodic(key, name, action, interval, budget, logger, *, clock=time, sleep=None, first_delay=0):
    """Observe an existing single-task worker with its existing fixed or jittered cadence."""
    tracker = Worker(key, name, monotonic=clock.monotonic, wall=clock.time)
    sleep = sleep or clock.sleep
    deadline = clock.monotonic() + first_delay
    tracker.schedule(name, deadline, budget)
    try:
        while True:
            remaining = deadline-clock.monotonic()
            if remaining > 0:
                sleep(remaining)
            tracker.begin(name)
            try:
                outcome = action()
            except Exception as exc:
                logger.warning("%s check failed (%s)", name, type(exc).__name__)
                outcome = Outcome("retry", type(exc).__name__)
            deadline = clock.monotonic() + (interval() if callable(interval) else interval)
            tracker.finish(name, outcome, deadline)
    finally:
        tracker.stop()
