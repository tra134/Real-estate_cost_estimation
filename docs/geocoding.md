# Geocoding options

For `plan.md` §3.4. Last checked: 2026-11-17. No geocoding service was called while writing this.

Problem: Mogi and Muaban give no coordinates (`docs/sources.md`). About 300 to 1,000 new listings a day arrive, and most addresses are only a street plus a ward. We need `lat`, `lon` and `geo_precision` (`exact | street | ward`) without paying for a server.

Two facts shape the choice:

- A street plus ward cannot be pinned to a house. The best honest answer is a point on the street, so `street` precision is the realistic ceiling for most rows. Any provider returns about the same thing.
- The same street and ward repeat constantly. Da Nang has a few thousand streets, so after the first weeks nearly every listing is a cache hit and the real volume is only a few dozen new keys a day.

## Options

| | Goong | Public Nominatim | Self-hosted Nominatim or Photon | Offline street centroid from OSM |
|---|---|---|---|---|
| Cost | Free tier, paid above it | Free | Free, but your hardware | Free |
| Network at run time | Yes | Yes | Local only | None |
| Bulk and scheduled use | Within quota | Discouraged, 4 requests/min if scheduled | Unlimited | Unlimited |
| Vietnam address quality | Best (local data) | Fair, thin house numbers | Same as Nominatim | Street level only, which is all we have |
| Setup effort | Account and key | None | High | Medium, one script, once |
| Main risk | Terms on storing results, quota | Policy ban | Laptop disk, RAM, upkeep | Street name mismatches |

### Goong

- Vietnamese provider with local map data. Its help page lists a REST API key limit of 30,000 requests per month on the free key ([docs.goong.io/help](https://docs.goong.io/help/), fetched 2026-11-17). That is enough for the cache-miss volume above.
- **Not verified:** the paid rates, and whether its terms allow storing results in our own database. I found no terms or pricing page I could read. This matters, because our whole design stores results. Read the terms and ask Goong in writing before relying on it.
- Needs an account, which the owner must create.

### Public Nominatim (nominatim.openstreetmap.org)

Policy ([operations.osmfoundation.org/policies/nominatim](https://operations.osmfoundation.org/policies/nominatim/), fetched 2026-11-17):

- Maximum 1 request per second for the whole application.
- Results must be cached on our side. Clients that repeat queries may be blocked.
- Bulk geocoding is discouraged. Scripts that run longer than a day or on a schedule are capped at 4 requests per minute. A daily crawl is exactly that.
- A real identifying User-Agent or Referer is required.

At 4 per minute we could do about 5,700 a day, which would technically cover cache misses, but the policy points regular users to a third-party provider or their own instance. It is a stopgap, not a plan.

### Self-hosted Nominatim or Photon

- Nominatim's installation page gives numbers only for a full planet import: 1 TB or more of disk and 128 GB of RAM or more recommended, days of import time. It says nothing for a country extract ([nominatim.org install guide](https://nominatim.org/release-docs/latest/admin/Installation/), fetched 2026-11-17).
- The Vietnam extract is 317 MB as a `.pbf` file ([Geofabrik](https://download.geofabrik.de/asia/vietnam.html), fetched 2026-11-17, data to 2026-11-15, licence ODbL). A country import is far smaller than the planet, but I found no official figure. Expect tens of GB of disk and hours of import, plus a PostgreSQL server running on the laptop. I have not measured this.
- It also needs PostGIS and updates. That is a lot of operations for a beginner and for a laptop that is already the crawl server.

### Offline street centroid from an OSM Da Nang extract

- Download Vietnam (or cut out Da Nang) from Geofabrik, read the `highway` ways that have a `name`, fold the names with the project's `fold`, and store one table: folded street name, centroid (or mid-point of the longest way), ward if known. Output is a small CSV or SQLite file, a few MB.
- Look-up is local and instant: key is folded street plus ward, as in `GeoQuery.key()`. If the street is unknown, fall back to a ward centroid, which is the `ward` precision.
- Matching ward: OSM ways do not carry the Vietnamese ward reliably. Use the ward boundary polygons from OSM if present, or accept that a street longer than one ward gets one centroid and an overall `street` precision. A long street such as Nguyễn Văn Linh then has a centroid that can be kilometres from the listing. That is a real accuracy limit, and it is the same limit other providers have when given only a street.
- Needs no account, no network at run time, and respects ODbL by crediting OpenStreetMap contributors. It needs an offline tool to read the `.pbf` file. A pure-stdlib reader is possible but slow to write. Doing the extract once in Colab or with a one-off tool keeps the laptop code stdlib-only. The output file is small and checked once.
- ODbL share-alike applies to a published derived database. Keeping the table private and publishing only model results avoids the question. Re-check before any public release.

## Recommendation

**Use the offline street-centroid approach, with the `CachedGeocoder` in front of it, and keep Goong as an optional later upgrade.**

In plain words: the laptop learns Da Nang's street names and positions from a free map file once, then answers every listing from that local table. Nothing to pay, nothing that can ban us, nothing that can go offline, and no account for you to manage.

Main reason: our data is street plus ward, and street level is the best any provider can do for it. Paying for or hosting a full geocoder buys house-number accuracy that our listings do not contain. The local table also scores the same address the same way every day, which keeps training and live predictions consistent.

How it fits the code: write the street-centroid table as a class that implements the `Geocoder` protocol in `src/dnprice/geo/geocode.py`. Keep the cache. If later measurements show many streets are mismatched, add Goong behind the same protocol for the misses only, after its terms on storing results are confirmed.

Next steps, in order:

1. Build the street table from the Geofabrik extract (one-off, Colab if needed). Check how many of the streets in the silver listings match.
2. Report the match rate by ward, and record `geo_precision` per listing as a model feature and an evaluation slice (`plan.md` §3.4).
3. Only if the match rate is poor, evaluate Goong and read its terms first.

## Result (2026-12-14)

Built on the laptop, not Colab: the Geofabrik Vietnam extract (336 MB, ODbL) was cut to the
Da Nang box with a two-pass `pyosmium` script (nodes in the box, then named highway ways that
touch them; 77 s, no node-location index, run with `uv run --no-project --with osmium` so the
project gains no dependency). The cut file `data/reference/osm/danang-roads.osm.gz` is 11 MB.

- `dn build-street-table`: 3,770 rows from 8,446 named ways, 813,126 nodes in the box.
- `dn geo-match` on 1,181 Silver listings: 97.2% have a street, **81.3% of those match**
  (933 listings). By ward: Hòa Cường 97%, An Hải 94%, Hải Châu 91%, Thanh Khê 88%, Ngũ Hành
  Sơn 70%, Hòa Tiến 39%, Bà Nà 17%. Misses are mostly not streets: ward names put in the
  street field ("Phường Hoà Quý"), project names ("Sun Saphia Residence"), lot numbers and
  provincial road codes ("DT605").
- No ward-specific rows: OSM ways here carry no ward tag, so every point is `street` precision.
- `h3` is the optional `geo` extra (`uv sync --extra geo`); with it every geocoded listing
  gets `h3_r9`. Silver was rebuilt for all Bronze days so `listings_current` carries
  lat/lon/geo_precision/h3_r9 for the 933 matches. `dn silver` picks up the table by default
  from now on.

Still open: the scope-polygon audit needs ward polygons (OSM admin boundaries for the post-2025
wards are not checked yet), and lat/lon is not yet used by `/predict` or the model. The match
rate is good enough that Goong is not needed now.

