"""Local provider interface. External providers deliberately disabled for this build."""

import hashlib
import json
import os
import shutil
from functools import lru_cache


def available():
    return {
        "provider": "none",
        "budget": 0,
        "cost": 0,
        "key_configured": bool(os.getenv("AI_API_KEY")),
        "installed": [n for n in ("codex", "claude") if shutil.which(n)],
    }


@lru_cache(maxsize=4096)
def local_call(role, encoded):
    from .investigator import investigate
    from .verifier import verify

    data = json.loads(encoded)
    return {"investigator": investigate, "verifier": verify}[role](**data)


def call(role, **payload):
    body = json.dumps(payload, sort_keys=True)
    return local_call(role, body), hashlib.sha256(body.encode()).hexdigest()
