import ListingsSection from "../components/ListingsSection";

export default function ListingsPage() {
  return (
    <>
      <div className="page-intro">
        <h1>Tin rao mới</h1>
        <p className="muted">Các tin vừa thu thập từ Mogi và Muaban tại Đà Nẵng.</p>
      </div>
      <ListingsSection headingId="listings-page-h" level={2} />
    </>
  );
}
