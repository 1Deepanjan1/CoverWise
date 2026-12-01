import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { register } from '../api/client.js';
import { Button, Card, ErrorMessage, FormField } from '../components/ui.jsx';
import { useAuth } from '../context/AuthContext.jsx';
import { hasErrors, validateEmail, validatePassword } from '../utils/validation.js';

function validate(v) {
  return {
    full_name: v.full_name.trim().length >= 2 ? '' : 'Full name is required.',
    email: validateEmail(v.email),
    phone: !v.phone || /^[0-9+\-\s]{7,15}$/.test(v.phone) ? '' : 'Enter a valid phone number.',
    password: validatePassword(v.password),
    confirm: v.confirm === v.password ? '' : 'Passwords do not match.',
  };
}

export default function Register() {
  const navigate = useNavigate();
  const { login } = useAuth();
  const [values, setValues] = useState({ full_name: '', email: '', phone: '', password: '', confirm: '' });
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
    const payload = { email: values.email.trim(), password: values.password, full_name: values.full_name.trim() };
    if (values.phone.trim()) payload.phone = values.phone.trim();
    try {
      await register(payload);
    } catch (err) {
      setServerError(err.code === 'EMAIL_TAKEN' ? 'An account with this email already exists. Try logging in.' : err);
      setPending(false);
      return;
    }
    try {
      await login(payload.email, payload.password);
      navigate('/dashboard', { replace: true });
    } catch {
      navigate('/login?registered=1', { replace: true });
    }
  }

  return (
    <div className="container page">
      <div className="auth-wrap">
        <Card>
          <h1>Create your account</h1>
          <p className="muted">Compare plans, save quotes and buy cover in minutes.</p>
          <form className="form" onSubmit={submit} noValidate style={{ marginTop: 16 }}>
            <FormField label="Full name" error={errors.full_name}>
              <input name="full_name" autoComplete="name" value={values.full_name} onChange={change} onBlur={blur} />
            </FormField>
            <FormField label="Email" error={errors.email}>
              <input name="email" type="email" autoComplete="email" value={values.email} onChange={change} onBlur={blur} />
            </FormField>
            <FormField label="Phone (optional)" error={errors.phone}>
              <input name="phone" type="tel" autoComplete="tel" value={values.phone} onChange={change} onBlur={blur} />
            </FormField>
            <FormField label="Password" error={errors.password} hint="At least 8 characters with a letter and a digit.">
              <input name="password" type="password" autoComplete="new-password" value={values.password} onChange={change} onBlur={blur} />
            </FormField>
            <FormField label="Confirm password" error={errors.confirm}>
              <input name="confirm" type="password" autoComplete="new-password" value={values.confirm} onChange={change} onBlur={blur} />
            </FormField>
            <ErrorMessage error={serverError} />
            <Button type="submit" block loading={pending}>
              {pending ? 'Creating account…' : 'Create account'}
            </Button>
          </form>
          <p className="small" style={{ marginTop: 16 }}>
            Already have an account? <Link to="/login">Log in</Link>
          </p>
        </Card>
      </div>
    </div>
  );
}
