import { useState } from "react";
import { usingMock } from "./api/client";
import Header from "./components/Header";
import type { Tab } from "./components/Header";
import ChatWidget from "./components/ChatWidget";
import { ListingPreviewProvider } from "./components/ListingPreview";
import { getParam } from "./urlState";
import PredictPage from "./pages/PredictPage";
import MarketPage from "./pages/MarketPage";
import ListingsPage from "./pages/ListingsPage";
import OpsPage from "./pages/OpsPage";
import { useTheme } from "./theme";
import "./App.css";

export default function App() {
  const [tab, setTab] = useState<Tab>(() => (getParam("trend_ward") !== null ? "market" : "predict"));
  const [theme, toggleTheme] = useTheme();

  return (
    <ListingPreviewProvider>
      <a className="skip-link" href="#main">
        Bỏ qua đến nội dung chính
      </a>
      <Header tab={tab} onTab={setTab} theme={theme} onToggleTheme={toggleTheme} />
      {usingMock && (
        <p className="mock-banner" role="status">
          Đang dùng dữ liệu mẫu, chưa kết nối máy chủ.
        </p>
      )}
      <main id="main" className="app" tabIndex={-1}>
        {tab === "predict" ? (
          <PredictPage />
        ) : tab === "market" ? (
          <MarketPage />
        ) : tab === "ops" ? (
          <OpsPage />
        ) : (
          <ListingsPage />
        )}
      </main>
      <footer className="site-footer">
        <p className="small muted">
          Giá hiển thị là giá rao bán trên các trang tin (Mogi, Muaban), không phải giá thẩm định hay giá giao dịch thực tế.
          Kết quả định giá chỉ mang tính tham khảo.
        </p>
      </footer>
      <ChatWidget />
    </ListingPreviewProvider>
  );
}
