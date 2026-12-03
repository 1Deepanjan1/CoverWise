import { useEffect } from 'react';
import { Link, Route, Routes, useLocation } from 'react-router-dom';
import AssistantLauncher from './components/assistant/AssistantLauncher.jsx';
import { aiFeaturesEnabled } from './utils/features.js';
import Footer from './components/Footer.jsx';
import Navbar from './components/Navbar.jsx';
import ProtectedRoute from './components/ProtectedRoute.jsx';
import { EmptyState } from './components/ui.jsx';
import Admin from './pages/Admin.jsx';
import Checkout from './pages/Checkout.jsx';
import ClaimDetail from './pages/ClaimDetail.jsx';
import Claims from './pages/Claims.jsx';
import Compare from './pages/Compare.jsx';
import Dashboard from './pages/Dashboard.jsx';
import Landing from './pages/Landing.jsx';
import Login from './pages/Login.jsx';
import Notifications from './pages/Notifications.jsx';
import PlanDetail from './pages/PlanDetail.jsx';
import Plans from './pages/Plans.jsx';
import Profile from './pages/Profile.jsx';
import Quote from './pages/Quote.jsx';
import Register from './pages/Register.jsx';

function ScrollToTop() {
  const { pathname } = useLocation();
  useEffect(() => {
    window.scrollTo?.(0, 0);
  }, [pathname]);
  return null;
}

const guard = (el, role) => <ProtectedRoute role={role}>{el}</ProtectedRoute>;

export default function App() {
  return (
    <div className="app-shell">
      <a href="#main" className="skip-link">
        Skip to content
      </a>
      <ScrollToTop />
      <Navbar />
      <main id="main" className="app-main">
        <Routes>
          <Route path="/" element={<Landing />} />
          <Route path="/login" element={<Login />} />
          <Route path="/register" element={<Register />} />
          <Route path="/plans" element={<Plans />} />
          <Route path="/plans/:id" element={<PlanDetail />} />
          <Route path="/compare" element={<Compare />} />
          <Route path="/quote/:planId" element={guard(<Quote />)} />
          <Route path="/checkout/:policyId" element={guard(<Checkout />)} />
          <Route path="/dashboard" element={guard(<Dashboard />)} />
          <Route path="/claims" element={guard(<Claims />)} />
          <Route path="/claims/:id" element={guard(<ClaimDetail />)} />
          <Route path="/notifications" element={guard(<Notifications />)} />
          <Route path="/profile" element={guard(<Profile />)} />
          <Route path="/admin" element={guard(<Admin />, 'admin')} />
          <Route
            path="*"
            element={
              <div className="container page">
                <EmptyState
                  title="Page not found"
                  message="The page you are looking for does not exist."
                  action={<Link to="/" className="btn btn-primary">Back to home</Link>}
                />
              </div>
            }
          />
        </Routes>
      </main>
      {aiFeaturesEnabled() && <AssistantLauncher />}
      <Footer />
    </div>
  );
}
