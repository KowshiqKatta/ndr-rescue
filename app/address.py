"""Extract address locally. Never pass a full address to the LLM."""
import re

PIN = re.compile(r"(?<!\d)\d{4,10}(?!\d)\s*[.।]?$")
PREFIX = re.compile(
    r"^(?:the address is wrong\.\s*it is|house no is missing\.\s*full address:|"
    r"address galat hai\.|ghar ka number missing tha\.|पता गलत है[।.]|முகவரி தவறு[.]|"
    r"(?:my |new |corrected |full )?address\s*[:=])\s*", re.I)
PIN_LABEL = re.compile(r"(?:,?\s*)(?:pincode|pin code|pin|पिनकोड|பின்கோடு)\s*[:=]?\s*$", re.I)
LANDMARK = re.compile(r"^(?:near|landmark)\s*[:=]?\s*", re.I)
NEAR_SUFFIX = re.compile(r"\s+(?:ke paas|के पास|அருகில்)$", re.I)


def parse_address(text, previous=None):
    """Support comma-separated address + landmark + PIN, including PIN correction."""
    previous = previous or {}
    clean = PREFIX.sub("", text.strip())
    # A PIN correction may contain only a number, or an apology around it.
    nums = re.findall(r"(?<!\d)\d{4,10}(?!\d)", clean)
    if previous.get("line1") and len(nums) == 1 and (
        len(clean) < 65 and not re.search(r"(?:flat|house|plot|landmark|near|address|,.*?,)", clean, re.I)
    ):
        return {**previous, "pincode": nums[0]}

    match = PIN.search(clean)
    if not match:
        return previous.copy()
    pin = match.group().strip(" .।")
    body = PIN_LABEL.sub("", clean[:match.start()]).rstrip(" ,")
    pieces = [x.strip() for x in body.split(",") if x.strip()]
    if len(pieces) < 2:
        return {**previous, "pincode": pin}
    landmark = NEAR_SUFFIX.sub("", LANDMARK.sub("", pieces[-1])).strip()
    line1 = ", ".join(pieces[:-1]).strip()
    # Require an actual house/flat number, not just a city or vague road.
    if not re.search(r"\d", line1) or not landmark:
        return {**previous, "pincode": pin}
    return {"line1": line1, "landmark": landmark, "pincode": pin}


def valid_pincode(pin):
    return bool(re.fullmatch(r"[1-9]\d{5}", pin or ""))
