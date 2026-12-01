// Inline SVG icons (decorative: aria-hidden). Original simple line art.
const base = { width: 24, height: 24, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: 1.8, strokeLinecap: 'round', strokeLinejoin: 'round', 'aria-hidden': true };

export function HealthIcon(props) {
  return (
    <svg {...base} {...props}>
      <path d="M20.8 5.6a5 5 0 0 0-7.1 0L12 7.3l-1.7-1.7a5 5 0 1 0-7.1 7.1L12 21.5l8.8-8.8a5 5 0 0 0 0-7.1z" />
      <path d="M12 10v5M9.5 12.5h5" />
    </svg>
  );
}
export function LifeIcon(props) {
  return (
    <svg {...base} {...props}>
      <circle cx="9" cy="7" r="3" />
      <circle cx="17" cy="9" r="2.5" />
      <path d="M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6M14 20c0-2 1.3-4.5 3-4.5S21 18 21 20" />
    </svg>
  );
}
export function MotorIcon(props) {
  return (
    <svg {...base} {...props}>
      <path d="M5 16h14M3 16v-3l2-5h14l2 5v3" />
      <circle cx="7" cy="17" r="2" />
      <circle cx="17" cy="17" r="2" />
    </svg>
  );
}
export function TravelIcon(props) {
  return (
    <svg {...base} {...props}>
      <path d="M2.5 19h19M3 13.5l7.5-2 4-7 2 .5-2 6.5 5-1.3c1-.3 2 .3 2.2 1.2.2.9-.4 1.8-1.3 2L5 17z" />
    </svg>
  );
}
export function BellIcon(props) {
  return (
    <svg {...base} {...props}>
      <path d="M6 8a6 6 0 1 1 12 0c0 7 3 9 3 9H3s3-2 3-9" />
      <path d="M10.3 21a1.9 1.9 0 0 0 3.4 0" />
    </svg>
  );
}
export function ShieldIcon(props) {
  return (
    <svg {...base} {...props}>
      <path d="M12 2 4 5v6c0 5 3.4 9.4 8 11 4.6-1.6 8-6 8-11V5l-8-3z" />
      <path d="m9 12 2 2 4-4" />
    </svg>
  );
}
export function MenuIcon(props) {
  return (
    <svg {...base} {...props}>
      <path d="M4 6h16M4 12h16M4 18h16" />
    </svg>
  );
}

export const CATEGORY_ICONS = { health: HealthIcon, life: LifeIcon, motor: MotorIcon, travel: TravelIcon };

export function CategoryIcon({ slug, ...props }) {
  const Icon = CATEGORY_ICONS[slug] || ShieldIcon;
  return <Icon {...props} />;
}
