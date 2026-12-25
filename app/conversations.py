import hashlib
import os
import uuid

from cryptography.fernet import Fernet
from app.database import get_db
from app.brand_config import policy_for, allowed_language, allowed_action, style_reply, GENERIC


OPENINGS = {
    "en": {
        "CUSTOMER_NOT_REACHABLE":
            "We couldn't reach you for delivery. When can we try again?",

        "ADDRESS_ISSUE":
            "We couldn't locate your address. Could you share the corrected address, landmark and pincode?",

        "FUTURE_DELIVERY_REQUESTED":
            "When would you like us to attempt delivery again?",

        "CUSTOMER_REFUSED":
            "Would you still like to receive your shipment, or should we return it?",

        "COD_NOT_READY":
            "Would you prefer to pay online or arrange another delivery attempt?"
    },

    "hinglish": {
        "CUSTOMER_NOT_REACHABLE":
            "Aapse delivery ke liye contact nahi ho paya. Dobara kab deliver karein?",

        "ADDRESS_ISSUE":
            "Please sahi address, landmark aur pincode batayein.",

        "FUTURE_DELIVERY_REQUESTED":
            "Aap dobara delivery kab chahenge?",

        "CUSTOMER_REFUSED":
            "Aap parcel lena chahenge ya seller ko return kar dein?",

        "COD_NOT_READY":
            "Aap online payment karna chahenge ya dobara delivery schedule karein?"
    }
}

# Native-script opening messages (no customer PII in the text).
OPENINGS["hi"] = {
    "CUSTOMER_NOT_REACHABLE": "डिलीवरी के समय आपसे संपर्क नहीं हो पाया। दोबारा कब आएँ?",
    "ADDRESS_ISSUE": "पता नहीं मिल पाया। कृपया सही पता, लैंडमार्क और पिनकोड बताएँ।",
    "FUTURE_DELIVERY_REQUESTED": "आप दोबारा डिलीवरी कब चाहेंगे?",
    "CUSTOMER_REFUSED": "क्या आप पार्सल लेना चाहेंगे या वापस भेज दें?",
    "COD_NOT_READY": "आप ऑनलाइन भुगतान करना चाहेंगे या दोबारा डिलीवरी?"
}
OPENINGS["ta"] = {
    "CUSTOMER_NOT_REACHABLE": "டெலிவரிக்கு உங்களைத் தொடர்பு கொள்ள முடியவில்லை. மீண்டும் எப்போது வரலாம்?",
    "ADDRESS_ISSUE": "முகவரியைக் கண்டுபிடிக்க முடியவில்லை. சரியான முகவரி, அடையாளம் மற்றும் பின்கோடு தரவும்.",
    "FUTURE_DELIVERY_REQUESTED": "மீண்டும் எப்போது டெலிவரி செய்யலாம்?",
    "CUSTOMER_REFUSED": "பார்சலைப் பெற விரும்புகிறீர்களா அல்லது திருப்பி அனுப்பலாமா?",
    "COD_NOT_READY": "ஆன்லைனில் செலுத்த விரும்புகிறீர்களா அல்லது மீண்டும் டெலிவரி செய்யலாமா?"
}


def get_initial_message(event):

    customer = event.get("customer") or {}
    language = customer.get("preferred_language") or "en"

    policy = policy_for(event.get("brand"))
    language = allowed_language(policy, language)
    templates = OPENINGS[language]
    reason = event["reason_code"]
    advertised = {
        "CUSTOMER_NOT_REACHABLE": ("reattempt",),
        "FUTURE_DELIVERY_REQUESTED": ("reattempt",),
        "ADDRESS_ISSUE": ("address_update",),
        "CUSTOMER_REFUSED": ("reattempt", "rto"),
        "COD_NOT_READY": ("prepaid", "reattempt"),
    }.get(reason, ())
    message = templates.get(reason, GENERIC[language])
    if any(not allowed_action(policy, action) for action in advertised):
        message = GENERIC[language]
    return language, style_reply(policy, language, message)



def get_tenant_key(tenant_scope):

    with get_db() as conn:
        row = conn.execute(
            """
            SELECT encrypted_api_key
            FROM tenant_credentials
            WHERE tenant_scope = ?
            """,
            (tenant_scope,)
        ).fetchone()

    if row is None:
        raise ValueError("Tenant credentials not found")

    cipher = Fernet(os.environ["TMS_CREDENTIAL_SECRET"])

    return cipher.decrypt(
        row["encrypted_api_key"].encode()
    ).decode()


def start_conversation(event, api_key, opted_out=False):

    tenant_scope = hashlib.sha256(
        api_key.encode()
    ).hexdigest()

    cipher = Fernet(os.environ["TMS_CREDENTIAL_SECRET"])

    encrypted_key = cipher.encrypt(
        api_key.encode()
    ).decode()

    language, message = get_initial_message(event)
    brand = str(event.get("brand") or "")[:100]

    with get_db() as conn:

        conn.execute("BEGIN IMMEDIATE")

        conn.execute(
            """
            INSERT OR IGNORE INTO tenant_credentials
            (tenant_scope, encrypted_api_key)
            VALUES (?, ?)
            """,
            (tenant_scope, encrypted_key)
        )

        if opted_out:
            conn.execute(
                "INSERT OR IGNORE INTO shipment_optouts (tenant_scope, awb) VALUES (?, ?)",
                (tenant_scope, event["awb"])
            )
        suppressed = conn.execute(
            "SELECT 1 FROM shipment_optouts WHERE tenant_scope = ? AND awb = ?",
            (tenant_scope, event["awb"])
        ).fetchone() is not None
        existing = conn.execute(
            """
            SELECT id, state FROM conversations
            WHERE tenant_scope = ? AND ndr_id = ?
            """,
            (tenant_scope, event["ndr_id"])
        ).fetchone()

        if existing:

            conversation_id = existing["id"]
            if brand:
                conn.execute("UPDATE conversations SET brand=? WHERE id=? AND brand=''", (brand, conversation_id))

            if suppressed or existing["state"] in ("OPTED_OUT", "RESOLVED", "CLOSED"):
                return {"conversation_id": conversation_id, "messages": []}
            opening = conn.execute(
                """
                SELECT content FROM messages
                WHERE conversation_id = ?
                AND role = 'agent'
                ORDER BY rowid
                LIMIT 1
                """,
                (conversation_id,)
            ).fetchone()

            return {
                "conversation_id": conversation_id,
                "messages": [{"text": opening["content"]}]
            }

        conversation_id = uuid.uuid4().hex

        conn.execute(
            """
            INSERT INTO conversations
            (id, tenant_scope, ndr_id, awb, language, brand, state)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                conversation_id,
                tenant_scope,
                event["ndr_id"],
                event["awb"],
                language,
                brand,
                "OPTED_OUT" if suppressed else "COLLECTING_DETAILS"
            )
        )

        if not suppressed:
            conn.execute(
                """
                INSERT INTO messages
                (id, conversation_id, role, content)
                VALUES (?, ?, ?, ?)
                """,
                (uuid.uuid4().hex, conversation_id, "agent", message)
            )

        conn.execute(
            """
            INSERT INTO timeline_events
            (conversation_id, event_type, details)
            VALUES (?, ?, ?)
            """,
            (
                conversation_id,
                "OPTED_OUT" if suppressed else "CONVERSATION_STARTED",
                event["reason_code"]
            )
        )

    return {
        "conversation_id": conversation_id,
        "messages": [] if suppressed else [{"text": message}]
    }