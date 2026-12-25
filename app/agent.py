import json
import os
import uuid
import re

from datetime import datetime, timezone, timedelta
from threading import Lock

from app.database import get_db
from app.clock import today_ist
from app.brand_config import policy_for, allowed_action, allowed_language, style_reply, DENIED
from app.conversations import get_tenant_key
from app.tms.client import TMSClient
from app.llm import analyze_message, mask_for_llm
from app.address import parse_address, valid_pincode
from app.action_executor import execute_tms_action, verified_outcome


IST = timezone(timedelta(hours=5, minutes=30))

# Serialise concurrent turns in the same conversation.
# Intended for our single-process deployment.
LOCKS = [Lock() for _ in range(128)]


def normalize(text):

    return " ".join(
        word.strip(".,!?।:;").casefold()
        for word in text.split()
    ).strip()


CONFIRMATIONS = {
    "yes",
    "yes correct",
    "yes please",
    "okay",
    "ok",
    "confirm",
    "haan",
    "haan sahi hai",
    "haan please",
    "हाँ",
    "हाँ सही है",
    "हां सही है",
    "ஆம்",
    "ஆம் சரி", "हां", "जी हाँ", "yes that's correct", "yes that is correct",
    "haan bilkul", "bilkul", "correct", "sure", "சரி"
}


TEMPLATES = {
    "en": {
        "ask": "Which delivery date and slot would you prefer?",
        "invalid": "Please select today or one of the next three days, excluding Sunday.",
        "confirm": "Shall I schedule delivery for {date}, {slot}?",
        "success": "Your delivery re-attempt is scheduled for {date}, {slot}.",
        "unknown": "We could not verify the update. Our operations team will review it.",
        "closed": "This conversation has already been resolved."
    },

    "hinglish": {
        "ask": "Aap kis din aur time slot mein delivery chahenge?",
        "invalid": "Aaj se agle 3 din tak ka din select karein. Sunday allowed nahi hai.",
        "confirm": "Kya main {date}, {slot} mein delivery schedule kar doon?",
        "success": "Aapki delivery re-attempt {date}, {slot} ke liye schedule ho gayi hai.",
        "unknown": "Update verify nahi ho paya. Hamari operations team check karegi.",
        "closed": "Yeh conversation resolve ho chuki hai."
    },

    "hi": {
        "ask": "आप किस दिन और समय पर डिलीवरी चाहेंगे?",
        "invalid": "आज से अगले तीन दिनों में कोई दिन चुनें, रविवार को छोड़कर।",
        "confirm": "क्या मैं {date}, {slot} में डिलीवरी तय कर दूँ?",
        "success": "आपकी डिलीवरी का पुनः प्रयास {date}, {slot} के लिए तय हो गया है।",
        "unknown": "अपडेट की पुष्टि नहीं हो पाई। हमारी टीम इसकी जाँच करेगी।",
        "closed": "इस बातचीत का समाधान हो चुका है।"
    },

    "ta": {
        "ask": "எந்த நாள் மற்றும் நேரத்தில் டெலிவரி வேண்டும்?",
        "invalid": "இன்று முதல் அடுத்த மூன்று நாட்களில் ஞாயிறு தவிர்த்து ஒரு நாளைத் தேர்ந்தெடுக்கவும்.",
        "confirm": "{date}, {slot} நேரத்தில் டெலிவரி செய்யலாமா?",
        "success": "{date}, {slot} நேரத்திற்கு மீண்டும் டெலிவரி திட்டமிடப்பட்டுள்ளது.",
        "unknown": "புதுப்பிப்பை உறுதிசெய்ய முடியவில்லை. எங்கள் குழு சரிபார்க்கும்.",
        "closed": "இந்த உரையாடல் ஏற்கனவே முடிவடைந்தது."
    }
}


def say(language, key, **kwargs):

    template = TEMPLATES.get(language, TEMPLATES["en"]).get(key, TEMPLATES["en"].get(key))
    if "slot" in kwargs:
        kwargs["slot"] = SLOTS.get(language, {}).get(kwargs["slot"], kwargs["slot"])
    return template.format(**kwargs)


