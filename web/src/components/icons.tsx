import type { PropertyType } from "../api/types";

const base = {
  width: 20,
  height: 20,
  viewBox: "0 0 24 24",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 2,
  strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const,
  "aria-hidden": true,
  focusable: false,
};

export function SunIcon() {
  return (
    <svg {...base}>
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
    </svg>
  );
}

export function MoonIcon() {
  return (
    <svg {...base}>
      <path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" />
    </svg>
  );
}

export function MenuIcon({ open }: { open: boolean }) {
  return (
    <svg {...base}>{open ? <path d="M6 6l12 12M18 6L6 18" /> : <path d="M4 7h16M4 12h16M4 17h16" />}</svg>
  );
}

export function CloseIcon() {
  return (
    <svg {...base}>
      <path d="M6 6l12 12M18 6L6 18" />
    </svg>
  );
}

export function ChevronDownIcon() {
  return (
    <svg {...base}>
      <path d="M6 9l6 6 6-6" />
    </svg>
  );
}

export function ChevronLeftIcon() {
  return (
    <svg {...base}>
      <path d="M15 6l-6 6 6 6" />
    </svg>
  );
}

export function ChevronRightIcon() {
  return (
    <svg {...base}>
      <path d="M9 6l6 6-6 6" />
    </svg>
  );
}

export function BotIcon({ size = 24 }: { size?: number }) {
  return (
    <svg {...base} width={size} height={size}>
      <path d="M12 3v3" />
      <circle cx="12" cy="2.6" r="0.8" fill="currentColor" />
      <rect x="4" y="6" width="16" height="12" rx="4" />
      <circle cx="9" cy="12" r="1.3" fill="currentColor" stroke="none" />
      <circle cx="15" cy="12" r="1.3" fill="currentColor" stroke="none" />
      <path d="M9.5 15.2c.8.5 1.6.7 2.5.7s1.7-.2 2.5-.7" />
      <path d="M2 11v3M22 11v3M9 18v2.5l3-2.5" />
    </svg>
  );
}

export function SendIcon() {
  return (
    <svg {...base}>
      <path d="M22 2L11 13M22 2l-7 20-4-9-9-4z" />
    </svg>
  );
}

export function LogoIcon() {
  return (
    <svg width="28" height="28" viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <rect width="32" height="32" rx="8" fill="var(--primary)" />
      <path d="M7 16.5L16 8l9 8.5" fill="none" stroke="var(--primary-text)" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M10 15v8h12v-8" fill="none" stroke="var(--primary-text)" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M5 26c3-2 6 2 9 0s6 2 9 0 4 1 4 1" fill="none" stroke="var(--price-soft)" strokeWidth="1.6" strokeLinecap="round" />
    </svg>
  );
}

/** Placeholder picture shown when a listing has no usable photo. */
export function PropertyArt({ type }: { type: PropertyType | null }) {
  const common = { viewBox: "0 0 160 120", "aria-hidden": true, focusable: false, preserveAspectRatio: "xMidYMid slice" as const };
  const sky = <rect width="160" height="120" fill="var(--primary-soft)" />;
  const sun = <circle cx="130" cy="26" r="11" fill="var(--price)" opacity="0.85" />;
  const ground = <rect y="98" width="160" height="22" fill="var(--teal-soft)" />;
  const line = { stroke: "var(--primary)", strokeWidth: 2.5, strokeLinejoin: "round" as const, strokeLinecap: "round" as const };
  switch (type) {
    case "apartment":
      return (
        <svg {...common}>
          {sky}{sun}{ground}
          <rect x="52" y="20" width="56" height="78" rx="3" fill="var(--surface)" {...line} />
          {[0, 1, 2, 3].flatMap((r) =>
            [0, 1, 2].map((c) => (
              <rect key={`${r}${c}`} x={60 + c * 16} y={28 + r * 17} width="9" height="9" rx="1.5" fill="var(--teal)" opacity="0.7" />
            )),
          )}
          <rect x="74" y="84" width="12" height="14" fill="var(--price)" />
        </svg>
      );
    case "land":
      return (
        <svg {...common}>
          {sky}{sun}
          <path d="M0 78c30-10 60-4 90-8s50-6 70 0v50H0z" fill="var(--teal-soft)" />
          <path d="M30 108l22-30h66l-14 30z" fill="var(--surface)" {...line} strokeDasharray="5 4" />
          <path d="M52 78v-14M118 78V64" {...line} />
          <path d="M52 64l16 5-16 5z" fill="var(--price)" />
        </svg>
      );
    case "villa":
      return (
        <svg {...common}>
          {sky}{sun}{ground}
          <rect x="30" y="56" width="100" height="42" fill="var(--surface)" {...line} />
          <path d="M24 58L80 24l56 34z" fill="var(--price-soft)" {...line} />
          <rect x="70" y="72" width="20" height="26" fill="var(--teal)" opacity="0.8" />
          <rect x="40" y="68" width="18" height="14" fill="var(--primary)" opacity="0.5" />
          <rect x="102" y="68" width="18" height="14" fill="var(--primary)" opacity="0.5" />
          <circle cx="16" cy="88" r="9" fill="var(--teal)" opacity="0.6" />
          <rect x="15" y="92" width="2" height="8" fill="var(--teal)" />
        </svg>
      );
    case "shophouse":
      return (
        <svg {...common}>
          {sky}{sun}{ground}
          <rect x="38" y="26" width="84" height="72" fill="var(--surface)" {...line} />
          <path d="M34 54h92l-6 12H40z" fill="var(--price)" opacity="0.9" />
          <rect x="46" y="34" width="22" height="14" fill="var(--primary)" opacity="0.5" />
          <rect x="92" y="34" width="22" height="14" fill="var(--primary)" opacity="0.5" />
          <rect x="48" y="72" width="64" height="26" fill="var(--teal)" opacity="0.35" />
          <rect x="74" y="78" width="12" height="20" fill="var(--teal)" />
        </svg>
      );
    default:
      return (
        <svg {...common}>
          {sky}{sun}{ground}
          <rect x="44" y="52" width="72" height="46" fill="var(--surface)" {...line} />
          <path d="M38 54L80 22l42 32z" fill="var(--price-soft)" {...line} />
          <rect x="72" y="70" width="16" height="28" fill="var(--teal)" opacity="0.85" />
          <rect x="50" y="62" width="14" height="12" fill="var(--primary)" opacity="0.5" />
          <rect x="96" y="62" width="14" height="12" fill="var(--primary)" opacity="0.5" />
        </svg>
      );
  }
}
