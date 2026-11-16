import { useEffect, useRef, useState } from "react";
import type { KeyboardEvent, ReactNode } from "react";
import { api } from "../api/client";
import type { ChatListing, ChatMessage, ChatResponse } from "../api/types";
import { formatVnd } from "../format";
import "./ChatPage.css";

interface Turn {
  message: ChatMessage;
  response?: ChatResponse;
}

const MAX_HISTORY = 20;

function renderAnswer(text: string, listings: ChatListing[]): ReactNode[] {
  const urls = new Map(listings.map((l) => [l.listing_id, l.source_url]));
  return text.split(/(\[[^\][]+\])/g).map((part, i) => {
    const m = /^\[([^\][]+)\]$/.exec(part);
    const url = m ? urls.get(m[1]) : null;
    if (m && url) {
      return (
        <a key={i} href={url} target="_blank" rel="noreferrer">
          {part}
        </a>
      );
    }
    return part;
  });
}

function ListingRow({ l }: { l: ChatListing }) {
  const title = l.source_url ? (
    <a href={l.source_url} target="_blank" rel="noreferrer">
      {l.title || l.listing_id}
    </a>
  ) : (
    <span>{l.title || l.listing_id}</span>
  );
  const meta = [
    l.ward_new,
    l.price_vnd != null ? formatVnd(l.price_vnd) : null,
    l.area_m2 != null ? `${l.area_m2} m²` : null,
  ].filter(Boolean);
  return (
    <li>
      {title}
      <span className="muted"> · {meta.join(" · ")}</span>
    </li>
  );
}

export default function ChatPage() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ block: "end" });
  }, [turns, loading]);

  async function send() {
    const content = input.trim();
    if (!content || loading) return;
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
      setError(e instanceof Error ? e.message : "Không gửi được câu hỏi.");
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

  const cited = (r: ChatResponse) => r.listings.filter((l) => r.listing_ids.includes(l.listing_id));

  return (
    <section className="chat">
      <div className="chat-log">
        {turns.length === 0 && (
          <p className="muted">Ví dụ: Tôi có 3 tỷ, muốn mua nhà 2 phòng ngủ ở Sơn Trà.</p>
        )}
        {turns.map((t, i) =>
          t.message.role === "user" ? (
            <div key={i} className="bubble user">
              {t.message.content}
            </div>
          ) : (
            <div key={i} className="bubble assistant">
              <div className="text">
                {renderAnswer(t.message.content, t.response?.listings ?? [])}
              </div>
              {t.response && cited(t.response).length > 0 && (
                <ul className="cited">
                  {cited(t.response).map((l) => (
                    <ListingRow key={l.listing_id} l={l} />
                  ))}
                </ul>
              )}
              {t.response?.mode === "offline" && (
                <p className="muted small">
                  Chế độ ngoại tuyến: trả lời theo bộ lọc, không dùng mô hình ngôn ngữ.
                </p>
              )}
              {t.response?.notice && <p className="muted small">{t.response.notice}</p>}
            </div>
          ),
        )}
        {loading && <p className="muted">Đang trả lời…</p>}
        {error && <p className="error">{error}</p>}
        <div ref={endRef} />
      </div>
      <div className="chat-input">
        <textarea
          rows={2}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={onKeyDown}
          placeholder="Nhập câu hỏi"
          aria-label="Câu hỏi"
        />
        <button onClick={() => void send()} disabled={loading || !input.trim()}>
          Gửi
        </button>
      </div>
    </section>
  );
}
