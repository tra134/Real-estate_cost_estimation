import { useState } from "react";
import type { Listing } from "../api/types";
import { SOURCE_LABEL, TYPE_LABEL, formatDate, formatPpm2, formatVnd } from "../format";
import { PropertyArt } from "./icons";
import { useListingPreview } from "./listingPreviewContext";

export default function ListingCard({ l }: { l: Listing }) {
  const [broken, setBroken] = useState(false);
  const { open } = useListingPreview();
  const showPhoto = !!l.image_url && !broken;
  const address = l.address || [l.street, l.ward_new].filter(Boolean).join(", ");
  const type = l.property_type ? TYPE_LABEL[l.property_type] : null;

  return (
    <article className="lcard">
      <div className="lcard-photo">
        {showPhoto ? (
          <img
            src={l.image_url!}
            alt=""
            loading="lazy"
            referrerPolicy="no-referrer"
            onError={() => setBroken(true)}
          />
        ) : (
          <PropertyArt type={l.property_type} />
        )}
        <span className={`badge src-${l.source}`}>{SOURCE_LABEL[l.source] ?? l.source}</span>
        {type && <span className="badge type">{type}</span>}
      </div>
      <div className="lcard-body">
        <p className="lcard-price">
          {l.price_vnd != null ? formatVnd(l.price_vnd) : "Thỏa thuận"}
          {l.price_per_m2_vnd != null && <span className="ppm"> · {formatPpm2(l.price_per_m2_vnd)}</span>}
        </p>
        <h3 className="lcard-title">
          <button type="button" className="lcard-open" onClick={() => open(l.listing_id)} aria-haspopup="dialog">
            <span className="lcard-title-text">{l.title}</span>
          </button>
        </h3>
        <ul className="lcard-facts" aria-label="Thông số">
          {l.area_m2 != null && <li>{l.area_m2} m²</li>}
          {l.bedrooms != null && <li>{l.bedrooms} phòng ngủ</li>}
          {l.floors != null && <li>{l.floors} tầng</li>}
        </ul>
        {address && <p className="lcard-addr muted small">{address}</p>}
        <div className="lcard-foot">
          <span className="muted small">{formatDate(l.first_seen_at)}</span>
          <a href={l.source_url} target="_blank" rel="noopener noreferrer">
            Xem tin gốc ↗
          </a>
        </div>
      </div>
    </article>
  );
}