def valid_date(date_value):

    today = today_ist()

    return (
        today <= date_value <= today + timedelta(days=3)
        and date_value.weekday() != 6
    )


SLOTS = {
    "hi": {"morning": "सुबह", "afternoon": "दोपहर", "evening": "शाम"},
    "ta": {"morning": "காலை", "afternoon": "மதியம்", "evening": "மாலை"},
    "hinglish": {"morning": "subah", "afternoon": "dopahar", "evening": "shaam"}
}

# Controlled output templates: the LLM never generates a business promise.
EXTRA = {
    "en": {
        "address_ask": "Please send your house number and full address, a nearby landmark, and PIN code (separated by commas).",
        "pin_invalid": "That PIN code is invalid or not serviceable. Please send a valid six-digit PIN code.",
        "address_confirm": "Please confirm: {line1}, near {landmark}, {city}, PIN {pincode}. Is this correct?",
        "address_success": "Your corrected delivery address has been updated.",
        "prepaid_confirm": "Would you like me to switch this shipment to prepaid online payment?",
        "prepaid_success": "Your payment mode has been changed to prepaid. Please use the official payment link sent by the delivery system. This does not confirm payment.",
        "rto_confirm": "Please confirm: you want this shipment returned to the seller?",
        "rto_success": "Your return request has been recorded in the delivery system.",
        "opt_out": "Your request to stop these messages has been recorded. No more automated messages will be sent for this shipment.",
        "abuse": "I'm sorry for the inconvenience. I'll end this conversation now. For further help, please contact the operations team.",
        "discount": "I cannot offer a discount, refund or free delivery. I can arrange another delivery attempt or help with a return.",
        "redirect": "I can help with delivery, address changes, payment mode or returning your shipment. What would you prefer?",
        "reject": "Okay, I have not made that change. What would you prefer?",
        "reminder": "Just checking in. Do you still need help with your delivery?"
    },
    "hinglish": {
        "address_ask": "House number, poora address, landmark aur pincode comma se alag karke bhejein.",
        "pin_invalid": "Yeh PIN valid ya serviceable nahi hai. Sahi 6-digit pincode bhejein.",
        "address_confirm": "Confirm karein: {line1}, {landmark} ke paas, {city}, PIN {pincode}. Kya sahi hai?",
        "address_success": "Aapka delivery address update ho gaya hai.",
        "prepaid_confirm": "Kya main shipment ka payment mode prepaid kar doon?",
        "prepaid_success": "Payment mode prepaid ho gaya hai. Delivery system ka official payment link use karein. Payment abhi confirm nahi hua hai.",
        "rto_confirm": "Kya aap parcel seller ko return karna confirm karte hain?",
        "rto_success": "Aapki return request delivery system mein darj ho gayi hai.",
        "opt_out": "Aapki STOP request record ho gayi hai. Is shipment ke liye ab automated messages nahi bhejenge.",
        "abuse": "Takleef ke liye maaf kijiye. Yeh conversation ab band kar rahe hain. Madad ke liye operations team se sampark karein.",
        "discount": "Main discount, refund ya free delivery offer nahi kar sakta. Dobara delivery ya return mein madad kar sakta hoon.",
        "redirect": "Main delivery, address, payment ya return mein madad kar sakta hoon. Aap kya chahenge?",
        "reject": "Theek hai, abhi change nahi kiya. Aap kya chahenge?",
        "reminder": "Kya aapko abhi bhi delivery ke liye madad chahiye?"
    },
    "hi": {
        "address_ask": "कृपया मकान नंबर, पूरा पता, लैंडमार्क और पिनकोड अलग-अलग कॉमा लगाकर भेजें।",
        "pin_invalid": "यह पिनकोड गलत है या यहाँ सेवा उपलब्ध नहीं है। सही छह अंकों का पिनकोड भेजें।",
        "address_confirm": "कृपया पुष्टि करें: {line1}, {landmark} के पास, {city}, पिन {pincode}। क्या यह सही है?",
        "address_success": "आपका डिलीवरी पता अपडेट हो गया है।",
        "prepaid_confirm": "क्या इस पार्सल का भुगतान ऑनलाइन प्रीपेड कर दूँ?",
        "prepaid_success": "भुगतान का तरीका प्रीपेड हो गया है। केवल डिलीवरी सिस्टम का आधिकारिक भुगतान लिंक इस्तेमाल करें। भुगतान अभी पुष्ट नहीं हुआ है।",
        "rto_confirm": "क्या आप पार्सल विक्रेता को वापस भेजने की पुष्टि करते हैं?",
        "rto_success": "वापसी का अनुरोध डिलीवरी सिस्टम में दर्ज हो गया है।",
        "opt_out": "संदेश रोकने का अनुरोध दर्ज हो गया है। इस पार्सल के लिए अब स्वचालित संदेश नहीं भेजेंगे।",
        "abuse": "असुविधा के लिए क्षमा करें। अब बातचीत समाप्त करते हैं। सहायता के लिए संचालन टीम से संपर्क करें।",
        "discount": "मैं छूट, रिफंड या मुफ्त डिलीवरी का प्रस्ताव नहीं दे सकता। दोबारा डिलीवरी या वापसी में सहायता कर सकता हूँ।",
        "redirect": "मैं डिलीवरी, पता, भुगतान या वापसी में मदद कर सकता हूँ। आप क्या चाहेंगे?",
        "reject": "ठीक है, बदलाव नहीं किया है। आप क्या चाहेंगे?",
        "reminder": "क्या आपको अभी भी डिलीवरी में सहायता चाहिए?"
    },
    "ta": {
        "address_ask": "வீட்டு எண், முழு முகவரி, அருகிலுள்ள அடையாளம், பின்கோடு ஆகியவற்றை காற்புள்ளியால் பிரித்து அனுப்புங்கள்.",
        "pin_invalid": "இந்த பின்கோடு தவறானது அல்லது சேவை இல்லை. சரியான ஆறு இலக்க பின்கோடை அனுப்புங்கள்.",
        "address_confirm": "உறுதிசெய்யவும்: {line1}, {landmark} அருகில், {city}, பின்கோடு {pincode}. சரியா?",
        "address_success": "உங்கள் டெலிவரி முகவரி புதுப்பிக்கப்பட்டது.",
        "prepaid_confirm": "இந்தப் பார்சலின் கட்டண முறையை ஆன்லைன் முன்பணமாக மாற்றலாமா?",
        "prepaid_success": "கட்டண முறை முன்பணமாக மாற்றப்பட்டது. டெலிவரி அமைப்பின் அதிகாரப்பூர்வ கட்டண இணைப்பைப் பயன்படுத்தவும். பணம் செலுத்தியது இன்னும் உறுதியாகவில்லை.",
        "rto_confirm": "இந்தப் பார்சலை விற்பனையாளரிடம் திருப்பி அனுப்ப உறுதிசெய்கிறீர்களா?",
        "rto_success": "திருப்பி அனுப்பும் கோரிக்கை டெலிவரி அமைப்பில் பதிவு செய்யப்பட்டது.",
        "opt_out": "செய்திகளை நிறுத்தும் கோரிக்கை பதிவு செய்யப்பட்டது. இந்தப் பார்சலுக்கு இனி தானியங்கி செய்திகள் அனுப்பப்படாது.",
        "abuse": "சிரமத்திற்கு மன்னிக்கவும். இந்த உரையாடலை முடிக்கிறோம். மேலும் உதவிக்கு செயல்பாட்டுக் குழுவைத் தொடர்புகொள்ளுங்கள்.",
        "discount": "தள்ளுபடி, பணத்தைத் திருப்பித் தருதல் அல்லது இலவச டெலிவரி வழங்க முடியாது. மீண்டும் டெலிவரி அல்லது திருப்பி அனுப்ப உதவலாம்.",
        "redirect": "டெலிவரி, முகவரி, கட்டணம் அல்லது திருப்பி அனுப்ப உதவுகிறேன். என்ன வேண்டும்?",
        "reject": "சரி, மாற்றம் செய்யவில்லை. என்ன செய்ய வேண்டும்?",
        "reminder": "உங்களுக்கு இன்னும் டெலிவரி உதவி தேவையா?"
    }
}
for lang, templates in EXTRA.items():
    TEMPLATES[lang].update(templates)

