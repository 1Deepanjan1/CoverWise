import { useState } from 'react';
import { formatDateTime, humanize } from '../../utils/format.js';
import StatusBadge from '../StatusBadge.jsx';
import { Badge, Button } from '../ui.jsx';

const REASONS = { CUSTOMER_REQUEST: 'Asked for a person', UNRESOLVED: 'Not answered twice' };

function ResolveForm({ escalation, onResolve, busy }) {
  const [note, setNote] = useState('');
  const id = `esc-note-${escalation.id}`;
  return (
    <form className="row" style={{ gap: 8 }} onSubmit={(e) => { e.preventDefault(); onResolve(escalation.id, note.trim()); }}>
      <label htmlFor={id} className="sr-only">Resolution note for {escalation.reference}</label>
      <input id={id} value={note} maxLength={500} placeholder="Note (optional)" onChange={(e) => setNote(e.target.value)} />
      <Button type="submit" size="sm" loading={busy}>Mark resolved</Button>
    </form>
  );
}

/** Support requests from Ask CoverWise. The summary is the customer's own recent messages, with personal data masked. */
export default function SupportEscalations({ escalations, onResolve, busyId }) {
  return (
    <div className="table-wrap">
      <table className="table">
        <caption className="sr-only">Support escalations</caption>
        <thead>
          <tr><th>Reference</th><th>Customer</th><th>Why</th><th>Topics</th><th>What they asked</th><th>Created</th><th>Status</th></tr>
        </thead>
        <tbody>
          {escalations.map((e) => (
            <tr key={e.id}>
              <td>{e.reference}</td>
              <td>User #{e.user_id}</td>
              <td>{e.reason === 'UNRESOLVED' ? <Badge tone="warning">{REASONS[e.reason]}</Badge> : REASONS[e.reason] || e.reason}</td>
              <td className="small">{e.topics?.length ? e.topics.map(humanize).join(', ') : '—'}</td>
              <td className="small" style={{ whiteSpace: 'pre-line', maxWidth: 360 }}>{e.summary}</td>
              <td>{formatDateTime(e.created_at)}</td>
              <td>
                {e.status === 'OPEN' ? (
                  <ResolveForm escalation={e} onResolve={onResolve} busy={busyId === e.id} />
                ) : (
                  <div>
                    <StatusBadge status="RESOLVED" />
                    {e.resolution_note && <p className="small muted">{e.resolution_note}</p>}
                  </div>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
