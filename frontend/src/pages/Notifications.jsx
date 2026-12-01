import { useState } from 'react';
import { listNotifications, markAllNotificationsRead, markNotificationRead } from '../api/client.js';
import { AsyncView, Badge, Button, Card, EmptyState, ErrorMessage } from '../components/ui.jsx';
import { useAsync } from '../hooks/useAsync.js';
import { notifyNotificationsChanged } from '../hooks/useUnreadCount.js';
import { formatDateTime, humanize } from '../utils/format.js';

export default function Notifications() {
  const notes = useAsync(listNotifications, []);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const unread = (notes.data || []).filter((n) => !n.is_read).length;

  async function markOne(n) {
    setError(null);
    try {
      await markNotificationRead(n.id);
      notes.setData((list) => list.map((x) => (x.id === n.id ? { ...x, is_read: true } : x)));
      notifyNotificationsChanged();
    } catch (err) {
      setError(err);
    }
  }

  async function markAll() {
    setBusy(true);
    setError(null);
    try {
      await markAllNotificationsRead();
      notes.setData((list) => list.map((x) => ({ ...x, is_read: true })));
      notifyNotificationsChanged();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="container page" style={{ maxWidth: 860 }}>
      <div className="page-header">
        <div>
          <h1>Notifications</h1>
          <p>{unread ? `${unread} unread` : 'You are all caught up.'}</p>
        </div>
        {unread > 0 && <Button variant="secondary" onClick={markAll} loading={busy}>Mark all as read</Button>}
      </div>
      {error && <div style={{ marginBottom: 16 }}><ErrorMessage error={error} /></div>}
      <AsyncView state={notes} loadingLabel="Loading notifications…" empty={<EmptyState title="No notifications yet" message="Updates about your policies, payments and claims will show up here." />}>
        {(list) => (
          <ul className="stack" style={{ listStyle: 'none', padding: 0, margin: 0 }} aria-live="polite">
            {list.map((n) => (
              <li key={n.id}>
                <Card className={`notif-item${n.is_read ? '' : ' unread'}`} style={{ padding: 16 }}>
                  <div>
                    <div className="row">
                      <strong>{n.title}</strong>
                      {!n.is_read && <Badge tone="accent">New</Badge>}
                      {n.type && <Badge>{humanize(n.type)}</Badge>}
                    </div>
                    <p style={{ margin: '4px 0' }}>{n.message}</p>
                    <div className="small muted">
                      {formatDateTime(n.created_at)}
                      {n.reference ? ` · Ref ${n.reference}` : ''}
                    </div>
                  </div>
                  {!n.is_read && <Button size="sm" variant="ghost" onClick={() => markOne(n)}>Mark read</Button>}
                </Card>
              </li>
            ))}
          </ul>
        )}
      </AsyncView>
    </div>
  );
}
