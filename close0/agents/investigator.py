def investigate(evidence):
    reason = evidence["reason"]
    provider = evidence["provider"]
    target = "payments operations"
    action = "Compare the order and settlement with the source export. Request a corrected record."
    if "statement" in reason.lower():
        target = "treasury"
        action = "Obtain the missing bank statement and rerun the close before raising a payment claim."
    elif provider == "cod":
        target = "the courier"
        action = "Confirm the AWB, amount collected and remittance reference. Request the outstanding credit or proof."
    elif provider == "offlinecash":
        target = "store operations"
        action = "Check the cash handover, pickup receipt and collection date against the store total."
    elif "Insurance" in reason or provider in ("medibuddy", "visionsure", "visithealth"):
        target = "the insurance partner"
        action = "Request the monthly gross credit schedule and a separate commission statement."
    elif "statement" in reason.lower() or "Bank" in reason:
        target = "treasury"
        action = "Obtain the complete statement and verify the value date and bank reference."
    elif "Refund" in reason:
        action = "Request a completed refund reference and check the offsetting bank batch."
    elif "Manual" in reason:
        action = "Review the signed override and obtain independent proof of payment."
    elif "Duplicate" in reason:
        action = (
            "Check the original references and investigate repeated rows before releasing the batch."
        )
    elif "Fee" in reason:
        action = "Compare the rate effective on the transaction date with the fee and GST charged."
    return {
        "finding": reason,
        "ids": evidence["ids"],
        "draft": f"To {target} — Please check order {evidence['oid']}. {action}",
        "provider": provider,
    }
