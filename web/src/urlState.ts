// Tiny helpers to keep a few UI choices in the URL query so they can be shared.

export function getParam(key: string): string | null {
  try {
    return new URLSearchParams(window.location.search).get(key);
  } catch {
    return null;
  }
}

/** Set (or, with null, remove) a query parameter without reloading. */
export function setParam(key: string, value: string | null, mode: "push" | "replace" = "replace"): void {
  try {
    const url = new URL(window.location.href);
    if (value === null || value === "") url.searchParams.delete(key);
    else url.searchParams.set(key, value);
    const next = url.pathname + url.search + url.hash;
    if (mode === "push") window.history.pushState(null, "", next);
    else window.history.replaceState(null, "", next);
  } catch {
    /* URL not available: the choice just won't be shareable */
  }
}

export function readStored(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

export function writeStored(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* storage unavailable */
  }
}