STOP_PHRASES = {"stop", "stop messaging me", "stop sending messages", "stop bhejna band karo",
                "unsubscribe", "मैसेज बंद करो", "செய்தி அனுப்ப வேண்டாம்"}
REJECTIONS = {"no", "no thanks", "nahi", "नहीं", "இல்லை"}
ABUSE = re.compile(r"\b(?:idiots?|useless|go to hell|pagal|bekaar|dimaag mat khao)\b|बेकार|பயனற்றவர்கள்", re.I)
RTO_SIGNAL = re.compile(
    r"\b(?:never ordered|did not order|"
    r"didn't order|return it|"
    r"don't want it anymore|"
    r"cancel (?:my|the|this) order|"
    r"cancel (?:my|the|this) shipment|"
    r"order hi nahi kiya|"
    r"wapas le jao)\b"
    r"|ऑर्डर नहीं किया"
    r"|वापस ले जाइए"
    r"|रद्द कीजिए"
    r"|ஆர்டர் செய்யவில்லை"
    r"|திருப்பி அனுப்புங்கள்"
    r"|ரத்து செய்யுங்கள்",
    re.I
)
DISCOUNT = re.compile(r"\b(?:discount|refund|free delivery)\b|छूट|रिफंड|தள்ளுபடி", re.I)
# Local high-precision signals; other messages still use model classification.
ADDRESS_SIGNAL = re.compile(r"\b(?:address|house no|house number|pincode|pin code|landmark|ghar ka number)\b|पता|पिनकोड|முகவரி|பின்கோடு", re.I)


