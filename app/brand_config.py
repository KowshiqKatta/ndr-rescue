"""Illustrative brand policies, configured by the operator, never by the LLM."""
import json
import os
from functools import lru_cache
from pathlib import Path
from pydantic import BaseModel, ConfigDict, field_validator
from typing import Literal

ALL_ACTIONS = ("reattempt", "address_update", "prepaid", "rto")
ALL_LANGUAGES = ("en", "hinglish", "hi", "ta")

class BrandPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    tone: Literal["neutral", "warm", "formal"] = "neutral"
    languages: tuple[Literal["en", "hinglish", "hi", "ta"], ...] = ALL_LANGUAGES
    allowed_actions: tuple[Literal["reattempt", "address_update", "prepaid", "rto"], ...] = ALL_ACTIONS

    @field_validator("languages")
    @classmethod
    def languages_nonempty(cls, value):
        if not value or len(set(value)) != len(value):
            raise ValueError("Languages must be nonempty and unique")
        return value


@lru_cache(maxsize=8)
def _load(path):
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    default = BrandPolicy.model_validate(document["default"])
    profiles = {}
    for name, overrides in document["brands"].items():
        profiles[name.casefold()] = BrandPolicy.model_validate({**default.model_dump(), **overrides})
    return default, profiles


def policy_for(brand):
    path = os.getenv("NDR_BRAND_CONFIG") or str(Path(__file__).with_name("brand_policies.json"))
    default, profiles = _load(path)
    return profiles.get(str(brand or "").casefold(), default)


def allowed_language(policy, language, fallback=None):
    if language in policy.languages:
        return language
    if fallback in policy.languages:
        return fallback
    return policy.languages[0]


def allowed_action(policy, action):
    # Regulatory opt-out can never be disabled by a brand config.
    return action == "opt_out" or action in policy.allowed_actions


PREFIX = {
    "warm": {"en": "Happy to help. ", "hinglish": "Khushi se madad karenge. ",
             "hi": "हमें सहायता करके खुशी होगी। ", "ta": "உதவுவதில் மகிழ்ச்சி. "},
    "formal": {"en": "Thank you for your patience. ", "hinglish": "Aapke dhairya ke liye dhanyavaad. ",
               "hi": "आपके धैर्य के लिए धन्यवाद। ", "ta": "உங்கள் பொறுமைக்கு நன்றி. "}
}
GENERIC = {
    "en": "How can we help with your delivery?",
    "hinglish": "Delivery ke liye hum kaise madad kar sakte hain?",
    "hi": "हम आपकी डिलीवरी में कैसे सहायता कर सकते हैं?",
    "ta": "உங்கள் டெலிவரிக்கு எவ்வாறு உதவலாம்?"
}
DENIED = {
    "en": "This request requires an operations team review. They will help you.",
    "hinglish": "Is request ko operations team review karegi aur aapki madad karegi.",
    "hi": "इस अनुरोध की हमारी संचालन टीम समीक्षा करेगी और आपकी सहायता करेगी।",
    "ta": "இந்தக் கோரிக்கையை எங்கள் செயல்பாட்டுக் குழு சரிபார்த்து உதவும்."
}

def style_reply(policy, language, text):
    # Fixed, localized courtesy; no unsafe model-generated promises.
    return PREFIX.get(policy.tone, {}).get(language, "") + text
