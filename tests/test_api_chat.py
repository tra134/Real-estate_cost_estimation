from types import SimpleNamespace
from typing import Any

import pytest

from dnprice.api.chat import chat


class FakeAdvisor:
    def __init__(self, **kw: Any) -> None:
        self.result = SimpleNamespace(
            text="Có [a:1].",
            listing_ids=["a:1"],
            listings=[
                {
                    "listing_id": "a:1",
                    "title": "Nhà đẹp",
                    "ward": "Sơn Trà",
                    "property_type": "house",
                    "price_vnd": 3e9,
                    "area_m2": 60,
                    "source_urls": ["http://x/1", "http://y/1"],
                }
            ],
            mode="offline",
            model=None,
            notice="note",
        )
        self.result.__dict__.update(kw)
        self.seen: list[dict[str, str]] = []

    def answer(self, messages: list[dict[str, str]]) -> Any:
        self.seen = messages
        return self.result


def test_maps_response() -> None:
    out = chat([{"role": "user", "content": "hi"}], FakeAdvisor())
    assert out["answer"] == "Có [a:1]."
    assert out["mode"] == "offline"
    assert out["model"] is None
    assert out["notice"] == "note"
    assert out["listing_ids"] == ["a:1"]
    assert out["listings"][0] == {
        "listing_id": "a:1",
        "title": "Nhà đẹp",
        "ward_new": "Sơn Trà",
        "property_type": "house",
        "price_vnd": 3e9,
        "area_m2": 60.0,
        "source_url": "http://x/1",
    }


def test_defensive_mapping() -> None:
    adv = FakeAdvisor(listings=[{"listing_id": "b", "source_urls": []}], mode="llm", model="m")
    out = chat([{"role": "user", "content": "hi"}], adv)
    row = out["listings"][0]
    assert row["source_url"] is None and row["ward_new"] is None and row["price_vnd"] is None
    assert out["mode"] == "llm" and out["model"] == "m"


def test_filters_roles() -> None:
    adv = FakeAdvisor()
    chat(
        [
            {"role": "system", "content": "x"},
            {"role": "user", "content": "a"},
            {"role": "assistant", "content": "b"},
            {"role": "user", "content": "c"},
        ],
        adv,
    )
    assert [m["role"] for m in adv.seen] == ["user", "assistant", "user"]


@pytest.mark.parametrize(
    "msgs",
    [
        [],
        [{"role": "assistant", "content": "x"}],
        [
            {"role": "user", "content": "x"},
            {"role": "system", "content": "y"},
            {"role": "assistant", "content": "z"},
        ],
    ],
)
def test_last_must_be_user(msgs: list[dict[str, str]]) -> None:
    with pytest.raises(ValueError):
        chat(msgs, FakeAdvisor())
