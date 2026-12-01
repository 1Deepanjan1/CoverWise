import { Link } from 'react-router-dom';
import Logo from './Logo.jsx';

export default function Footer() {
  return (
    <footer className="footer">
      <div className="container grid-3">
        <div>
          <Logo />
          <p style={{ marginTop: 12 }}>Compare, buy and claim insurance from trusted providers — all in one place.</p>
        </div>
        <nav aria-label="Insurance categories">
          <strong style={{ color: '#fff' }}>Insurance</strong>
          <ul style={{ listStyle: 'none', padding: 0, margin: '8px 0 0', display: 'grid', gap: 4 }}>
            <li><Link to="/plans?category=health">Health insurance</Link></li>
            <li><Link to="/plans?category=life">Life insurance</Link></li>
            <li><Link to="/plans?category=motor">Motor insurance</Link></li>
            <li><Link to="/plans?category=travel">Travel insurance</Link></li>
          </ul>
        </nav>
        <div>
          <strong style={{ color: '#fff' }}>About this demo</strong>
          <p style={{ marginTop: 8 }}>
            CoverWise is a fictional marketplace. All providers, plans and payments are simulated — no real policies are issued.
          </p>
          <p>© {new Date().getFullYear()} CoverWise (demo)</p>
        </div>
      </div>
    </footer>
  );
}
