import { useEffect, useRef, useState } from "react";
import type { KeyboardEvent, ReactNode } from "react";
import { api } from "../api/client";
import { ApiError, friendlyError } from "../api/errors";
import type { ChatListing, ChatMessage, ChatResponse } from "../api/types";
import { TYPE_LABEL, formatVnd } from "../format";
import type { PropertyType } from "../api/types";
import { useListingPreview } from "./listingPreviewContext";
import { BotIcon, ChevronDownIcon, CloseIcon, SendIcon } from "./icons";
import "./ChatWidget.css";

interface Turn {
  message: ChatMessage;
  response?: ChatResponse;
}

const MAX_HISTORY = 20;

function renderAnswer(text: string, listings: ChatListing[], onOpen: (id: string) => void): ReactNode[] {
  const known = new Set(listings.map((l) => l.listing_id));
  return text.split(/(\[[^\][]+\])/g).map((part, i) => {
    const m = /^\[([^\][]+)\]$/.exec(part);
    if (m && known.has(m[1])) {
      return (
        <button key={i} type="button" className="cite" onClick={() => onOpen(m[1])} aria-haspopup="dialog">
          {part}
        </button>
      );
    }
    return part;
  });
}

function MiniCard({ l, onOpen }: { l: ChatListing; onOpen: (id: string) => void }) {
  const type = l.property_type && l.property_type in TYPE_LABEL ? TYPE_LABEL[l.property_type as PropertyType] : null;
  const meta = [
    type,
    l.ward_new,
    l.area_m2 != null ? `${l.area_m2} m²` : null,
  ].filter(Boolean);
  return (
    <li className="mini">
      <button type="button" className="mini-open" onClick={() => onOpen(l.listing_id)} aria-haspopup="dialog">
        <span className="mini-price">{l.price_vnd != null ? formatVnd(l.price_vnd) : "Thỏa thuận"}</span>
        <span className="mini-title">{l.title || l.listing_id}</span>
        {meta.length > 0 && <span className="mini-meta muted">{meta.join(" · ")}</span>}
        <span className="mini-go">Xem chi tiết</span>
      </button>
      {l.source_url && l.source_url !== "#" && (
        <a className="mini-src" href={l.source_url} target="_blank" rel="noopener noreferrer">
          Xem tin gốc ↗
        </a>
      )}
    </li>
  );
}

const SUGGESTIONS = [
  "Tôi có 3 tỷ, muốn mua nhà 2 phòng ngủ ở Sơn Trà.",
  "Căn hộ nào dưới 2 tỷ ở Hải Châu?",
];

