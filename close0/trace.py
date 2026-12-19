import json
import time
from datetime import UTC, datetime


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


class Trace:
    def __init__(self, path):
        self.f = path.open("w", encoding="utf8")
        self.start = time.perf_counter()

    def step(self, step, **details):
        self.f.write(
            json.dumps(
                dict(step=step, ms=int((time.perf_counter() - self.start) * 1000), **details),
                ensure_ascii=False,
            )
            + "\n"
        )

    def close(self):
        self.f.close()
