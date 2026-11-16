import { useState } from "react";
import { usingMock } from "./api/client";
import PredictPage from "./pages/PredictPage";
import MarketPage from "./pages/MarketPage";
import ChatPage from "./pages/ChatPage";
import "./App.css";

type Tab = "predict" | "market" | "chat";

export default function App() {
  const [tab, setTab] = useState<Tab>("predict");
  return (
    <div className="app">
      <header>
        <h1>Giá nhà đất Đà Nẵng</h1>
        {usingMock && <p className="muted">Dữ liệu mẫu, chưa kết nối máy chủ.</p>}
      </header>
      <div className="tabs" role="tablist">
        <button role="tab" aria-selected={tab === "predict"} onClick={() => setTab("predict")}>
          Định giá
        </button>
        <button role="tab" aria-selected={tab === "market"} onClick={() => setTab("market")}>
          Thị trường
        </button>
        <button role="tab" aria-selected={tab === "chat"} onClick={() => setTab("chat")}>
          Hỏi đáp
        </button>
      </div>
      <main>{tab === "predict" ? <PredictPage /> : tab === "market" ? <MarketPage /> : <ChatPage />}</main>
    </div>
  );
}
