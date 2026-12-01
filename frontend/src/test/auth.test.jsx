import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { saveSession } from '../api/session.js';
import ProtectedRoute from '../components/ProtectedRoute.jsx';
import Login, { safeNext } from '../pages/Login.jsx';
import Register from '../pages/Register.jsx';
import { validatePassword } from '../utils/validation.js';
import { renderWithProviders } from './renderWithProviders.jsx';

function stubFetch(status, body) {
  const fn = vi.fn().mockResolvedValue({ ok: status < 300, status, text: () => Promise.resolve(JSON.stringify(body)) });
  vi.stubGlobal('fetch', fn);
  return fn;
}

describe('Login form', () => {
  it('shows validation errors and does not call the API when empty', async () => {
    const spy = stubFetch(200, {});
    renderWithProviders(<Login />, { route: '/login', path: '/login' });
    await userEvent.click(screen.getByRole('button', { name: /log in/i }));
    expect(screen.getByText('Email is required.')).toBeInTheDocument();
    expect(screen.getByText('Password is required.')).toBeInTheDocument();
    expect(screen.getByLabelText('Email')).toHaveAttribute('aria-invalid', 'true');
    expect(spy).not.toHaveBeenCalled();
  });

  it('rejects an invalid email format', async () => {
    renderWithProviders(<Login />, { route: '/login', path: '/login' });
    await userEvent.type(screen.getByLabelText('Email'), 'not-an-email');
    await userEvent.type(screen.getByLabelText('Password'), 'whatever1');
    await userEvent.click(screen.getByRole('button', { name: /log in/i }));
    expect(screen.getByText('Enter a valid email address.')).toBeInTheDocument();
  });

  it('logs in, stores the session and follows a safe ?next= path', async () => {
    const fetchFn = stubFetch(200, {
      access_token: 'jwt-token',
      token_type: 'bearer',
      expires_in: 3600,
      user: { id: 1, email: 'demo@coverwise.test', full_name: 'Demo User', role: 'customer' },
    });
    renderWithProviders(<Login />, { route: '/login?next=%2Fclaims', path: '/login' });
    await userEvent.type(screen.getByLabelText('Email'), 'demo@coverwise.test');
    await userEvent.type(screen.getByLabelText('Password'), 'secret123');
    await userEvent.click(screen.getByRole('button', { name: /log in/i }));
    await screen.findByText('/claims');
    expect(fetchFn.mock.calls[0][0]).toMatch(/\/auth\/login$/);
    expect(JSON.parse(sessionStorage.getItem('coverwise.session')).token).toBe('jwt-token');
  });

  it('safeNext blocks open redirects', () => {
    expect(safeNext('/dashboard', '/x')).toBe('/dashboard');
    expect(safeNext('//evil.com', '/x')).toBe('/x');
    expect(safeNext('https://evil.com', '/x')).toBe('/x');
    expect(safeNext(null, '/x')).toBe('/x');
  });
});

describe('Register password validation', () => {
  it('validatePassword enforces length, letter and digit', () => {
    expect(validatePassword('')).toMatch(/required/);
    expect(validatePassword('abc1')).toMatch(/at least 8/);
    expect(validatePassword('abcdefgh')).toMatch(/letter and one digit/);
    expect(validatePassword('12345678')).toMatch(/letter and one digit/);
    expect(validatePassword('abcdefg1')).toBe('');
  });

  it('shows a weak-password error and mismatched confirmation in the form', async () => {
    const spy = stubFetch(201, {});
    renderWithProviders(<Register />, { route: '/register', path: '/register' });
    await userEvent.type(screen.getByLabelText('Full name'), 'Asha Rao');
    await userEvent.type(screen.getByLabelText('Email'), 'asha@example.com');
    await userEvent.type(screen.getByLabelText('Password'), 'password');
    await userEvent.type(screen.getByLabelText('Confirm password'), 'password2');
    await userEvent.click(screen.getByRole('button', { name: /create account/i }));
    expect(screen.getByText('Password must contain at least one letter and one digit.')).toBeInTheDocument();
    expect(screen.getByText('Passwords do not match.')).toBeInTheDocument();
    expect(spy).not.toHaveBeenCalled();
  });

  it('shows a friendly message when the email is taken', async () => {
    stubFetch(409, { error: { code: 'EMAIL_TAKEN', message: 'Email taken' } });
    renderWithProviders(<Register />, { route: '/register', path: '/register' });
    await userEvent.type(screen.getByLabelText('Full name'), 'Asha Rao');
    await userEvent.type(screen.getByLabelText('Email'), 'asha@example.com');
    await userEvent.type(screen.getByLabelText('Password'), 'password1');
    await userEvent.type(screen.getByLabelText('Confirm password'), 'password1');
    await userEvent.click(screen.getByRole('button', { name: /create account/i }));
    expect(await screen.findByText(/already exists/i)).toBeInTheDocument();
  });
});

describe('ProtectedRoute', () => {
  it('redirects anonymous users to /login with next', () => {
    renderWithProviders(
      <ProtectedRoute>
        <p>Secret dashboard</p>
      </ProtectedRoute>,
      { route: '/dashboard?tab=1', path: '/dashboard' },
    );
    expect(screen.queryByText('Secret dashboard')).not.toBeInTheDocument();
    expect(screen.getByTestId('location')).toHaveTextContent('/login?next=%2Fdashboard%3Ftab%3D1');
  });

  it('renders children for a signed-in user', () => {
    saveSession({ token: 't', user: { id: 1, role: 'customer' } });
    renderWithProviders(
      <ProtectedRoute>
        <p>Secret dashboard</p>
      </ProtectedRoute>,
      { route: '/dashboard', path: '/dashboard' },
    );
    expect(screen.getByText('Secret dashboard')).toBeInTheDocument();
  });

  it('blocks customers from admin-only routes', () => {
    saveSession({ token: 't', user: { id: 1, role: 'customer' } });
    renderWithProviders(
      <ProtectedRoute role="admin">
        <p>Admin panel</p>
      </ProtectedRoute>,
      { route: '/admin', path: '/admin' },
    );
    expect(screen.queryByText('Admin panel')).not.toBeInTheDocument();
    expect(screen.getByText('Access restricted')).toBeInTheDocument();
  });
});
