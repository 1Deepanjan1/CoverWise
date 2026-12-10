/* Small pieces shared by the advisory agent panels (fraud check, KYC note, AI review). Presentational only. */
import { BAND_LABELS, BAND_TONES, NOTE_LABELS, NOTE_TONES, SUGGESTION_LABELS, SUGGESTION_TONES } from '../../utils/agents.js';
import { Badge } from '../ui.jsx';

export function AiBadge() {
  return <Badge tone="accent">AI suggestion · advisory</Badge>;
}

export function BandBadge({ band, label = 'risk' }) {
  if (!band) return null;
  const text = BAND_LABELS[band] ? `${label[0].toUpperCase()}${label.slice(1)}: ${BAND_LABELS[band]}` : `${band} ${label}`;
  return <Badge tone={BAND_TONES[band] || 'neutral'}>{text}</Badge>;
}

export function NoteBadge({ note }) {
  if (!note) return null;
  return <Badge tone={NOTE_TONES[note] || 'neutral'}>{NOTE_LABELS[note] || note}</Badge>;
}

export function SuggestionBadge({ suggestion }) {
  if (!suggestion) return null;
  return <Badge tone={SUGGESTION_TONES[suggestion] || 'neutral'}>{SUGGESTION_LABELS[suggestion] || suggestion}</Badge>;
}

/** Evidence references ({type, ref, detail}): ids and codes only, never document contents. */
export function EvidenceList({ items }) {
  if (!items?.length) return null;
  return (
    <ul className="small muted" aria-label="Evidence">
      {items.map((e) => (
        <li key={`${e.type}-${e.ref}-${e.detail}`}>{`${e.type} ${e.ref}${e.detail ? ` — ${e.detail}` : ''}`}</li>
      ))}
    </ul>
  );
}

export function NextSteps({ steps, title = 'Suggested next steps' }) {
  if (!steps?.length) return null;
  return (
    <div>
      <strong className="small">{title}</strong>
      <ul className="small">{steps.map((s) => <li key={s}>{s}</li>)}</ul>
    </div>
  );
}

/** An agent-service problem never interrupts the review it sits in: a quiet note, not an alert. */
export function AiUnavailable({ error }) {
  if (!error) return null;
  return <p className="small muted" role="status">The AI suggestion is unavailable right now ({error.message}). You can review as usual.</p>;
}
