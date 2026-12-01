import { useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Alert, Button, Card, ErrorMessage, FormField } from '../components/ui.jsx';
import { useAuth } from '../context/AuthContext.jsx';
import { hasErrors, validateEmail } from '../utils/validation.js';

/** Only allow same-site relative redirects (prevents open redirects via ?next=). */
export function safeNext(next, fallback) {
  if (next && next.startsWith('/') && !next.startsWith('//')) return next;
  return fallback;
}

function validate(values) {
  return { email: validateEmail(values.email), password: values.password ? '' : 'Password is required.' };
}

export default function Login() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [values, setValues] = useState({ email: '', password: '' });
  const [errors, setErrors] = useState({});
  const [serverError, setServerError] = useState(null);
  const [pending, setPending] = useState(false);

  const change = (e) => setValues((v) => ({ ...v, [e.target.name]: e.target.value }));
  const blur = (e) => setErrors((er) => ({ ...er, [e.target.name]: validate(values)[e.target.name] }));

  async function submit(e) {
    e.preventDefault();
    const errs = validate(values);
    setErrors(errs);
    if (hasErrors(errs)) return;
    setPending(true);
    setServerError(null);
    try {
      const user = await login(values.email.trim(), values.password);
      navigate(safeNext(params.get('next'), user?.role === 'admin' ? '/admin' : '/dashboard'), { replace: true });
    } catch (err) {
      setServerError(err);
      setPending(false);
    }
  }

  return (
    <div className="container page">
      <div className="auth-wrap">
        <Card>
          <h1>Welcome back</h1>
          <p className="muted">Log in to manage your policies, payments and claims.</p>
          {params.get('registered') && <Alert tone="success"><p>Account created — please log in.</p></Alert>}
          <form className="form" onSubmit={submit} noValidate style={{ marginTop: 16 }}>
            <FormField label="Email" error={errors.email}>
              <input name="email" type="email" autoComplete="email" value={values.email} onChange={change} onBlur={blur} />
            </FormField>
            <FormField label="Password" error={errors.password}>
              <input name="password" type="password" autoComplete="current-password" value={values.password} onChange={change} onBlur={blur} />
            </FormField>
            <ErrorMessage error={serverError} />
            <Button type="submit" block loading={pending}>
              {pending ? 'Logging in…' : 'Log in'}
            </Button>
          </form>
          <p className="small" style={{ marginTop: 16 }}>
            New to CoverWise? <Link to="/register">Create an account</Link>
          </p>
          <div className="alert alert-info small" style={{ marginTop: 8 }}>
            <p>
              <strong>Demo accounts:</strong> demo@coverwise.test (customer) and admin@coverwise.test (admin). See the README for demo credentials.
            </p>
          </div>
        </Card>
      </div>
    </div>
  );
}