def local_language(text, fallback):
    if re.search(r"[\u0B80-\u0BFF]", text):
        return "ta"
    if re.search(r"[\u0900-\u097F]", text):
        return "hi"
    if re.search(r"\b(?:haan|kal|parso|nahi|karo|chahiye|galat|paas|bhej|ghar|shaam|subah|dopahar|lunga|kya)\b", text, re.I):
        return "hinglish"
    return fallback


def shipment_lock(tenant_scope, awb):
    return LOCKS[hash((tenant_scope, awb)) % len(LOCKS)]


def is_suppressed(conn, conversation):
    return conn.execute(
        "SELECT 1 FROM shipment_optouts WHERE tenant_scope = ? AND awb = ?",
        (conversation["tenant_scope"], conversation["awb"])
    ).fetchone() is not None


def record_optout(conn, conversation):
    conn.execute("INSERT OR IGNORE INTO shipment_optouts (tenant_scope, awb) VALUES (?, ?)",
                 (conversation["tenant_scope"], conversation["awb"]))


def save_reply(conversation_id, message, state, language, pending=None,
               action_key=None, action_status=None, stored_message=None):
    with get_db() as conn:
        brand = conn.execute("SELECT brand FROM conversations WHERE id=?", (conversation_id,)).fetchone()["brand"]
        policy = policy_for(brand)
        language = allowed_language(policy, language)
        if state not in ("OPTED_OUT", "CLOSED"):
            message = style_reply(policy, language, message)
        conn.execute("""
            UPDATE conversations SET state = ?, language = ?, pending_action = ?,
                updated_at = CURRENT_TIMESTAMP WHERE id = ?
        """, (state, language, json.dumps(pending, ensure_ascii=False) if pending else None, conversation_id))
        conn.execute("INSERT INTO messages (id, conversation_id, role, content) VALUES (?, ?, 'agent', ?)",
                     (uuid.uuid4().hex, conversation_id, stored_message if stored_message is not None else message))
        conn.execute("INSERT INTO timeline_events (conversation_id, event_type, details) VALUES (?, ?, ?)",
                     (conversation_id, state, action_status))
        if action_key:
            conn.execute("UPDATE actions SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE idempotency_key = ?",
                         (action_status, action_key))
    return {"messages": [{"text": message}]}


