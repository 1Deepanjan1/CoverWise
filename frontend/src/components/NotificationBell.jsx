import { Link } from 'react-router-dom';
import { BellIcon } from './Icons.jsx';

export default function NotificationBell({ count = 0 }) {
  const label = count > 0 ? `Notifications, ${count} unread` : 'Notifications';
  return (
    <Link to="/notifications" className="bell" aria-label={label} title={label}>
      <BellIcon />
      {count > 0 && (
        <span className="bell-count" aria-hidden="true">
          {count > 99 ? '99+' : count}
        </span>
      )}
    </Link>
  );
}
