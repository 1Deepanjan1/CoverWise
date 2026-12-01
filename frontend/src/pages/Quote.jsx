import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { createPolicy, createQuote, getPlan } from '../api/client.js';
import QuoteForm from '../components/QuoteForm.jsx';
import QuoteResult from '../components/QuoteResult.jsx';
import { AsyncView, Button, Card, ErrorMessage, FormField, Modal } from '../components/ui.jsx';
import { useAuth } from '../context/AuthContext.jsx';
import { useAsync } from '../hooks/useAsync.js';
import { formatCurrency } from '../utils/format.js';

function BuyDialog({ quote, defaultName, onClose }) {
  const navigate = useNavigate();
  const [insured, setInsured] = useState(defaultName || '');
  const [nominee, setNominee] = useState('');
  const [error, setError] = useState('');
  const [serverError, setServerError] = useState(null);
  const [pending, setPending] = useState(false);

  async function submit(e) {
    e.preventDefault();
    if (insured.trim().length < 2) {
      setError('Insured person’s name is required.');
      return;
    }
    setError('');
    setPending(true);
    setServerError(null);
    try {
      const body = { quote_id: quote.id, insured_name: insured.trim() };
      if (nominee.trim()) body.nominee_name = nominee.trim();
      const policy = await createPolicy(body);
      navigate(`/checkout/${policy.id}`);
    } catch (err) {
      setServerError(err);
      setPending(false);
    }
  }

  return (
    <Modal title="Who is this policy for?" onClose={onClose}>
      <form className="form" onSubmit={submit} noValidate>
        <FormField label="Insured person’s full name" error={error}>
          <input value={insured} onChange={(e) => setInsured(e.target.value)} autoComplete="name" autoFocus />
        </FormField>
        <FormField label="Nominee name (optional)">
          <input value={nominee} onChange={(e) => setNominee(e.target.value)} />
        </FormField>
        <ErrorMessage error={serverError} />
        <Button type="submit" size="lg" loading={pending}>
          Continue to payment · {formatCurrency(quote.total_premium)}
        </Button>
      </form>
    </Modal>
  );
}

export default function Quote() {
  const { planId } = useParams();
  const { user } = useAuth();
  const plan = useAsync(() => getPlan(planId), [planId]);
  const [quote, setQuote] = useState(null);
  const [error, setError] = useState(null);
  const [pending, setPending] = useState(false);
  const [buying, setBuying] = useState(false);

  async function requestQuote(payload) {
    setPending(true);
    setError(null);
    try {
      setQuote(await createQuote(payload));
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="container page">
      <AsyncView state={plan} loadingLabel="Loading plan…" isEmpty={(d) => !d}>
        {(p) => (
          <>
            <div className="page-header">
              <div>
                <h1>Get a quote</h1>
                <p>
                  <Link to={`/plans/${p.id}`}>{p.name}</Link> · {p.provider?.name}
                </p>
              </div>
            </div>
            <div className="two-col">
              <Card>
                <h2 className="card-title" style={{ fontSize: '1.15rem' }}>Tell us a little about you</h2>
                <QuoteForm plan={p} onSubmit={requestQuote} pending={pending} />
                {error && <div style={{ marginTop: 16 }}><ErrorMessage error={error} /></div>}
              </Card>
              <div>
                {quote ? (
                  <QuoteResult quote={quote}>
                    <Button size="lg" block variant="accent" onClick={() => setBuying(true)}>
                      Buy this plan
                    </Button>
                  </QuoteResult>
                ) : (
                  <Card>
                    <h2 style={{ fontSize: '1.1rem' }}>Your personalised premium</h2>
                    <p className="muted">Fill in the details and we&apos;ll calculate your premium with a full breakdown. Quotes are valid for 7 days.</p>
                    <div className="premium">from {formatCurrency(p.base_premium)}<small>/year</small></div>
                  </Card>
                )}
              </div>
            </div>
            {buying && quote && <BuyDialog quote={quote} defaultName={user?.full_name} onClose={() => setBuying(false)} />}
          </>
        )}
      </AsyncView>
    </div>
  );
}
