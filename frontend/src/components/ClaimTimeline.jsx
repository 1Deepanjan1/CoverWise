import { formatDateTime, humanize } from '../utils/format.js';
import StatusBadge from './StatusBadge.jsx';

export default function ClaimTimeline({ events = [] }) {
  if (!events.length) return <p className="muted">No status updates yet.</p>;
  return (
    <ol className="timeline" aria-label="Claim status timeline">
      {events.map((e, i) => (
        <li key={`${e.status}-${e.created_at}-${i}`}>
          <div className="row">
            <StatusBadge status={e.status} />
            <span className="small muted">
              {formatDateTime(e.created_at)}
              {e.actor_role ? ` · by ${humanize(e.actor_role)}` : ''}
            </span>
          </div>
          {e.note && <p className="small" style={{ margin: '4px 0 0' }}>{e.note}</p>}
        </li>
      ))}
    </ol>
  );
}
