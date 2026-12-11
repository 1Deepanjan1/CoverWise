# P7 chat memory, checked directly in PostgreSQL. Sourced by live-tests.sh (uses dc, die, say, wait_gateway_ok, PY).
# Runs only against the disposable CI project's knowledge-db (removed with `dc down -v` afterwards): never against a
# local, VM or Azure database. Queries run as the database superuser inside that container; no password is printed.

pgq() {  # pgq <database> <sql>: the single value the query returns
  dc exec -T knowledge-db sh -c \
    'PGPASSWORD="$POSTGRES_PASSWORD" psql -h 127.0.0.1 -U postgres -d "$1" -v ON_ERROR_STOP=1 -tAq' sh "$1" <<< "$2"
}

expect() {  # expect <database> <label> <sql returning one boolean>
  local got
  got="$(pgq "$1" "$3")" || die "PostgreSQL query failed: $2"
  [[ "$got" == "t" ]] || die "PostgreSQL check failed: $2 (got '${got}')"
  echo "  ok: $2"
}

# ---------------------------------------------------------------- Clear chat history (after test_chat_memory.py)
memory_clear_check() {  # memory_clear_check <state file written by tests/e2e/test_chat_memory.py>
  [[ -s "$1" ]] || die "test_chat_memory.py did not record its ids (MEMORY_CHECK_STATE)"
  local alice bob runs convs bob_runs esc question
  read -r alice bob runs convs bob_runs esc question < <("$PY" - "$1" <<'PY'
import json, sys
s = json.load(open(sys.argv[1], encoding="utf-8"))
quote = lambda ids: ",".join("'%s'" % i for i in ids)  # 32-hex ids from the API, safe to quote
assert all(str(i).isalnum() for i in s["alice_runs"] + s["alice_conversations"] + s["bob_runs"])
print(int(s["alice_id"]), int(s["bob_id"]), quote(s["alice_runs"]), quote(s["alice_conversations"]),
      quote(s["bob_runs"]), int(s["escalation_id"]), s["question"].replace(" ", "_"))
PY
)
  question="${question//_/ }"
  [[ -n "$runs" && -n "$convs" ]] || die "no ids recorded for the clear-history check"
  local ckpt="SELECT (SELECT count(*) FROM checkpoints WHERE thread_id IN (%s))
    + (SELECT count(*) FROM checkpoint_writes WHERE thread_id IN (%s))
    + (SELECT count(*) FROM checkpoint_blobs WHERE thread_id IN (%s))"
  # removed
  expect coverwise_agent "cleared conversations are gone" \
    "SELECT count(*) = 0 FROM support_conversations WHERE id IN ($convs)"
  # shellcheck disable=SC2059
  expect coverwise_agent "checkpoints, writes and blobs of the cleared runs are gone" \
    "SELECT ($(printf "$ckpt" "$runs" "$runs" "$runs")) = 0"
  expect coverwise_knowledge "the customer's assistant threads, messages and feedback are gone" \
    "SELECT (SELECT count(*) FROM conversations WHERE user_id = $alice) = 0
       AND (SELECT count(*) FROM feedback WHERE user_id = $alice) = 0
       AND NOT EXISTS (SELECT 1 FROM messages m LEFT JOIN conversations c ON c.id = m.conversation_id
                       WHERE c.id IS NULL)"
  # kept
  expect coverwise_agent "the open support request is kept with its summary" \
    "SELECT count(*) = 1 FROM support_escalations WHERE id = $esc AND user_id = $alice AND status = 'OPEN'
       AND length(summary) > 0"
  expect coverwise_agent "the audit rows of every cleared run are kept and marked memory_cleared" \
    "SELECT count(*) = $(tr -cd ',' <<< "$runs" | wc -c) + 1 FROM agent_runs
       WHERE id IN ($runs) AND (summary::jsonb ->> 'memory_cleared') = 'true'"
  expect coverwise_agent "their audit steps are kept, without the chat text" \
    "SELECT (SELECT count(*) FROM agent_steps WHERE run_id IN ($runs)) > 0
       AND NOT EXISTS (SELECT 1 FROM agent_steps WHERE run_id IN ($runs) AND detail::text LIKE '%$question%')
       AND EXISTS (SELECT 1 FROM agent_steps WHERE run_id IN ($runs) AND detail::text LIKE '%[cleared]%')"
  # the other customer is untouched
  # shellcheck disable=SC2059
  expect coverwise_agent "the other customer's conversations and checkpoints are untouched" \
    "SELECT (SELECT count(*) FROM support_conversations WHERE user_id = $bob) > 0
       AND ($(printf "$ckpt" "$bob_runs" "$bob_runs" "$bob_runs")) > 0"
}

