/**
 * Build-time feature switches (Vite env). AI features need the document and rag services.
 * They are on for local development and off in container builds unless VITE_ENABLE_AI_FEATURES=true,
 * because docker-compose.yml runs only the core platform.
 */
export function aiFeaturesEnabled() {
  return String(import.meta.env.VITE_ENABLE_AI_FEATURES ?? 'true').toLowerCase() !== 'false';
}