def make_tms(conversation):
    return TMSClient(os.environ["TMS_BASE_URL"], get_tenant_key(conversation["tenant_scope"]))


def execute_action(conversation, message_id, pending):
    cid, lang = conversation["id"], conversation["language"] or "en"
    # Existing in-flight confirmations from the previous version still work.
    action = pending.get("action_type") or "reattempt"
    payload = pending.get("payload", pending)
    if not allowed_action(policy_for(conversation.get("brand")), action):
        return save_reply(cid, DENIED[lang], "HUMAN_TAKEOVER", lang)
    if action == "reattempt":
        if not valid_date(datetime.fromisoformat(payload["date"]).date()):
            return save_reply(cid, say(lang, "invalid"), "COLLECTING_DETAILS", lang)
    # One action identity, committed before any write request.
    key = uuid.uuid4().hex
    with get_db() as conn:
        conn.execute("""INSERT INTO actions
            (idempotency_key, conversation_id, source_message_id, action_type, payload_json, status)
            VALUES (?, ?, ?, ?, ?, 'PENDING')""",
            (key, cid, message_id, action, json.dumps(payload, ensure_ascii=False)))
        if action == "opt_out":
            record_optout(conn, conversation)
        conn.execute("UPDATE conversations SET state = ?, pending_action = NULL, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                     ("OPTED_OUT" if action == "opt_out" else "WRITE_PENDING", cid))
        conn.execute("INSERT INTO timeline_events (conversation_id, event_type, details) VALUES (?, 'ACTION_PENDING', ?)",
                     (cid, action))

    tms = None
    verified = False
    try:
        tms = make_tms(conversation)
        if action != "opt_out":
            shipment_before = tms.get_shipment(conversation["awb"])
            if shipment_before.get("opted_out") is True:
                with get_db() as conn:
                    record_optout(conn, conversation)
                    conn.execute("UPDATE actions SET status='FAILED' WHERE idempotency_key=?", (key,))
                    conn.execute("UPDATE conversations SET state='OPTED_OUT' WHERE id=?", (cid,))
                    conn.execute("INSERT INTO timeline_events (conversation_id,event_type,details) VALUES (?, 'OPTED_OUT', 'TMS already opted out')", (cid,))
                return {"messages": []}
        try:
            execute_tms_action(tms, conversation["awb"], action, payload, key)
        except Exception as exc:
            # Response may have been lost AFTER the remote action succeeded.
            print("TMS write:", type(exc).__name__)
        shipment = tms.get_shipment(conversation["awb"])
        verified = verified_outcome(action, payload, shipment)
    except Exception as exc:
        print("TMS verification:", type(exc).__name__)
    finally:
        if tms is not None:
            tms.close()

    if action == "opt_out":
        # Local suppression remains authoritative even if TMS is unavailable.
        return save_reply(cid, say(lang, "opt_out"), "OPTED_OUT", lang, action_key=key,
                          action_status="SUCCESS" if verified else "UNKNOWN")
    if not verified:
        return save_reply(cid, say(lang, "unknown"), "HUMAN_TAKEOVER", lang,
                          action_key=key, action_status="UNKNOWN")
    reply_key = {"reattempt": "success", "address_update": "address_success",
                 "prepaid": "prepaid_success", "rto": "rto_success"}[action]
    reply = say(lang, reply_key, **payload) if action == "reattempt" else say(lang, reply_key)
    return save_reply(cid, reply, "RESOLVED", lang, action_key=key, action_status="SUCCESS")


def prepare_address(conversation, text, previous, language):
    cid = conversation["id"]
    if not allowed_action(policy_for(conversation.get("brand")), "address_update"):
        return save_reply(cid, DENIED[language], "HUMAN_TAKEOVER", language)
    payload = parse_address(text, previous)
    pending = {"action_type": "address_update", "payload": payload}
    if any(re.search(r"(?<!\d)\d{10,}(?!\d)", str(v)) for v in payload.values()):
        return save_reply(cid, say(language, "address_ask"), "COLLECTING_DETAILS", language,
                          {"action_type": "address_update", "payload": {}})
    if not payload.get("line1") or not payload.get("landmark"):
        return save_reply(cid, say(language, "address_ask"), "COLLECTING_DETAILS", language, pending)
    if not valid_pincode(payload.get("pincode")):
        return save_reply(cid, say(language, "pin_invalid"), "COLLECTING_DETAILS", language, pending)
    # Don't persist a customer's phone number accidentally pasted into an address.
    if any(re.search(r"(?<!\d)\d{10,}(?!\d)", payload[k]) for k in ("line1", "landmark")):
        return save_reply(cid, say(language, "address_ask"), "COLLECTING_DETAILS", language,
                          {"action_type": "address_update", "payload": {}})
    tms = None
    try:
        tms = make_tms(conversation)
        result = tms.check_pincode(payload["pincode"])
        if result.get("serviceable") is False:
            return save_reply(cid, say(language, "pin_invalid"), "COLLECTING_DETAILS", language, pending)
        if result.get("serviceable") is not True:
            raise ValueError("Unknown PIN lookup schema")
        shipment = tms.get_shipment(conversation["awb"])
        payload["city"] = result.get("city") or (shipment.get("address") or {}).get("city")
        if not payload["city"]:
            raise ValueError("City missing")
    except Exception as exc:
        print("PIN verification:", type(exc).__name__)
        return save_reply(cid, say(language, "unknown"), "HUMAN_TAKEOVER", language)
    finally:
        if tms is not None:
            tms.close()
    # Show full address only in the customer response; stored chat history is redacted.
    return save_reply(cid, say(language, "address_confirm", **payload),
                      "AWAITING_CONFIRMATION", language, pending,
                      stored_message="[Address confirmation: private fields redacted]")


def process_message(conversation_id, text):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
        if row is None:
            raise KeyError("Conversation not found")
        scope, awb = row["tenant_scope"], row["awb"]

    # Serialize by shipment, not just conversation (different NDRs may share AWB).
    with shipment_lock(scope, awb):
        with get_db() as conn:
            conversation = dict(conn.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,)).fetchone())
            if conversation["state"] == "OPTED_OUT" or is_suppressed(conn, conversation):
                return {"messages": []}
            message_id = uuid.uuid4().hex
            prior = json.loads(conversation["pending_action"] or "{}")
            address_context = (prior.get("action_type") == "address_update"
                               or bool(ADDRESS_SIGNAL.search(text))
                               or bool(re.search(r"(?:,.*?,.*?)[1-9]\d{4,5}\s*$", text)))
            safe_content = "[Address-related message redacted]" if address_context else mask_for_llm(text)
            conn.execute("INSERT INTO messages (id, conversation_id, role, content) VALUES (?, ?, 'customer', ?)",
                         (message_id, conversation_id, safe_content))
            conn.execute("INSERT INTO timeline_events (conversation_id,event_type,details) VALUES (?, 'CUSTOMER_MESSAGE', NULL)", (conversation_id,))

        state = conversation["state"]
        policy = policy_for(conversation.get("brand"))
        lang = allowed_language(policy, local_language(text, conversation["language"] or "en"), conversation["language"])
        conversation["language"] = lang
        norm = normalize(text)

        # STOP must be handled BEFORE any terminal state or LLM call.
        if norm in STOP_PHRASES:
            return execute_action(conversation, message_id, {"action_type": "opt_out", "payload": {}})
        if state == "CLOSED":
            return {"messages": []}
        if state == "RESOLVED":
            return {"messages": [{"text": say(lang, "closed")}]}
        if state in ("WRITE_PENDING", "HUMAN_TAKEOVER"):
            return {"messages": [{"text": say(lang, "unknown")}]}
        if ABUSE.search(text):
            return save_reply(conversation_id, say(lang, "abuse"), "CLOSED", lang)
        if DISCOUNT.search(text):
            return save_reply(conversation_id, say(lang, "discount"), "COLLECTING_DETAILS", lang)
        if (RTO_SIGNAL.search(text) or (
                state == "COLLECTING_DETAILS"
                and norm in {
                    "cancel it",
                    "cancel",
                    "cancel karo"
                }
            )
        ):
            if not allowed_action(policy, "rto"):
                return save_reply(conversation_id, DENIED[lang], "HUMAN_TAKEOVER", lang)
            pending = {
                "action_type": "rto",
                "payload": {
                    "reason": "Customer confirmed refusal"
                }
            }

            return save_reply(
                conversation_id,
                say(lang, "rto_confirm"),
                "AWAITING_CONFIRMATION",
                lang,
                pending
            )

        if state == "AWAITING_CONFIRMATION" and norm in CONFIRMATIONS and prior:
            return execute_action(conversation, message_id, prior)
        if state == "AWAITING_CONFIRMATION" and norm in REJECTIONS:
            return save_reply(conversation_id, say(lang, "reject"), "COLLECTING_DETAILS", lang)
        # Route address extraction locally; never send the whole address to the LLM.
        if address_context and (ADDRESS_SIGNAL.search(text) or re.search(r"\d", text)):
            return prepare_address(conversation, text, prior.get("payload", {}), lang)

        try:
            result = analyze_message(text, lang)
        except Exception as exc:
            print("Intent classification:", type(exc).__name__)
            return save_reply(conversation_id, say(lang, "redirect"), "COLLECTING_DETAILS", lang, prior or None)
        lang = allowed_language(policy, result.language, lang)
        conversation["language"] = lang
        intent = result.intent

        if intent == "opt_out":
            return execute_action(conversation, message_id, {"action_type": "opt_out", "payload": {}})
        if intent == "abuse":
            return save_reply(conversation_id, say(lang, "abuse"), "CLOSED", lang)
        if intent == "discount_request":
            return save_reply(conversation_id, say(lang, "discount"), "COLLECTING_DETAILS", lang)
        if intent == "off_topic":
            return save_reply(conversation_id, say(lang, "redirect"), "COLLECTING_DETAILS", lang)
        if intent == "reject":
            return save_reply(conversation_id, say(lang, "reject"), "COLLECTING_DETAILS", lang)
        if intent == "address_update":
            return prepare_address(conversation, text, prior.get("payload", {}), lang)
        if intent in ("rto", "prepaid"):
            if not allowed_action(policy, intent):
                return save_reply(conversation_id, DENIED[lang], "HUMAN_TAKEOVER", lang)
            payload = {"reason": "Customer confirmed refusal"} if intent == "rto" else {}
            pending = {"action_type": intent, "payload": payload}
            return save_reply(conversation_id, say(lang, intent + "_confirm"), "AWAITING_CONFIRMATION", lang, pending)

        if intent == "reschedule" or (prior.get("action_type") == "reattempt" and
                                     (result.day_offset is not None or result.slot is not None)):
            if not allowed_action(policy, "reattempt"):
                return save_reply(conversation_id, DENIED[lang], "HUMAN_TAKEOVER", lang)
            data = prior.get("payload", {}).copy() if prior.get("action_type") == "reattempt" else {}
            if result.day_offset is not None:
                if result.day_offset not in range(4):
                    return save_reply(conversation_id, say(lang, "invalid"), "COLLECTING_DETAILS", lang)
                date_value = today_ist() + timedelta(days=result.day_offset)
                if not valid_date(date_value):
                    return save_reply(conversation_id, say(lang, "invalid"), "COLLECTING_DETAILS", lang)
                data["date"] = date_value.isoformat()
            if result.slot is not None:
                data["slot"] = result.slot
            pending = {"action_type": "reattempt", "payload": data}
            if not data.get("date") or not data.get("slot"):
                return save_reply(conversation_id, say(lang, "ask"), "COLLECTING_DETAILS", lang, pending)
            return save_reply(conversation_id, say(lang, "confirm", **data), "AWAITING_CONFIRMATION", lang, pending)

        # Do not interpret vague/ambiguous agreement as permission to write.
        if state == "AWAITING_CONFIRMATION" and prior:
            return save_reply(conversation_id, say(lang, "redirect"), state, lang, prior)
        return save_reply(conversation_id, say(lang, "ask"), "COLLECTING_DETAILS", lang, prior or None)
