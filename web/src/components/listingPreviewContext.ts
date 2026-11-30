import { createContext, useContext } from "react";

export interface ListingPreviewApi {
  /** Open the in-site preview for a listing id (also puts ?listing=<id> in the URL). */
  open: (listingId: string) => void;
}

export const ListingPreviewContext = createContext<ListingPreviewApi>({ open: () => undefined });

export function useListingPreview(): ListingPreviewApi {
  return useContext(ListingPreviewContext);
}
