# Reference data

## Ward map (old wards to new wards, former Da Nang city)

File: `src/dnprice/reference/ward_map_danang.csv` (kept inside the package so
`dnprice.silver.wards` can read it from `uv run`, tests and an installed wheel; there is
no second copy here).

Why it exists: since 1 July 2025 Da Nang has no districts and many wards were merged
(Resolution 1659/NQ-UBTVQH15). Mogi still shows OLD district and ward names; Muaban shows
both. Mapping old names to the new ward puts the same area in one group for the model.

Columns: `district_old, ward_old, ward_new, unit_type_new, share, primary, source`.
`share` is `whole`, or `part` when an old unit was split between two new units (one row per
new unit; `primary` = 1 for the row that `map_ward` returns).

Provenance (all public information):

- Resolution 1659/NQ-UBTVQH15, Article 1, khoan 1-12, as quoted by luatvietnam.vn.
- Vietnamese Wikipedia article of each new unit (which cites the same clauses).
- Several old wards in listings were merged earlier, under Resolution 1251/NQ-UBTVQH15
  (announced 30 Dec 2024: Hai Chau I+II, Phuoc Ninh+Nam Duong+Binh Hien, Binh Thuan+Hoa Thuan
  Dong, Tam Thuan+Xuan Ha, Thac Gian+Vinh Trung, Chinh Gian+Tan Chinh, Thanh Khe Dong+Hoa
  Khe, An Hai Tay+An Hai Dong = "An Hai Nam"). Resolution 1659 lists those merged wards by
  their new names, so the table follows old name -> 2025 name -> final name. Source: Thanh Nien
  article in the `source` column.

Caveats: this is a best-effort table built from secondary sources (the official text on
moj.gov.vn and thuvienphapluat returned 403 to automated clients). Re-check it against the
official resolution. Only Hoa Lien (a commune of Hoa Vang) is split, and which share is larger
is not stated in the text, so the primary row is a guess. Boundary adjustments between
neighbouring wards (for example Thanh Khe Tay and Hoa Minh) are ignored. Names that are
neighbourhoods rather than wards ("Bac My An", "Bac Phu My") and the Mogi pair Hoa Vang/Hoa
Tho (no such commune exists) are deliberately left unmapped.