# ---------------------------------------------------------------- migration of an existing (pre-P7) database
CONV_OLD="SELECT count(*) || ':' || md5(coalesce(string_agg(concat_ws('|', id, user_id, rag_conversation_id,
  pending::text, unresolved, scope::text, recent::text, turns, created_at, updated_at), ',' ORDER BY id), ''))
  FROM support_conversations"
ROWS="SELECT count(*) || ':' || md5(coalesce(string_agg(t::text, ',' ORDER BY t.id), '')) FROM %s t"
MEMORY_COLS="SELECT count(*) FROM information_schema.columns
  WHERE table_name = 'support_conversations' AND column_name IN ('topic', 'topics', 'refs', 'outcome')"

snapshot() {  # the pre-P7 columns of every conversation, and every escalation, run and audit step (count:md5)
  # shellcheck disable=SC2059
  echo "$(pgq coverwise_agent "$CONV_OLD") $(pgq coverwise_agent "$(printf "$ROWS" support_escalations)")" \
    "$(pgq coverwise_agent "$(printf "$ROWS" agent_runs)") $(pgq coverwise_agent "$(printf "$ROWS" agent_steps)")"
}

migrations_logged() { dc logs --no-color agent-service 2>/dev/null | grep -c '"memory_migrated"' || true; }

memory_migration_check() {
  dc stop agent-service >/dev/null
  expect coverwise_agent "the database holds conversations (with messages), escalations and agent runs" \
    "SELECT (SELECT count(*) FROM support_conversations WHERE recent IS NOT NULL AND turns > 0) > 0
       AND (SELECT count(*) FROM support_escalations) > 0 AND (SELECT count(*) FROM agent_runs) > 0"
  local before after again logged
  before="$(snapshot)"
  echo "  before: $before"
  pgq coverwise_agent "ALTER TABLE support_conversations DROP COLUMN topic, DROP COLUMN topics, DROP COLUMN refs,
    DROP COLUMN outcome" >/dev/null || die "could not simulate the pre-P7 schema"
  [[ "$(pgq coverwise_agent "$MEMORY_COLS")" == "0" ]] || die "pre-P7 schema not simulated"
  [[ "$(snapshot)" == "$before" ]] || die "simulating the pre-P7 schema changed existing data"
  echo "  pre-P7 schema simulated (memory columns dropped, every other value unchanged)"

  logged="$(migrations_logged)"
  dc start agent-service >/dev/null
  wait_gateway_ok 60 || die "agent-service not healthy after the migration"
  [[ "$(pgq coverwise_agent "$MEMORY_COLS")" == "4" ]] || die "migration did not add the four memory columns"
  after="$(snapshot)"
  [[ "$after" == "$before" ]] || die "migration changed existing data: before $before, after $after"
  expect coverwise_agent "existing conversations get empty memory columns (nothing invented)" \
    "SELECT count(*) = 0 FROM support_conversations
       WHERE topic IS NOT NULL OR topics IS NOT NULL OR refs IS NOT NULL OR outcome IS NOT NULL"
  [[ "$(migrations_logged)" == "$((logged + 1))" ]] || die "agent-service did not log exactly one migration"
  echo "  migrated: four columns added, every conversation, escalation, run and step unchanged ($after)"

  dc restart agent-service >/dev/null
  wait_gateway_ok 60 || die "agent-service not healthy after the second start"
  again="$(snapshot)"
  [[ "$again" == "$before" ]] || die "running the migration again changed data: $again"
  [[ "$(pgq coverwise_agent "$MEMORY_COLS")" == "4" ]] || die "running the migration again changed the columns"
  [[ "$(migrations_logged)" == "$((logged + 1))" ]] || die "the second start migrated again"
  echo "  second start: nothing to migrate, columns and data unchanged"
}
