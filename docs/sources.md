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

## Still to do

- [ ] Count new Da Nang listings per day on Mogi and Muaban for 7 days
- [x] Confirm whether Mogi exposes coordinates: it does not. The only latitude/longitude on a detail page are Mogi's own head-office address in the site-wide JSON-LD block, which is dropped. Location must come from the address text (ward, district, street) and geocoding
- [ ] Confirm the listing page structure on Meeyland and Alonhadat if more volume is needed
- [ ] Consider asking Mogi and Muaban for permission before any public release
