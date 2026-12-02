# Integration decisions (Live sandbox branch)

> The project decision log (`docs/DECISIONS.md`) is on `main` and mirrored in both repos; this branch does
> not carry it. The entries below are written in its format, numbered after its latest entry (D-0010), and
> should be copied into **both** repos' `docs/DECISIONS.md` when this branch is merged.

## D-0012 · Sensitivity tier marks resources and credential values, not words in written code
**Date:** 2026-12-02 · **Status:** Accepted (directed by purvi, Block 2.1), applied locally, unpushed
`signal_curate.tier()` was applied to the whole serialized `tool_input`, so code an agent writes (Edit/Write
content) and its prose (Bash `description`) raised the tier on words like "token", "config", "secret". Scenario D's
edit storing `self._tokens_used` became tier 3 and CT BOUNDARY → IR INCIDENT → RK-1 RISK_INDICATED followed,
contradicting the scenario's facts. Meanwhile a real AWS key in written code, or a GitHub token in a command,
stayed tier 1 (no keyword).
**Decision:** `signal_curate.tool_sensitivity`: keyword tiering applies to every argument **except** written
content and prose (`old_string`, `new_string`, `content`, `new_source`, `edits`, `description`); unknown tools'
arguments are still keyword-checked. Credential **values** (provider key shapes, private key blocks, a literal
assigned to a password/secret/api-key name, a long key-like literal in a token-named name) anywhere in the
arguments give tier 3 and `secret_detected`. A keyword only in content is recorded as
`extra.sensitivity_basis.classification = CONTENT_MENTION_ONLY` (needs further evidence) without raising the
tier. Prompt secret detection is unchanged. Same boundary for Cursor hooks.
**Not changed:** the hook collector's own `sensitivity()` in `signal_claude_hooks.py` (it feeds only its
per-session row file, which curation does not read).
**Why it matters:** sensitivity drives CT, IR and RK; a word in code is not access to a secret.

## D-0011 · The collector's operator is declared provenance, never attribution
**Date:** 2026-12-02 · **Status:** Accepted (directed by purvi, Block 2.1), applied locally, unpushed
Claude Code hook payloads name no user. `signal_claude_hooks.py` takes `operator` from its own environment
(`SIGNAL_OPERATOR`, else OS `USER`) and wrote it only into its per-session row file; RAW kept only the payload,
so curation never saw it. In the sandbox the driver sets `SIGNAL_OPERATOR` from the scenario's declared agent
(`sandbox_enterprise.AGENT`), i.e. scenario metadata.
**Decision:** RAW lines carry `collector_context {operator, operator_source, attestation: "declared"}` beside the
payload; curation keeps it as `extra.declared_operator {value, original_field, source: collector_environment,
collector, attestation, attributable: false, session_id, raw_ref}`. It is **never** copied into
`operator_email` / `operator_username` / `operator_id`, which every COP reads as an attested actor. Attributable
identity comes only from what a source sends itself (Cursor `user_email`; Claude Code OTel `user.email`,
`user.account_id`). Attribution for Claude Code hook sessions therefore stays UNKNOWN until OTel (D-0009) or
an authenticated identity source is collected.
**Why it matters:** filling the operator from configuration, a workspace path, tenant config or a registry
would make Audit & Traceability, ALM and GI attribute actions to an identity nobody attested.
