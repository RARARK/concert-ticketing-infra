import { NavLink, Route, Routes } from "react-router";
import VersionBadge from "./components/VersionBadge";
import QueueGate from "./components/QueueGate";
import ConcertList from "./pages/ConcertList";
import SeatMap from "./pages/SeatMap";
import Checkout from "./pages/Checkout";
import Bookings from "./pages/Bookings";

export default function App() {
  return (
    <div className="app">
      <header className="topbar">
        <NavLink to="/" className="brand">
          콘서트 티켓팅
        </NavLink>
        <nav>
          <NavLink to="/" end>
            공연
          </NavLink>
          <NavLink to="/bookings">예매 내역</NavLink>
        </nav>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<ConcertList />} />
          <Route
            path="/concerts/:concertId"
            element={
              <QueueGate>
                <SeatMap />
              </QueueGate>
            }
          />
          <Route path="/checkout/:holdId" element={<Checkout />} />
          <Route path="/bookings" element={<Bookings />} />
          <Route path="*" element={<p className="notice">페이지를 찾을 수 없습니다.</p>} />
        </Routes>
      </main>
      <VersionBadge />
    </div>
  );
}
