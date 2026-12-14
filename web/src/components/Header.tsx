import { useEffect, useRef, useState } from "react";
import type { Theme } from "../theme";
import { LogoIcon, MenuIcon, MoonIcon, SunIcon } from "./icons";
import "./Header.css";

export type Tab = "predict" | "market" | "listings" | "ops";

// The ops tab shows crawl logs and monitor files that the public image does not have.
const PUBLIC_BUILD = import.meta.env.VITE_PUBLIC === "1";

const TABS: { id: Tab; label: string }[] = [
  { id: "predict", label: "Định giá" },
  { id: "market", label: "Thị trường" },
  { id: "listings", label: "Tin rao mới" },
  ...(PUBLIC_BUILD ? [] : [{ id: "ops" as const, label: "Vận hành" }]),
];

interface Props {
  tab: Tab;
  onTab: (t: Tab) => void;
  theme: Theme;
  onToggleTheme: () => void;
}

export default function Header({ tab, onTab, theme, onToggleTheme }: Props) {
  const [open, setOpen] = useState(false);
  const menuBtn = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        menuBtn.current?.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

  const go = (t: Tab) => {
    onTab(t);
    setOpen(false);
  };

  return (
    <header className="site-header">
      <div className="site-header-inner">
        <a
          className="brand"
          href="#top"
          onClick={(e) => {
            e.preventDefault();
            go("predict");
          }}
        >
          <LogoIcon />
          <span>
            DaNang <b>Price</b>
          </span>
        </a>

        <nav className={"main-nav" + (open ? " open" : "")} id="main-nav" aria-label="Điều hướng chính">
          <ul>
            {TABS.map((t) => (
              <li key={t.id}>
                <button
                  type="button"
                  className="nav-link"
                  aria-current={tab === t.id ? "page" : undefined}
                  onClick={() => go(t.id)}
                >
                  {t.label}
                </button>
              </li>
            ))}
          </ul>
        </nav>

        <div className="header-actions">
          <button
            type="button"
            className="icon-btn secondary"
            onClick={onToggleTheme}
            aria-label={theme === "dark" ? "Chuyển sang giao diện sáng" : "Chuyển sang giao diện tối"}
            title={theme === "dark" ? "Giao diện sáng" : "Giao diện tối"}
          >
            {theme === "dark" ? <SunIcon /> : <MoonIcon />}
          </button>
          <button
            ref={menuBtn}
            type="button"
            className="icon-btn secondary menu-btn"
            aria-expanded={open}
            aria-controls="main-nav"
            aria-label={open ? "Đóng menu" : "Mở menu"}
            onClick={() => setOpen((o) => !o)}
          >
            <MenuIcon open={open} />
          </button>
        </div>
      </div>
    </header>
  );
}
