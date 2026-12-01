import { Link } from 'react-router-dom';

export default function Logo({ to = '/' }) {
  return (
    <Link to={to} className="brand" aria-label="CoverWise home">
      <svg width="32" height="32" viewBox="0 0 32 32" aria-hidden="true">
        <path d="M16 2 4 7v8c0 7.5 5.1 13.4 12 15 6.9-1.6 12-7.5 12-15V7L16 2z" fill="#0b3d91" />
        <path d="M16 2v28c6.9-1.6 12-7.5 12-15V7L16 2z" fill="#14408f" opacity="0.6" />
        <path d="m10.5 16.5 4 4 7-8" fill="none" stroke="#2dd4bf" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      <span>
        Cover<b>Wise</b>
      </span>
    </Link>
  );
}
