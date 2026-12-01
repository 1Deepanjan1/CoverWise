import { useEffect, useState } from 'react';
import { NavLink, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext.jsx';
import { useUnreadCount } from '../hooks/useUnreadCount.js';
import { MenuIcon } from './Icons.jsx';
import Logo from './Logo.jsx';
import NotificationBell from './NotificationBell.jsx';

const linkCls = ({ isActive }) => `nav-link${isActive ? ' active' : ''}`;

export default function Navbar() {
  const { isAuthenticated, isAdmin, user, logout } = useAuth();
  const [open, setOpen] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();
  const unread = useUnreadCount(isAuthenticated);

  useEffect(() => setOpen(false), [location.pathname]);

  const catCls = (slug) => ({ isActive }) =>
    `nav-link${isActive && new URLSearchParams(location.search).get('category') === slug ? ' active' : ''}`;

  function handleLogout() {
    logout();
    navigate('/');
  }

  return (
    <header className="navbar">
      <div className="container navbar-inner">
        <Logo />
        <button
          type="button"
          className="btn btn-ghost nav-toggle"
          aria-expanded={open}
          aria-controls="main-nav"
          onClick={() => setOpen((o) => !o)}
        >
          <MenuIcon />
          <span className="sr-only">Menu</span>
        </button>
        <nav id="main-nav" className={`nav-links${open ? ' open' : ''}`} aria-label="Main">
          <div className="nav-main">
            <NavLink to="/plans?category=health" className={catCls('health')}>Health</NavLink>
            <NavLink to="/plans?category=life" className={catCls('life')}>Life</NavLink>
            <NavLink to="/plans?category=motor" className={catCls('motor')}>Motor</NavLink>
            <NavLink to="/plans?category=travel" className={catCls('travel')}>Travel</NavLink>
            <NavLink to="/compare" className={linkCls}>Compare</NavLink>
            {isAuthenticated && !isAdmin && <NavLink to="/dashboard" className={linkCls}>Dashboard</NavLink>}
            {isAuthenticated && !isAdmin && <NavLink to="/claims" className={linkCls}>Claims</NavLink>}
            {isAdmin && <NavLink to="/admin" className={linkCls}>Admin</NavLink>}
          </div>
          <div className="nav-actions">
            {isAuthenticated ? (
              <>
                <NotificationBell count={unread} />
                <NavLink to="/profile" className={linkCls} title={user?.email}>
                  {user?.full_name?.split(' ')[0] || 'Profile'}
                </NavLink>
                <button type="button" className="btn btn-secondary btn-sm" onClick={handleLogout}>
                  Log out
                </button>
              </>
            ) : (
              <>
                <NavLink to="/login" className="btn btn-ghost btn-sm">Log in</NavLink>
                <NavLink to="/register" className="btn btn-primary btn-sm">Get started</NavLink>
              </>
            )}
          </div>
        </nav>
      </div>
    </header>
  );
}
