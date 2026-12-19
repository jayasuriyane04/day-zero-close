def reference(tid: str, settled: str) -> str:
    if not tid or not settled:
        raise ValueError("Missing terminal or date")
    return tid + "@" + settled