export default function ChatWidget() {
  const [open, setOpen] = useState(false);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [waitUntil, setWaitUntil] = useState(0); // epoch ms, set after a 429
  const [now, setNow] = useState(() => Date.now());
  const { open: openListing } = useListingPreview();
  const launcher = useRef<HTMLButtonElement>(null);
  const textarea = useRef<HTMLTextAreaElement>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const wasOpen = useRef(false);

  // Focus: into the input when opened, back to the launcher when closed.
  useEffect(() => {
    if (open) textarea.current?.focus();
    else if (wasOpen.current) launcher.current?.focus();
    wasOpen.current = open;
  }, [open]);

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ block: "end" });
  }, [turns, loading, error, open]);

  // Tick once a second while rate-limited so the message and Send button update.
  useEffect(() => {
    if (waitUntil <= Date.now()) return;
    const id = setInterval(() => {
      const t = Date.now();
      setNow(t);
      if (t >= waitUntil) {
        clearInterval(id);
        setError(null);
      }
    }, 1000);
    return () => clearInterval(id);
  }, [waitUntil]);

  const waitLeft = Math.max(0, Math.ceil((waitUntil - now) / 1000));

  async function send(text?: string) {
    const content = (text ?? input).trim();
    if (!content || loading || waitLeft > 0) return;
    const next: Turn[] = [...turns, { message: { role: "user", content } }];
    setTurns(next);
    setInput("");
    setError(null);
    setLoading(true);
    try {
      const history = next.map((t) => t.message).slice(-MAX_HISTORY);
      const res = await api.chat(history);
      setTurns([...next, { message: { role: "assistant", content: res.answer }, response: res }]);
    } catch (e) {
      setError(friendlyError(e, "câu hỏi"));
      if (e instanceof ApiError && e.status === 429) {
        const secs = e.retryAfter ?? 30;
        setNow(Date.now());
        setWaitUntil(Date.now() + secs * 1000);
        setInput(content); // give the question back so it can be re-sent
        setTurns(turns);
      }
    } finally {
      setLoading(false);
    }
  }

  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      void send();
    }
  }

  function onPanelKeyDown(e: KeyboardEvent<HTMLElement>) {
    if (e.key === "Escape") {
      e.stopPropagation();
      setOpen(false);
    }
  }

  const cited = (r: ChatResponse) => r.listings.filter((l) => r.listing_ids.includes(l.listing_id));

  return (
    <>
      <button
        ref={launcher}
        type="button"
        className="chat-launcher"
        hidden={open}
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={() => setOpen(true)}
      >
        <BotIcon />
        <span>AI tư vấn, hỗ trợ</span>
      </button>

      {open && (
        <section className="chat-panel" role="dialog" aria-label="AI tư vấn, hỗ trợ" onKeyDown={onPanelKeyDown}>
          <header className="chat-head">
            <span className="chat-avatar">
              <BotIcon />
            </span>
            <div className="chat-head-text">
              <h2>AI tư vấn, hỗ trợ</h2>
              <p className="small">Hỏi về tin rao và giá nhà đất Đà Nẵng</p>
            </div>
            {turns.length > 0 && (
              <button
                type="button"
                className="chat-hbtn"
                onClick={() => {
                  setTurns([]);
                  setError(null);
                }}
              >
                Làm mới
              </button>
            )}
            <button type="button" className="chat-hbtn icon" onClick={() => setOpen(false)} aria-label="Thu nhỏ cửa sổ chat">
              <span className="only-desktop">
                <ChevronDownIcon />
              </span>
              <span className="only-mobile">
                <CloseIcon />
              </span>
            </button>
          </header>

          <div className="chat-log" role="log" aria-live="polite" aria-label="Cuộc trò chuyện">
            {turns.length === 0 && (
              <div className="chat-empty">
                <p>Xin chào! Mô tả nhu cầu của bạn (ngân sách, khu vực, số phòng ngủ), tôi sẽ gợi ý các tin phù hợp.</p>
                {SUGGESTIONS.map((s) => (
                  <button key={s} type="button" className="suggest secondary" onClick={() => void send(s)} disabled={loading || waitLeft > 0}>
                    {s}
                  </button>
                ))}
              </div>
            )}
            {turns.map((t, i) =>
              t.message.role === "user" ? (
                <div key={i} className="bubble user">
                  {t.message.content}
                </div>
              ) : (
                <div key={i} className="bubble assistant">
                  <div className="text">{renderAnswer(t.message.content, t.response?.listings ?? [], openListing)}</div>
                  {t.response && cited(t.response).length > 0 && (
                    <ul className="minis">
                      {cited(t.response).map((l) => (
                        <MiniCard key={l.listing_id} l={l} onOpen={openListing} />
                      ))}
                    </ul>
                  )}
                  {t.response?.mode === "offline" && (
                    <p className="note small">Chế độ ngoại tuyến: trả lời theo bộ lọc, không dùng mô hình ngôn ngữ.</p>
                  )}
                  {t.response?.notice && <p className="note small">{t.response.notice}</p>}
                </div>
              ),
            )}
            {loading && <p className="muted small">Đang trả lời…</p>}
            {error && (
              <p className="alert small" role="alert">
                {waitLeft > 0 ? `${error.replace(/\s*\d+\s*giây\.?$/, "")} (${waitLeft} giây)` : error}
              </p>
            )}
            <div ref={endRef} />
          </div>

          <div className="chat-input">
            <textarea
              ref={textarea}
              rows={2}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={onKeyDown}
              placeholder="Nhập câu hỏi…"
              aria-label="Câu hỏi"
            />
            <button type="button" className="send" onClick={() => void send()} disabled={loading || waitLeft > 0 || !input.trim()} aria-label="Gửi">
              <SendIcon />
            </button>
          </div>
          <p className="chat-foot muted small">Câu trả lời mang tính tham khảo, dựa trên giá rao bán.</p>
        </section>
      )}
    </>
  );
}
