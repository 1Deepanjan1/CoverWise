import { Navigate, useLocation } from 'react-router-dom';
import { useAuth } from '../context/AuthContext.jsx';
import { EmptyState } from './ui.jsx';

/** Guards routes for signed-in users; `role="admin"` additionally requires an admin. UI-only — the API enforces access. */
export default function ProtectedRoute({ role, children }) {
  const { isAuthenticated, user } = useAuth();
  const location = useLocation();

  if (!isAuthenticated) {
    const next = encodeURIComponent(location.pathname + location.search);
    return <Navigate to={`/login?next=${next}`} replace />;
  }
  if (role && user?.role !== role) {
    return (
      <main className="container page">
        <EmptyState title="Access restricted" message="You do not have permission to view this page." />
      </main>
    );
  }
  return children;
}
