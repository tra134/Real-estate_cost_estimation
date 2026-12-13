"""Request and response models. Mirrors `web/src/api/types.ts`; keep the two in sync."""

from typing import Literal

from pydantic import BaseModel, Field

PropertyType = Literal["house", "apartment", "land", "villa", "shophouse"]
ListingPropertyType = Literal["house", "apartment", "land", "villa", "shophouse", "other"]
LegalStatus = Literal["so_do", "so_hong", "so_chung", "hdmb", "dang_cho_so", "other"]


class PredictRequest(BaseModel):
    property_type: PropertyType
    ward_new: str = Field(min_length=1)
    area_m2: float = Field(gt=0)
    street: str | None = None
    frontage_m: float | None = Field(default=None, gt=0)
    road_width_m: float | None = Field(default=None, gt=0)
    floors: int | None = Field(default=None, ge=0)
    bedrooms: int | None = Field(default=None, ge=0)
    legal_status: LegalStatus | None = None


class PriceFactor(BaseModel):
    name: str
    effect_vnd: float


class Comparable(BaseModel):
    listing_id: str
    source_url: str
    title: str
    property_type: PropertyType
    ward_new: str
    area_m2: float
    price_vnd: float
    price_per_m2_vnd: float
    similarity: float  # 1 = identical on every compared field, falls towards 0
    first_seen_at: str


class PredictResponse(BaseModel):
    price_vnd: float
    interval_low_vnd: float
    interval_high_vnd: float
    interval_level: float
    price_per_m2_vnd: float
    model_version: str
    factors: list[PriceFactor]
    comparables: list[Comparable]
    comparable_level: Literal["ward_type", "city_type", "city_all"]
    comparable_count: int
    neighbour_count: int


class WardMarket(BaseModel):
    ward_new: str
    property_type: PropertyType
    listings: int
    median_price_per_m2_vnd: float
    change_28d: float | None


class TrendPoint(BaseModel):
    date: str
    property_type: PropertyType
    median_price_per_m2_vnd: float
    listings: int


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=2000)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=20)


class ChatListing(BaseModel):
    listing_id: str
    title: str
    ward_new: str | None
    property_type: str
    price_vnd: float
    area_m2: float
    source_url: str | None


class ChatResponse(BaseModel):
    answer: str
    mode: Literal["llm", "offline"]
    model: str | None
    listing_ids: list[str]
    listings: list[ChatListing]
    notice: str | None


class ListingCard(BaseModel):
    """A public listing card. No description and no contact fields, by design."""

    listing_id: str
    source: str
    source_url: str | None
    title: str
    property_type: ListingPropertyType
    price_vnd: float | None
    area_m2: float | None
    price_per_m2_vnd: float | None
    bedrooms: int | None
    floors: int | None
    ward_new: str | None
    street: str | None
    address: str
    first_seen_at: str | None
    image_url: str | None
    image_urls: list[str]


class ListingsResponse(BaseModel):
    total: int
    items: list[ListingCard]


class TrendPointV2(BaseModel):
    period_start: str
    median_price_per_m2_vnd: float | None
    listing_count: int
    low_data: bool
    partial: bool
    backlog: bool


class TrendChange(BaseModel):
    first_to_last_pct: float | None
    last_period_pct: float | None
    periods_with_data: int


class PriceChanges(BaseModel):
    listings_tracked: int
    up: int
    down: int
    median_change_pct: float | None


class MarketTrendResponse(BaseModel):
    ward: str | None
    property_type: ListingPropertyType | None
    interval: Literal["day", "week", "month"]
    points: list[TrendPointV2]
    city_points: list[TrendPointV2]
    change: TrendChange
    price_changes: PriceChanges
    low_data: bool
    note: str | None


class PricePoint(BaseModel):
    date: str
    price_vnd: float | None


class OtherSource(BaseModel):
    listing_id: str
    source: str
    source_url: str | None
    price_vnd: float | None


class ListingDetail(ListingCard):
    """A listing for the preview page. No description and no contact fields, by design."""

    bathrooms: int | None
    frontage_m: float | None
    road_width_m: float | None
    direction: str | None
    legal_status: str | None
    ward_old: str | None
    posted_at: str | None
    last_seen_at: str | None
    days_observed: int | None
    price_history: list[PricePoint]
    ward_median_price_per_m2_vnd: float | None
    vs_ward_pct: float | None
    other_sources: list[OtherSource]
