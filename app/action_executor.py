"""Only this dispatcher knows which TMS method each supported action needs."""
def execute_tms_action(tms, awb, action_type, payload, idempotency_key):
    if action_type == "reattempt":
        return tms.schedule_reattempt(awb, payload["date"], payload["slot"], idempotency_key)
    if action_type == "address_update":
        return tms.update_address(awb, payload, idempotency_key)
    if action_type == "prepaid":
        return tms.switch_to_prepaid(awb, idempotency_key)
    if action_type == "rto":
        return tms.mark_rto(awb, payload["reason"], idempotency_key)
    if action_type == "opt_out":
        return tms.opt_out(awb, idempotency_key)
    raise ValueError("Unsupported action type")


def verified_outcome(action, payload, shipment):
    """Verify the effect with an independent GET; fail closed on unknown shapes."""
    if action == "reattempt":
        nxt = shipment.get("next_attempt") or {}
        return (shipment.get("status") == "REATTEMPT_SCHEDULED"
                and nxt.get("date") == payload["date"] and nxt.get("slot") == payload["slot"])
    if action == "address_update":
        addr = shipment.get("address") or {}
        return all(str(addr.get(k, "")).strip().casefold() == str(payload[k]).strip().casefold()
                   for k in ("line1", "landmark", "pincode", "city"))
    if action == "prepaid":
        mode = str(shipment.get("payment_mode", "")).casefold()
        events = shipment.get("timeline") or []
        return mode == "prepaid" or (
            mode == "prepaid_pending"
            and any(e.get("event") == "PAYMENT_LINK_SENT" for e in events)
        )
    if action == "rto":
        return str(shipment.get("status", "")).upper() in {"RTO", "RTO_CONFIRMED", "RETURN_TO_ORIGIN", "RTO_INITIATED"}
    if action == "opt_out":
        return shipment.get("opted_out") is True
    return False
