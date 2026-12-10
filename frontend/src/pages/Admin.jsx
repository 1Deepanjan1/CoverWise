import { useEffect, useState } from 'react';
import * as api from '../api/client.js';
import { ClaimsTable, PaymentsTable, PlansTable, PoliciesTable } from '../components/admin/AdminTables.jsx';
import AiReviewDetail from '../components/admin/AiReviewDetail.jsx';
import AiReviewQueue, { AiReviewFilters } from '../components/admin/AiReviewQueue.jsx';
import SupportEscalations from '../components/admin/SupportEscalations.jsx';
import ClaimReview from '../components/admin/ClaimReview.jsx';
import KnowledgeBase from '../components/admin/KnowledgeBase.jsx';
import KycQueue from '../components/admin/KycQueue.jsx';
import KycReview from '../components/admin/KycReview.jsx';
import PlanEditor from '../components/admin/PlanEditor.jsx';
import { AsyncView, Button, Card, EmptyState, ErrorMessage } from '../components/ui.jsx';
import { useAdminKyc } from '../hooks/useAdminKyc.js';
import { useAsync } from '../hooks/useAsync.js';
import { useClaimDocuments } from '../hooks/useClaimDocuments.js';
import { useClaimAssessment, useFraudCheck, useKycNote } from '../hooks/useAgentCase.js';
import { useAiReview } from '../hooks/useAiReview.js';
import { useSupportEscalations } from '../hooks/useSupportEscalations.js';
import { aiFeaturesEnabled } from '../utils/features.js';
import { formatCurrency } from '../utils/format.js';
import { KYC_FILTERS, KYC_SIMULATED_NOTICE } from '../utils/kyc.js';

const TABS = [
  ['overview', 'Overview'],
  ['plans', 'Plans'],
  ['claims', 'Claims review'],
  ['kyc', 'KYC'],
  ['policies', 'Policies'],
  ['payments', 'Payments'],
  ['knowledge', 'Knowledge base'],
  ['ai', 'AI review'],
].filter(([id]) => !['knowledge', 'ai'].includes(id) || aiFeaturesEnabled());
const INDEXING = ['QUEUED', 'PROCESSING'];
const HIGH_RISK = 'HIGH_RISK'; // claims whose open advisory review has a HIGH fraud band (AI features only)
const CLAIM_FILTERS = ['', 'SUBMITTED', 'UNDER_REVIEW', 'APPROVED', 'REJECTED'].concat(aiFeaturesEnabled() ? [HIGH_RISK] : []);
const filterLabel = (s) => (s === HIGH_RISK ? 'High fraud risk (AI)' : s ? s.replace('_', ' ').toLowerCase() : 'All statuses');

async function loadClaims(filter) {
  if (filter !== HIGH_RISK) return api.adminListClaims(filter);
  const [claims, tasks] = await Promise.all([api.adminListClaims(''), api.listReviewTasks({ status: 'OPEN', band: 'HIGH' })]);
  const flagged = new Set(tasks.filter((t) => t.subject_type === 'claim').map((t) => t.subject_id));
  return claims.filter((c) => flagged.has(c.id));
}

function Stat({ label, value, sub }) {
  return (
    <Card className="summary-card">
      <div className="label">{label}</div>
      <div className="value">{value}</div>
      {sub && <div className="small muted">{sub}</div>}
    </Card>
  );
}

