"""Remove contact details before anything is written to storage (plan.md section 5.2).

Masking errs towards privacy: a date written with spaces can occasionally be masked as a
phone number, which is an acceptable loss. Numbers spelled out in words are not detected.

`scrub_html` cannot see inside JSON embedded in a page, so extract that JSON and pass it
to `scrub_payload` instead of storing the page.
"""

import re
from typing import Any

PHONE_MASK = "[PHONE]"
EMAIL_MASK = "[EMAIL]"

_SEP = r"[\s.\-()]{0,2}"
_EIGHT_DIGITS = rf"(?:{_SEP}\d){{8}}"
_PHONE = re.compile(
    r"(?<![\d.,])(?:"
    rf"\(?\+84{_SEP}(?:[35789]|2{_SEP}\d){_EIGHT_DIGITS}"  # +84 90 000 0000
    r"|84[35789]\d{8}"  # 84900000000: no separators, so prices are not matched
    rf"|\(?0[35789]{_EIGHT_DIGITS}"  # 0900 000 000
    rf"|\(?02{_SEP}\d{_EIGHT_DIGITS}"  # (0236) 3000 000
    r")(?![.,]?\d)"
)
# Sites often show only a prefix ("0332 66****"); the prefix still narrows down a person.
_PARTIAL_PHONE = re.compile(r"(?<![\d.,])(?:\+84|0)[\d\s.]{3,10}\*{3,}")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_CONTACT_ATTRIBUTE = re.compile(
    r'\sdata-[a-z-]*(?:phone|mobile|zalo|tel)[a-z-]*="[^"]*"', re.IGNORECASE
)
_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")

_CONTACT_TOKENS = {
    "author", "contact", "creator", "email", "fullname", "mail", "mobile", "org", "organization",
    "owner", "phone", "seller", "tel", "telephone", "user", "username", "zalo",
}  # fmt: skip


def scrub_text(text: str) -> str:
    """Mask phone numbers (full or partly hidden) and emails, and drop contact attributes.

    Free text inside JSON can itself be HTML (listing descriptions are), and sites put
    encrypted phone numbers in attributes such as `data-phone-enc`, which the page decrypts.
    So attribute removal belongs here, not only in `scrub_html`.
    """
    text = _CONTACT_ATTRIBUTE.sub("", text)
    text = _PARTIAL_PHONE.sub(PHONE_MASK, _PHONE.sub(PHONE_MASK, text))
    return _EMAIL.sub(EMAIL_MASK, text)


def scrub_html(html: str) -> str:
    """Remove contact data attributes, then mask contact details in the rest of the page."""
    return scrub_text(html)


def scrub_payload(value: Any) -> Any:
    """Return a copy of JSON-like data without contact fields and with strings masked."""
    if isinstance(value, dict):
        return {k: scrub_payload(v) for k, v in value.items() if not _is_contact_key(str(k))}
    if isinstance(value, list):
        return [scrub_payload(item) for item in value]
    if isinstance(value, str):
        return scrub_text(value)
    return value


def contains_pii(text: str) -> bool:
    """Audit check: True if unmasked contact details are present."""
    return bool(
        _PHONE.search(text)
        or _PARTIAL_PHONE.search(text)
        or _EMAIL.search(text)
        or _CONTACT_ATTRIBUTE.search(text)
    )


def is_contact_key(key: str) -> bool:
    """Public name for the denylist test, so the audit uses the same rule as the scrubber."""
    return _is_contact_key(key)


def _is_contact_key(key: str) -> bool:
    tokens = _CAMEL_BOUNDARY.sub("_", key).lower().replace("-", "_").split("_")
    return bool(_CONTACT_TOKENS.intersection(tokens))
