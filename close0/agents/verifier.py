def verify(claim, evidence):
    ids = claim.get("ids", [])
    if not ids:
        return "unclear"
    if not all(i in evidence["ids"] for i in ids):
        return "unsupported"
    if claim.get("finding") != evidence["reason"] or claim.get("provider") != evidence["provider"]:
        return "unsupported"
    return "supported" if evidence["oid"] in ids else "unclear"
