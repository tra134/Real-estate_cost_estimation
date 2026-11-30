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

## Decision 2026-11-30: Muaban crawls three Da Nang sale categories

The daily crawl was finding only about 5 new listings a day, and Muaban was read from one category (`ban-nha-da-nang`, houses and villas). Checked with one page request each (robots.txt allows all three; it only blocks `/dashboard/` and `/8zr2/`), using the project User-Agent, 5 s apart:

| Category path under `https://muaban.net/bat-dong-san/` | Content | Notes |
|---|---|---|
| `ban-nha-da-nang` | houses, villas | unchanged |
| `ban-can-ho-chung-cu-da-nang` | apartments | new; page 1 is 20 sale listings, all `city_id` 15 (Da Nang) |
| `ban-dat-da-nang` | land (`dat tho cu`, `dat du an khu dan cu`) | new; page 1 is 20 sale listings, all Da Nang |

Not used: `ban-nha-dat-chung-cu` (national, not Da Nang) and all rental paths. `ban-biet-thu-villa-penthouse-da-nang` is a sub-list of villas already seen through the house category, so it is left out.

Design: a source lists its `feeds` (Muaban: the three paths above, Mogi: one). `--max-pages` applies to each feed, so Muaban asks for up to 3 x `--max-pages` listing pages. A feed that fails is noted in the report and the others still run. A block or robots refusal in any feed ends the source. Frontier keys are still the Muaban listing id, so a listing seen in two feeds is stored once. Mogi's `mua-nha-dat` already covers every type, so it has a single feed.

Request budget per day for Muaban: `daily-crawl.sh` passes `--max-pages 10` and `--max-fetch 600` for Muaban (`DNPRICE_MUABAN_MAX_FETCH`, 200 for Mogi), at 5 s per request: at most 30 listing pages plus 600 detail pages, about 630 requests, around 53 minutes. The request rate is unchanged; only the run is longer. The cap is higher because every listing still online is re-fetched once a day for its daily observation, and three categories show about 600 listings. The frontier fetches never-seen listings first (PR #40), so if the cap is ever reached, new listings are still fetched and only some re-observations are skipped.

Parsing: two apartment and two land samples were saved as scrubbed fixtures (`tests/fixtures/muaban/71387163`, `71399684`, `71384127`, `71384998`). The existing parser already gives `apartment` and `land` with price, area, ward and frontage, so the parser version is unchanged. For apartments `street` falls back to the project name when the address has no `Đường` part.

## Decision 2026-11-30: keep listing photo URLs only

The owner decided that the crawler keeps the **URLs** of each listing's photos (at most 8, https, deduplicated), never the image files. They exist only so the **local** UI can show a photo hotlinked from the source, next to a link to the original listing. Nothing is downloaded, cached or republished. Review this decision, and the terms of both sites, before any public deploy (§3.2: the public demo does not republish photos).

Where the URLs come from (checked on 2 Mogi pages and 1 Muaban page, honest client, robots.txt respected):

- **Mogi:** the `<img>` tags inside the `#top-media` gallery block of the detail page (the first has `src`, the rest `data-src`), host `cloud.mogi.vn`, path `/images/`. The seller avatar, logos and badges sit outside that block and are never read.
- **Muaban:** `images[*].url` in the page's `classified` object (host `cloud.muaban.net`, path `/images/`), falling back to `covers`. Only the `url` string is read; the rest of each image record is dropped as before, and avatar and user fields stay on the denylist.

Safeguards: each source allows one photo host and path (`ingest/images.py`), query strings are cut so a URL cannot carry a token, and a test checks that avatars and seller images never survive. Parsers emit `image_urls` (empty list when none); Silver `listings_current` carries it. A change in photos is **not** a new listing version (versions track price, area, title and description only). Parser versions: `mogi-extract-v2`, `muaban-extract-v2`, `mogi-parse-v3`, `muaban-parse-v3`. Older Bronze records have no `image_urls`, so they parse to an empty list until re-crawled.

## Still to do

- [ ] Count new Da Nang listings per day on Mogi and Muaban for 7 days
- [x] Confirm whether Mogi exposes coordinates: it does not. The only latitude/longitude on a detail page are Mogi's own head-office address in the site-wide JSON-LD block, which is dropped. Location must come from the address text (ward, district, street) and geocoding
- [ ] Confirm the listing page structure on Meeyland and Alonhadat if more volume is needed
- [ ] Consider asking Mogi and Muaban for permission before any public release
