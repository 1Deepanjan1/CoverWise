import { useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { createPayment, getPolicy, retryActivation } from '../api/client.js';
import CardForm from '../components/CardForm.jsx';
import StatusBadge from '../components/StatusBadge.jsx';
import { Alert, AsyncView, Button, Card, ErrorMessage } from '../components/ui.jsx';
import { useAsync } from '../hooks/useAsync.js';
import { formatCover, formatCurrency, humanize } from '../utils/format.js';

function newKey() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  return `${Date.now()}-${Math.random().toString(16).slice(2)}-${Math.random().toString(16).slice(2)}`;
}

function PaymentOutcome({ payment, onRetryActivation, retrying, retryError }) {
  if (payment.activation_status === 'PENDING_ACTIVATION') {
    return (
      <div className="stack">
        <Alert tone="warning">
          <p>
            <strong>Payment received ({payment.transaction_ref}).</strong> Your policy activation is still pending — you will not be charged again.
          </p>
        </Alert>
        <ErrorMessage error={retryError} />
        <Button onClick={onRetryActivation} loading={retrying}>Retry activation</Button>
      </div>
    );
  }
  return (
    <div className="stack">
      <Alert tone="success">
        <p>
          <strong>Payment successful!</strong> {formatCurrency(payment.amount, { precise: true })} paid with {payment.card_brand} •••• {payment.card_last4}. Reference {payment.transaction_ref}. Your policy is now active.
        </p>
      </Alert>
      <div className="row">
        <Link to="/dashboard" className="btn btn-primary">Go to dashboard</Link>
        <Link to="/plans" className="btn btn-secondary">Browse more plans</Link>
      </div>
    </div>
  );
}

export default function Checkout() {
  const { policyId } = useParams();
  const policy = useAsync(() => getPolicy(policyId), [policyId]);
  // One Idempotency-Key per checkout attempt; reused if the request must be retried (e.g. network failure).
  const keyRef = useRef(newKey());
  const [payment, setPayment] = useState(null);
  const [error, setError] = useState(null);
  const [pending, setPending] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [retryError, setRetryError] = useState(null);

  async function pay(card) {
    setPending(true);
    setError(null);
    try {
      const res = await createPayment({ policy_id: Number(policyId), ...card }, keyRef.current);
      setPayment(res);
      if (res.status === 'FAILED') {
        setError(res.failure_reason || 'Your card was declined.');
        keyRef.current = newKey();
      }
    } catch (err) {
      if (err.code === 'PAYMENT_DECLINED' || err.status === 402) {
        // A decline completes this attempt; the next try is a new attempt with a new key.
        keyRef.current = newKey();
        setError(`${err.message || 'Your card was declined.'} Please try another card.`);
      } else if (err.code === 'ALREADY_PAID') {
        setError('This policy has already been paid for.');
        policy.reload();
      } else {
        setError(err);
      }
    } finally {
      setPending(false);
    }
  }

  async function retry() {
    setRetrying(true);
    setRetryError(null);
    try {
      setPayment(await retryActivation(payment.id));
    } catch (err) {
      setRetryError(err);
    } finally {
      setRetrying(false);
    }
  }

  const succeeded = payment && payment.status === 'SUCCESS';

  return (
    <div className="container page">
      <div className="page-header">
        <div>
          <h1>Checkout</h1>
          <p>Secure simulated payment — no real money is charged.</p>
        </div>
      </div>
      <AsyncView state={policy} loadingLabel="Loading your policy…" isEmpty={(d) => !d}>
        {(p) => (
          <div className="two-col">
            <div>
              {succeeded ? (
                <PaymentOutcome payment={payment} onRetryActivation={retry} retrying={retrying} retryError={retryError} />
              ) : p.status !== 'PENDING_PAYMENT' ? (
                <Card>
                  <h2>Nothing to pay</h2>
                  <p>This policy is <StatusBadge status={p.status} />.</p>
                  <Link to="/dashboard" className="btn btn-primary">Go to dashboard</Link>
                </Card>
              ) : (
                <Card>
                  <h2 className="card-title" style={{ fontSize: '1.15rem' }}>Card details</h2>
                  <div className="alert alert-info small" style={{ marginBottom: 16 }}>
                    <div>
                      <strong>Test cards (simulated payments):</strong>
                      <ul className="mono" style={{ margin: '6px 0 0', paddingLeft: 18 }}>
                        <li>4111 1111 1111 1111 — Visa, succeeds</li>
                        <li>5555 5555 5555 4444 — Mastercard, succeeds</li>
                        <li>4000 0000 0000 0002 — declined</li>
                      </ul>
                      <span>Use any future expiry and any 3-digit CVV.</span>
                    </div>
                  </div>
                  {error && <div style={{ marginBottom: 16 }}><ErrorMessage error={error} /></div>}
                  <CardForm amountLabel={formatCurrency(p.premium_amount, { precise: true })} onPay={pay} pending={pending} />
                </Card>
              )}
            </div>
            <Card as="aside" aria-label="Order summary">
              <h2 className="card-title" style={{ fontSize: '1.1rem' }}>Order summary</h2>
              <dl className="dl">
                <dt>Plan</dt><dd>{p.plan_name}</dd>
                <dt>Provider</dt><dd>{p.provider_name}</dd>
                <dt>Category</dt><dd>{humanize(p.category)}</dd>
                <dt>Policy no.</dt><dd>{p.policy_number}</dd>
                <dt>Insured</dt><dd>{p.insured_name}</dd>
                {p.nominee_name && (<><dt>Nominee</dt><dd>{p.nominee_name}</dd></>)}
                <dt>Cover</dt><dd>{formatCover(p.sum_insured)}</dd>
                <dt>Term</dt><dd>{p.term_years} yr</dd>
                <dt>Status</dt><dd><StatusBadge status={succeeded ? 'ACTIVE' : p.status} /></dd>
              </dl>
              <ul className="breakdown" style={{ marginTop: 16 }}>
                <li className="total"><span>Total</span><span>{formatCurrency(p.premium_amount, { precise: true })}</span></li>
              </ul>
            </Card>
          </div>
        )}
      </AsyncView>
    </div>
  );
}
