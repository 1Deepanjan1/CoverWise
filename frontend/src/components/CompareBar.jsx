import { Link } from 'react-router-dom';

/** Sticky bar showing the plans selected for comparison. */
export default function CompareBar({ items, onRemove, onClear }) {
  if (!items.length) return null;
  const canCompare = items.length >= 2;
  return (
    <section className="compare-bar" aria-label="Plans selected for comparison">
      <div className="container row-between">
        <div className="row">
          <strong>Compare ({items.length}/3):</strong>
          {items.map((p) => (
            <span key={p.id} className="chip-plan">
              {p.name}
              <button type="button" onClick={() => onRemove(p.id)} aria-label={`Remove ${p.name} from comparison`}>
                ×
              </button>
            </span>
          ))}
        </div>
        <div className="row">
          <button type="button" className="btn btn-ghost btn-sm" style={{ color: '#fff' }} onClick={onClear}>
            Clear
          </button>
          {canCompare ? (
            <Link to="/compare" className="btn btn-accent btn-sm">
              Compare now
            </Link>
          ) : (
            <span className="small" style={{ color: '#c8d1e4' }}>
              Select at least 2 plans
            </span>
          )}
        </div>
      </div>
    </section>
  );
}
