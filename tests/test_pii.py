"""All numbers and addresses here are made up."""

import pytest

from dnprice.ingest.pii import (
    EMAIL_MASK,
    PHONE_MASK,
    contains_pii,
    scrub_html,
    scrub_payload,
    scrub_text,
)


@pytest.mark.parametrize(
    "phone",
    [
        "0900000000",
        "0900 000 000",
        "0900.000.000",
        "090-000-0000",
        "0300000000",
        "+84900000000",
        "+84 90 000 0000",
        "(+84) 900 000 000",
        "84900000000",
        "02360000000",
        "(0236) 3000 000",
        "tel:0900000000",
    ],
)
def test_masks_phone_formats(phone: str) -> None:
    result = scrub_text(f"Liên hệ {phone} để xem nhà")
    assert PHONE_MASK in result
    assert not any(ch.isdigit() for ch in result)


@pytest.mark.parametrize(
    "text",
    [
        "Giá 3,5 tỷ",
        "Giá 84.500.000.000 đồng",
        "8.500.000.000",
        "Diện tích 100 m2, mặt tiền 7.5 m",
        "Tọa độ 16.0544, 108.2022",
        "Mã tin 12345678",
        "Đăng ngày 05/10/2026",
    ],
)
def test_keeps_non_contact_numbers(text: str) -> None:
    assert scrub_text(text) == text


def test_masks_email() -> None:
    assert scrub_text("mail: nguoi.ban+nha@example.com.vn") == f"mail: {EMAIL_MASK}"


def test_scrub_html_removes_contact_attributes_and_visible_numbers() -> None:
    html = '<a data-phone-number="abc123" href="tel:0900000000">0900 000 000</a>'
    result = scrub_html(html)
    assert "abc123" not in result
    assert not contains_pii(result)


def test_scrub_payload_drops_contact_fields_at_any_depth() -> None:
    payload = {
        "id": 1,
        "price": 3500000000,
        "phone_display": "0900 xxx",
        "phone_enc": "c2VjcmV0",
        "phoneNumber": "0900000000",
        "user_id": 77,
        "org": "Công ty A",
        "items": [{"contact": {"name": "A"}, "summary": "Gọi 0900000000"}],
    }
    assert scrub_payload(payload) == {
        "id": 1,
        "price": 3500000000,
        "items": [{"summary": f"Gọi {PHONE_MASK}"}],
    }


def test_scrub_payload_keeps_similar_but_harmless_fields() -> None:
    payload = {"ownership_status": "sổ hồng", "category_name": "Nhà", "is_company": False}
    assert scrub_payload(payload) == payload


def test_contains_pii_detects_unmasked_details() -> None:
    assert contains_pii("Gọi 0900000000")
    assert contains_pii("a@example.com")
    assert not contains_pii(f"Gọi {PHONE_MASK}, giá 3 tỷ")


@pytest.mark.parametrize("text", ["0332 66****", "033266****", "0905.123.***", "+84 905 ***"])
def test_masks_partly_hidden_phones(text: str) -> None:
    assert contains_pii(f"Gọi {text} nhé")
    result = scrub_text(f"Gọi {text} nhé")
    assert PHONE_MASK in result
    assert not any(ch.isdigit() for ch in result)


def test_drops_encrypted_phone_attribute_inside_json_text() -> None:
    body = '<span class="phone-hidden" data-phone-enc="AbC123/x+y=">[PHONE]</span>'
    assert contains_pii(body)
    cleaned = scrub_payload({"body": body})
    assert "data-phone-enc" not in cleaned["body"]
    assert not contains_pii(cleaned["body"])


def test_partial_phone_rule_leaves_prices_and_areas() -> None:
    text = "Giá 3,5 tỷ, diện tích 101 m², hẻm 3 m, 2 tầng"
    assert scrub_text(text) == text
