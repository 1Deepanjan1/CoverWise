// Small shared UI primitives.
import { cloneElement, isValidElement, useId } from 'react';
import { errorText } from '../api/client.js';

export function Button({ variant = 'primary', size, block, className = '', type = 'button', loading, children, disabled, ...rest }) {
  const cls = ['btn', `btn-${variant}`, size && `btn-${size}`, block && 'btn-block', className].filter(Boolean).join(' ');
  return (
    <button type={type} className={cls} disabled={disabled || loading} aria-busy={loading || undefined} {...rest}>
      {loading && <span className="spinner" style={{ width: 16, height: 16, borderWidth: 2 }} aria-hidden="true" />}
      {children}
    </button>
  );
}

export function Card({ as: Tag = 'div', className = '', children, ...rest }) {
  return (
    <Tag className={`card ${className}`.trim()} {...rest}>
      {children}
    </Tag>
  );
}

export function Badge({ tone = 'neutral', children }) {
  return <span className={`badge badge-${tone}`}>{children}</span>;
}

/**
 * Label + control + hint + error. The child control receives id, aria-invalid and aria-describedby.
 */
export function FormField({ label, error, hint, children }) {
  const id = useId();
  const hintId = hint ? `${id}-hint` : undefined;
  const errId = error ? `${id}-err` : undefined;
  const describedBy = [hintId, errId].filter(Boolean).join(' ') || undefined;
  const control = isValidElement(children)
    ? cloneElement(children, { id, 'aria-invalid': error ? 'true' : undefined, 'aria-describedby': describedBy })
    : children;
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {control}
      {hint && (
        <span id={hintId} className="field-hint">
          {hint}
        </span>
      )}
      {error && (
        <span id={errId} className="field-error" role="alert">
          {error}
        </span>
      )}
    </div>
  );
}

export function Loading({ label = 'Loading…' }) {
  return (
    <div className="loading" role="status" aria-live="polite">
      <span className="spinner" aria-hidden="true" />
      <span>{label}</span>
    </div>
  );
}

export function EmptyState({ title, message, action }) {
  return (
    <div className="empty">
      <svg className="empty-icon" width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
        <path d="M12 2 4 5v6c0 5 3.4 9.4 8 11 4.6-1.6 8-6 8-11V5l-8-3z" />
        <path d="M9 12h6" />
      </svg>
      <h3>{title}</h3>
      {message && <p className="muted">{message}</p>}
      {action}
    </div>
  );
}

export function ErrorMessage({ error, onRetry, title }) {
  if (!error) return null;
  const msg = typeof error === 'string' ? error : errorText(error);
  return (
    <div className="alert alert-error" role="alert">
      <p>
        {title && <strong>{title} </strong>}
        {msg}
      </p>
      {onRetry && (
        <Button variant="secondary" size="sm" onClick={onRetry}>
          Try again
        </Button>
      )}
    </div>
  );
}

export function Alert({ tone = 'info', children }) {
  return (
    <div className={`alert alert-${tone}`} role="status" aria-live="polite">
      {children}
    </div>
  );
}

/** Renders loading / error / empty / content for a useAsync result. */
export function AsyncView({ state, loadingLabel, isEmpty, empty, children }) {
  if (state.loading && !state.data) return <Loading label={loadingLabel} />;
  if (state.error) return <ErrorMessage error={state.error} onRetry={state.reload} />;
  const empt = isEmpty ? isEmpty(state.data) : Array.isArray(state.data) && state.data.length === 0;
  if (empt) return empty || <EmptyState title="Nothing here yet" />;
  return children(state.data);
}

export function Modal({ title, onClose, children }) {
  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal" role="dialog" aria-modal="true" aria-label={title} onKeyDown={(e) => e.key === 'Escape' && onClose()}>
        <div className="row-between" style={{ marginBottom: 16 }}>
          <h2 style={{ margin: 0 }}>{title}</h2>
          <Button variant="ghost" size="sm" onClick={onClose} aria-label="Close dialog">
            ✕
          </Button>
        </div>
        {children}
      </div>
    </div>
  );
}
