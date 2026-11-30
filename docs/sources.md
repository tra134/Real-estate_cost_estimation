# Data source evaluation

Week-1 source check for `plan.md` §3.1. Last checked: 2026-11-09.

Method: `robots.txt`, a keyword scan of each site's terms pages, and one request per page with an honest client name (`DanangPriceResearch/0.1`). The scan only looked for clauses on copying and automated access. It is not a legal review, and finding no ban is not the same as having permission.

## Decisions

| Source | Status | Reason |
|---|---|---|
| **Mogi** | **Use first** | Allowed by `robots.txt` and reachable. Detail page has nearly all needed fields |
| **Muaban** | **Use first** | Allowed by `robots.txt` and reachable. Structured listing data. Volume looks low, to be measured |
| Meeyland | Hold | HTML pages only. Listing page structure not yet confirmed |
| Alonhadat | Hold | No terms page found. Listing page structure not yet confirmed |
| Batdongsan | **Dropped** | HTTP 403 bot challenge |
| Nhatot / Chotot | **Dropped** | HTTP 403 bot challenge |

A dropped source stays dropped unless the site offers permitted access, such as an official API or written permission.

## Crawl rules per source

| Source | Off limits (`robots.txt`) | Notes |
|---|---|---|
| Mogi | `/api/`, `/Property/`, `/MarketPrice/`, `/template/`, `/trang-ca-nhan/` | Crawl public listing pages only |
| Muaban | `/dashboard/`, `/8zr2/` | Page data includes `phone_display` and `phone_enc`, which must be dropped before storage |
| Meeyland | `/_next/*`, `/api/*`, `/user/*`, `/users.meeyland/*`, `/meeychat/*`, `/livechat/*`, `/images/*`, `/fonts/*` | The `_next/data` JSON route used by BKPrice is disallowed. HTML pages only |
| Alonhadat | `/publish/handler/*`, `/publish/form/*`, `/can-mua*`, `/can-thue*`, `/nha-dat/can-mua*`, `/nha-dat/can-thue*` | Could be used only once its terms are found and read |

## Field coverage (one sample detail page each)

| Field | Mogi | Muaban |
|---|---|---|
| Price, area, bedrooms, floors, legal status, ward, posted date | Yes | Yes |
| Frontage | Yes | Yes |
| Road or alley width | Not detected | Yes |
| Direction | Not detected | Not detected |
| Coordinates | **No** (checked 2026-11-10) | **No**: `lat_lng` exists but was empty on all 22 sampled listings |
| Stable listing ID | Yes | Yes |
| Phone-like strings in visible text | Yes, must scrub | Yes, must scrub |

Without coordinates, geocoding quality (§3.4) becomes the main risk to the location features.

## Volume: not yet known

Totals shown on listing pages were 179 (Muaban), 1,123 (Meeyland, apartments only) and 39,919 (Alonhadat). These are unverified and may not be comparable. New listings per day can only be measured by running a daily count for about a week.

## Terms of use

- **Mogi and Muaban:** no clause naming scraping or bots was found. Both platform rules say members must not copy, distribute or create similar tools of the service for a third party without consent
- **Meeyland:** the terms page had no matching clause
- **Alonhadat:** no terms link was found on the home page

How v1 stays within these limits: non-commercial use, low request rates, no contact details stored, and no republishing of listing text, photos or contact details (§3.2).

Terms can change without notice, so re-check every source before any public release or if the project's purpose changes.

## Listing order check (2026-11-30)

Question: does the default listing order hide new listings behind boosted ones, so the daily crawl keeps seeing the same ones? Checked with about 6 requests per site, honest client name, `robots.txt` read first (neither site disallows query parameters or the listing paths; Mogi only blocks `gclid`/`wbraid` URLs).

- **Mogi:** the sort dropdown is built by JavaScript (`/content/list.js`). Its options are `publish_desc` (labelled "Mặc định", sent as no parameter), `price_asc`, `price_desc`, `area_asc`, `area_desc`, passed as `?s=`. There is no separate newest-first option: the default already is posting date, newest first. Page 1 shows 8 listings dated "Hôm nay", then 25/11, 24/11, 24/11, 23/11, 22/11, 20/11, 20/11. The `?d=N` days filter returned "no results" for N=1 and 3, so it is not usable. `?sort=`, `?sp=` are ignored
- **Muaban:** the filter data lists "Sắp xếp" (field `sort`): 0 default, 1 "Mới nhất", 2 and 3 by price. `?sort=1` returns the same 20 listings as the default, with only the order inside the midnight batch changed. Default page 1 is already ordered by `publish_at` descending: 6 listings published 05:01 to 15:52 today, then about 14 stamped 00:00 to 00:05 today. Those midnight stamps include old listing IDs (for example 70613131 against 7140xxxx for today's), so the site refreshes the posting time of existing listings daily
- **Decision:** no change to `listing_page_url` for either source. Neither default order is a boosted ranking, so a sort parameter would not surface more new listings. The low `new=` counts mostly reflect real supply plus daily refreshes of old listings. Detection of genuinely new listings already works because a refreshed listing keeps its ID
- **Muaban category:** `ban-nha-da-nang` covers houses, alley houses, frontage houses and villas. A broader national category `ban-nha-dat-chung-cu` exists (houses, land, apartments), but no Da Nang-wide one was found on the page. Not switched. Apartments and land would need separate Da Nang category URLs and a check that `parse/muaban.py` maps them to property types

## Still to do

- [ ] Count new Da Nang listings per day on Mogi and Muaban for 7 days
- [x] Confirm whether Mogi exposes coordinates: it does not. The only latitude/longitude on a detail page are Mogi's own head-office address in the site-wide JSON-LD block, which is dropped. Location must come from the address text (ward, district, street) and geocoding
- [ ] Confirm the listing page structure on Meeyland and Alonhadat if more volume is needed
- [ ] Consider asking Mogi and Muaban for permission before any public release
