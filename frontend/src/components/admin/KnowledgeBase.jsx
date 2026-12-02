import StatusBadge from '../StatusBadge.jsx';
import { Badge, Button, EmptyState } from '../ui.jsx';
import KnowledgeUploadForm from './KnowledgeUploadForm.jsx';

const TYPE_LABEL = {
  policy_wording: 'Policy wording',
  brochure: 'Brochure',
  claims_guide: 'Claims guide',
  faq: 'FAQ',
  internal_guideline: 'Internal guideline',
};

function latest(doc) {
  return doc.versions[doc.versions.length - 1];
}

export default function KnowledgeBase({ documents, plans, onUpload, onReindex, onDeactivate, onOpen, busyId }) {
  const active = documents.filter((d) => d.is_active);
  const chunks = active.reduce((s, d) => s + (latest(d)?.chunk_count || 0), 0);
  return (
    <div style={{ display: 'grid', gap: 16 }}>
      <KnowledgeUploadForm plans={plans} onUpload={onUpload} />
      <div className="row-between">
        <h2 style={{ margin: 0 }}>Documents</h2>
        <span className="small muted">{active.length} active · {chunks} searchable chunks</span>
      </div>
      {documents.length === 0 ? (
        <EmptyState title="No documents yet" message="Upload a policy wording to make it searchable by the AI Policy Assistant." />
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th scope="col">Document</th>
                <th scope="col">Type</th>
                <th scope="col">Visible to</th>
                <th scope="col">Status</th>
                <th scope="col">Chunks</th>
                <th scope="col"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {documents.map((d) => {
                const v = latest(d);
                return (
                  <tr key={d.id} style={d.is_active ? undefined : { opacity: 0.6 }}>
                    <td>
                      <strong>{d.title}</strong>
                      <div className="small muted">
                        {[d.provider, d.category, `v${v?.version ?? 0}`].filter(Boolean).join(' · ')}
                        {!d.is_active && ' · deactivated'}
                      </div>
                    </td>
                    <td>{TYPE_LABEL[d.doc_type] || d.doc_type}</td>
                    <td>{d.visibility === 'admin' ? <Badge tone="warning">Admins only</Badge> : <Badge tone="info">Customers</Badge>}</td>
                    <td>
                      <StatusBadge status={v?.status} />
                      {v?.error && <div className="small" style={{ color: 'var(--color-danger)' }}>{v.error}</div>}
                    </td>
                    <td>
                      {v?.chunk_count ?? 0}
                      {v?.flagged_chunks > 0 && <div className="small" style={{ color: 'var(--color-warning)' }}>{v.flagged_chunks} held back (suspicious text)</div>}
                    </td>
                    <td>
                      <div className="row">
                        <Button variant="ghost" size="sm" onClick={() => onOpen(d)} disabled={!d.current_version}>Open</Button>
                        {d.is_active && (
                          <>
                            <Button variant="secondary" size="sm" onClick={() => onReindex(d)} loading={busyId === d.id}>Re-index</Button>
                            <Button variant="danger" size="sm" onClick={() => onDeactivate(d)} disabled={busyId === d.id}>Deactivate</Button>
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