export default function Admin() {
  const [tab, setTab] = useState('overview');
  const [claimFilter, setClaimFilter] = useState('');
  const [kycOpened, setKycOpened] = useState(false); // KYC data is loaded only once its tab is opened
  const kyc = useAdminKyc(kycOpened);
  const [aiOpened, setAiOpened] = useState(false); // the AI review queue loads once its tab is opened
  const ai = useAiReview(aiOpened);
  const support = useSupportEscalations(aiOpened);
  const kycNote = useKycNote(kyc.selectedId, { enabled: aiFeaturesEnabled() });
  const plans = useAsync(api.adminListPlans, []);
  const providers = useAsync(api.getProviders, []);
  const claims = useAsync(() => loadClaims(claimFilter), [claimFilter]);
  const policies = useAsync(api.adminListPolicies, []);
  const payments = useAsync(api.adminListPayments, []);
  const users = useAsync(api.listUsers, []);
  // Knowledge-base documents need the AI document service; skip the request when AI features are off.
  const documents = useAsync(() => (aiFeaturesEnabled() ? api.listDocuments() : []), []);
  const indexing = (documents.data || []).some((d) => INDEXING.includes(d.versions[d.versions.length - 1]?.status));
  const reloadDocuments = documents.reload;

  // While a document is being indexed, refresh the list every 2 seconds.
  useEffect(() => {
    if (!indexing) return undefined;
    const timer = setInterval(reloadDocuments, 2000);
    return () => clearInterval(timer);
  }, [indexing, reloadDocuments]);
  const [editing, setEditing] = useState(null); // null | 'new' | plan
  const [reviewing, setReviewing] = useState(null);
  const reviewDocs = useClaimDocuments(reviewing?.id);
  const fraudCheck = useFraudCheck(reviewing?.id, { enabled: aiFeaturesEnabled() });
  const claimAssessment = useClaimAssessment(reviewing?.id, { enabled: aiFeaturesEnabled() });
  const [busyId, setBusyId] = useState(null);
  const [actionError, setActionError] = useState(null);

  async function savePlan(payload) {
    if (editing === 'new') {
      const created = await api.createPlan(payload);
      plans.setData((list) => [created, ...(list || [])]);
    } else {
      const updated = await api.updatePlan(editing.id, payload);
      plans.setData((list) => list.map((p) => (p.id === updated.id ? updated : p)));
    }
    setEditing(null);
  }

  async function deactivate(plan) {
    if (!window.confirm(`Deactivate ${plan.name}? Customers will no longer see it.`)) return;
    setBusyId(plan.id);
    setActionError(null);
    try {
      const updated = await api.deactivatePlan(plan.id);
      plans.setData((list) => list.map((p) => (p.id === plan.id ? { ...p, ...(updated || {}), is_active: false } : p)));
    } catch (err) {
      setActionError(err);
    } finally {
      setBusyId(null);
    }
  }

  async function uploadDocument(formData) {
    const created = await api.uploadDocument(formData);
    documents.setData((list) => [...(list || []), created]);
  }

  async function documentAction(doc, action) {
    if (action === 'deactivate' && !window.confirm(`Deactivate “${doc.title}”? The assistant will stop using it.`)) return;
    setBusyId(doc.id);
    setActionError(null);
    try {
      const updated = action === 'reindex' ? await api.reindexDocument(doc.id) : await api.deactivateDocument(doc.id);
      documents.setData((list) => list.map((d) => (d.id === doc.id ? updated : d)));
    } catch (err) {
      setActionError(err);
    } finally {
      setBusyId(null);
    }
  }

  async function openDocument(doc) {
    setActionError(null);
    try {
      const url = URL.createObjectURL(await api.fetchDocumentFile(doc.id));
      window.open(url, '_blank', 'noopener');
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (err) {
      setActionError(err);
    }
  }

  async function review(id, body) {
    const updated = await api.reviewClaim(id, body);
    claims.setData((list) => list.map((c) => (c.id === id ? updated : c)));
    setReviewing(updated.status === 'UNDER_REVIEW' ? updated : null);
  }

  // Document actions inside the review dialog; errors surface next to the document.
  const replaceDoc = (updated) =>
    reviewDocs.setData((d) => (d ? { ...d, documents: d.documents.map((x) => (x.id === updated.id ? updated : x)) } : d));
  const documentActions = {
    review: async (doc, decision, note) => {
      replaceDoc(await api.reviewClaimDocument(doc.claim_id, doc.id, decision, note));
      reviewDocs.reload(); // refresh the claim-level summary
    },
    recheck: async (doc) => {
      replaceDoc(await api.recheckClaimDocument(doc.claim_id, doc.id)); // PENDING again: the hook polls until done
    },
    download: (doc) => api.downloadClaimDocument(doc.claim_id, doc),
  };

  const paid = (payments.data || []).filter((p) => p.status === 'SUCCESS');
  const revenue = paid.reduce((s, p) => s + Number(p.amount || 0), 0);
  const count = (s, fn) => (s.loading ? '…' : s.error ? '—' : fn(s.data || []));

  return (
    <div className="container page">
      <div className="page-header">
        <div>
          <h1>Admin dashboard</h1>
          <p>Manage the catalog, review claims and monitor sales.</p>
        </div>
      </div>
      <div className="tabs" role="tablist" aria-label="Admin sections">
        {TABS.map(([id, label]) => (
          <button key={id} type="button" role="tab" id={`tab-${id}`} aria-selected={tab === id} aria-controls={`panel-${id}`} className="tab" onClick={() => { setTab(id); if (id === 'kyc') setKycOpened(true); if (id === 'ai') setAiOpened(true); }}>
            {label}
          </button>
        ))}
      </div>
      {actionError && <div style={{ marginBottom: 16 }}><ErrorMessage error={actionError} /></div>}

      <section role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
        {tab === 'overview' && (
          <div className="grid-3">
            <Stat label="Registered users" value={count(users, (d) => d.length)} />
            <Stat label="Active plans" value={count(plans, (d) => d.filter((p) => p.is_active).length)} sub={plans.data ? `${plans.data.length} total` : undefined} />
            <Stat label="Active policies" value={count(policies, (d) => d.filter((p) => p.status === 'ACTIVE').length)} sub={policies.data ? `${policies.data.length} total` : undefined} />
            <Stat label="Premium collected" value={payments.loading ? '…' : formatCurrency(revenue)} sub={`${paid.length} successful payments`} />
            <Stat label="Claims awaiting action" value={count(claims, (d) => d.filter((c) => c.status === 'SUBMITTED' || c.status === 'UNDER_REVIEW').length)} />
            <Stat label="Failed payments" value={count(payments, (d) => d.filter((p) => p.status === 'FAILED').length)} />
          </div>
        )}

        {tab === 'plans' && (
          <>
            <div className="row-between" style={{ marginBottom: 16 }}>
              <h2 style={{ margin: 0 }}>Plans</h2>
              <Button onClick={() => setEditing('new')} disabled={!providers.data}>+ New plan</Button>
            </div>
            <AsyncView state={plans} loadingLabel="Loading plans…" empty={<EmptyState title="No plans" message="Create the first plan." />}>
              {(list) => <PlansTable plans={list} onEdit={setEditing} onDeactivate={deactivate} busyId={busyId} />}
            </AsyncView>
          </>
        )}

        {tab === 'claims' && (
          <>
            <div className="row-between" style={{ marginBottom: 16 }}>
              <h2 style={{ margin: 0 }}>Claims review queue</h2>
              <div className="field" style={{ minWidth: 200 }}>
                <label htmlFor="claim-filter">Status</label>
                <select id="claim-filter" value={claimFilter} onChange={(e) => setClaimFilter(e.target.value)}>
                  {CLAIM_FILTERS.map((s) => <option key={s} value={s}>{filterLabel(s)}</option>)}
                </select>
              </div>
            </div>
            <AsyncView state={claims} loadingLabel="Loading claims…" empty={<EmptyState title="No claims in this queue" />}>
              {(list) => <ClaimsTable claims={list} onReview={setReviewing} />}
            </AsyncView>
          </>
        )}

        {tab === 'kyc' && (
          <>
            <div className="row-between" style={{ marginBottom: 16 }}>
              <h2 style={{ margin: 0 }}>Identity verification (KYC) — simulated</h2>
              <div className="field" style={{ minWidth: 200 }}>
                <label htmlFor="kyc-filter">Show</label>
                <select id="kyc-filter" value={kyc.filter} onChange={(e) => kyc.setFilter(e.target.value)}>
                  {KYC_FILTERS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                </select>
              </div>
            </div>
            <p className="small muted" style={{ marginTop: -8 }}>{KYC_SIMULATED_NOTICE} Automatic checks never decide; your decision applies only inside this demo.</p>
            <AsyncView state={kyc.list} loadingLabel="Loading KYC submissions…" empty={<EmptyState title="No KYC submissions in this queue" message="Try another filter." />}>
              {(list) => <KycQueue submissions={list} onOpen={(s) => kyc.open(s.id)} />}
            </AsyncView>
          </>
        )}

        {tab === 'policies' && (
          <AsyncView state={policies} loadingLabel="Loading policies…" empty={<EmptyState title="No policies yet" />}>
            {(list) => <PoliciesTable policies={list} />}
          </AsyncView>
        )}

        {tab === 'payments' && (
          <AsyncView state={payments} loadingLabel="Loading payments…" empty={<EmptyState title="No payments yet" />}>
            {(list) => <PaymentsTable payments={list} />}
          </AsyncView>
        )}

        {tab === 'knowledge' && (
          <AsyncView state={documents} loadingLabel="Loading documents…" isEmpty={() => false}>
            {(list) => (
              <KnowledgeBase
                documents={list}
                plans={plans.data || []}
                onUpload={uploadDocument}
                onReindex={(d) => documentAction(d, 'reindex')}
                onDeactivate={(d) => documentAction(d, 'deactivate')}
                onOpen={openDocument}
                busyId={busyId}
              />
            )}
          </AsyncView>
        )}

        {tab === 'ai' && (
          <>
            <div className="row-between" style={{ marginBottom: 8 }}>
              <h2 style={{ margin: 0 }}>AI review</h2>
              <span className="small muted">Advisory suggestions from the KYC, claim and fraud agents. You decide.</span>
            </div>
            <AiReviewFilters filters={ai.filters} onFilter={ai.setFilter} />
            <AsyncView state={ai.list} loadingLabel="Loading review tasks…" empty={<EmptyState title="No review tasks here" message="Prepare an AI review from a KYC submission or a claim, or try another filter." />}>
              {(list) => <AiReviewQueue tasks={list} onOpen={ai.open} />}
            </AsyncView>
            <div className="row-between" style={{ margin: '32px 0 8px' }}>
              <h3 style={{ margin: 0 }}>Support escalations</h3>
              <div className="field" style={{ minWidth: 170, margin: 0 }}>
                <label htmlFor="esc-status">Show</label>
                <select id="esc-status" value={support.status} onChange={(e) => support.setStatus(e.target.value)}>
                  <option value="OPEN">Open</option>
                  <option value="RESOLVED">Resolved</option>
                </select>
              </div>
            </div>
            <p className="small muted">Customers who chose “Talk to a person” in Ask CoverWise, or whose question could not be answered twice. Contact them, then mark the request resolved.</p>
            {support.error && <p className="assistant-note is-error" role="alert">{support.error}</p>}
            <AsyncView state={support.list} loadingLabel="Loading support requests…" empty={<EmptyState title="No support requests" message="Requests from Ask CoverWise appear here." />}>
              {(list) => <SupportEscalations escalations={list} onResolve={support.resolve} busyId={support.busyId} />}
            </AsyncView>
          </>
        )}
      </section>

      {editing && <PlanEditor plan={editing === 'new' ? null : editing} providers={providers.data || []} onSave={savePlan} onClose={() => setEditing(null)} />}
      {kyc.selectedId && <KycReview state={kyc.detail} actions={kyc.actions} onClose={kyc.close} kycNote={aiFeaturesEnabled() ? kycNote : undefined} />}
      {ai.selected && <AiReviewDetail task={ai.selected} detail={ai.detail} onClose={ai.close} onDismiss={ai.closeDialog} />}
      {reviewing && <ClaimReview key={`${reviewing.id}-${reviewing.status}`} claim={reviewing} onReview={review} onClose={() => setReviewing(null)} documents={reviewDocs} documentActions={documentActions} fraudCheck={aiFeaturesEnabled() ? fraudCheck : undefined} claimAssessment={aiFeaturesEnabled() ? claimAssessment : undefined} />}
    </div>
  );
}
