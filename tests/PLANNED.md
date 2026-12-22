# Planned-feature tests (strict xfail)

Every row is a test that encodes a documented but unbuilt feature. Each is `@pytest.mark.planned` + `xfail(strict=True, reason="PLANNED: <doc §section> …")`, so:

- today it **xfails** (almost all with `ModuleNotFoundError: app.<module>`: the module is the proposed seam; a few call a documented route that returns 404, or expect a Settings error that is not raised yet);
- the day the feature lands and the test passes, strict xfail turns it red (**XPASS**): remove the marker, and update the test if the design changed.

The module and function names are **proposals made by the tests**, not decisions. When the real design differs, change the test to the real name and keep the behaviour. The docs win over the tests.

Run: `tests/scripts/test.sh` (unit stage; planned tests run as xfail). Show them: `pytest -c tests/api/pytest.ini -m planned -rx tests`. See what they fail on today: add `--runxfail`.

Totals: **72 tests, 124 cases**; 121 api cases run in the unit stage, 3 are edge (`edge` + `planned`, need a live session cookie, skip otherwise).

Not covered by a test here because the repo's test image has no access to them (config, not code): Keycloak realm settings (refresh rotation, features-disabled list), Caddy rules (those are asserted live in `tests/edge/test_edge_headers.py` and `test_edge_spoof.py`), and the `.fga.yaml` model test from design 05 §3 (belongs with the future `authz/` directory).

| File | Test | Cases | Doc citation | Feature encoded |
|---|---|---|---|---|
| `api/planned/test_planned_authz.py` | `test_require_allows_only_on_explicit_check` | 1 | `docs/design/04-security-and-threat-model.md` | §3.4: deny by default; every protected action calls OpenFGA Check |
| `api/planned/test_planned_authz.py` | `test_fails_closed_when_openfga_down` | 1 | `docs/design/04-security-and-threat-model.md` | §3.4: deny by default, including when OpenFGA is unreachable (fail closed) |
| `api/planned/test_planned_authz.py` | `test_lock_semantics` | 5 | `docs/design/05-authorization-model.md` | §1 note 1: lock rule is one explicit api rule: can_propose AND (not locked OR moderator) |
| `api/planned/test_planned_authz.py` | `test_per_scope_merge_quorum_with_author_excluded` | 1 | `docs/design/05-authorization-model.md` | §1 note 2: 'can review a CR' must hold for EVERY touched scope; merge rule computed in the api, author excluded |
| `api/planned/test_planned_authz.py` | `test_blocked_user_cannot_contribute` | 1 | `docs/design/05-authorization-model.md` | §1: contributor is user:*, a `blocked` tuple removes can_contribute |
| `api/planned/test_planned_authz.py` | `test_scope_owner_sync_is_idempotent` | 1 | `docs/design/05-authorization-model.md` | §2 Tuple lifecycle: scope_owner rows mirror to scope#owner_group tuples, idempotently |
| `api/planned/test_planned_authz.py` | `test_settings_require_openfga_outside_dev` | 2 | `docs/design/04-security-and-threat-model.md` | §3.5: OpenFGA url + preshared key are required outside dev (no defaults) |
| `api/planned/test_planned_authz.py` | `test_client_never_enables_caches_or_batchcheck` | 1 | `docs/design/04-security-and-threat-model.md` | §3.5: Check query cache and iterator cache are OFF; BatchCheck is not used for decisions |
| `api/planned/test_planned_bff_sessions.py` | `test_logout_everywhere_revokes_both_stores` | 1 | `docs/design/04-security-and-threat-model.md` | §3.3: 'log out everywhere' = Keycloak user-session revocation + Valkey purge for that sub |
| `api/planned/test_planned_bff_sessions.py` | `test_logout_everywhere_route_requires_identity` | 1 | `docs/design/04-security-and-threat-model.md` | §3.3: route POST /api/me/logout-everywhere requires an identity and the CSRF gate |
| `api/planned/test_planned_bff_sessions.py` | `test_session_wide_logout_procedure_steps` | 1 | `docs/design/06-operations.md` | §7: session-wide logout = rotate cookie_secret + flush Valkey + revoke Keycloak sessions |
| `api/planned/test_planned_bff_sessions.py` | `test_api_has_no_session_module_surface` | 1 | `docs/adr/0010-bff-sessions.md` | the api never mints, stores or validates tokens/sessions (no custom session code) |
| `api/planned/test_planned_capture.py` | `test_file_upload_refused` | 1 | `docs/adr/0008-capture-dont-upload.md` | contributors submit URLs only; a file upload is refused |
| `api/planned/test_planned_capture.py` | `test_only_http_urls` | 6 | `docs/adr/0008-capture-dont-upload.md` | only public http(s) URLs; no file:, ftp:, data: or offline sources |
| `api/planned/test_planned_capture.py` | `test_ssrf_private_ranges_refused` | 9 | `docs/design/04-security-and-threat-model.md` | §3.4/TB4: SSRF guard refuses private, link-local and metadata addresses |
| `api/planned/test_planned_capture.py` | `test_ssrf_dns_rebinding_and_redirects` | 1 | `docs/design/04-security-and-threat-model.md` | TB4: DNS is resolved THEN checked; a public name resolving to a private IP is refused; redirects re-checked |
| `api/planned/test_planned_capture.py` | `test_existing_capture_reused` | 1 | `docs/design/02-evidence-pointers.md` | §7 Capture: reuse an existing Wayback capture before calling Save Page Now |
| `api/planned/test_planned_capture.py` | `test_new_capture_records_hash` | 1 | `docs/design/02-evidence-pointers.md` | §7 Capture: new capture records capture_ref and the sha256 of the captured bytes |
| `api/planned/test_planned_capture.py` | `test_wayback_refusal_means_page_level_only` | 1 | `docs/design/02-evidence-pointers.md` | §7 + OD-4 default: if Wayback refuses, the item stays proposed, capture_ref null, NO self-storage |
| `api/planned/test_planned_change_requests.py` | `test_legal_transitions` | 8 | `docs/design/03-contribution-and-review.md` | §3 CR state machine |
| `api/planned/test_planned_change_requests.py` | `test_terminal_states_have_no_exits` | 2 | `docs/design/03-contribution-and-review.md` | §3 CR state machine (merged/closed are terminal) |
| `api/planned/test_planned_change_requests.py` | `test_no_force_merge_event` | 1 | `docs/design/03-contribution-and-review.md` | §3: there is no force merge; moderators can only close |
| `api/planned/test_planned_change_requests.py` | `test_close_requires_reason` | 1 | `docs/design/03-contribution-and-review.md` | §3: close needs a reason |
| `api/planned/test_planned_change_requests.py` | `test_push_after_approval_dismisses_approvals` | 1 | `docs/design/03-contribution-and-review.md` | §3: a new push after approval resets approvals (stale-review dismissal) |
| `api/planned/test_planned_change_requests.py` | `test_author_cannot_approve` | 1 | `docs/design/03-contribution-and-review.md` | §3: authors cannot approve their own CR |
| `api/planned/test_planned_change_requests.py` | `test_coauthor_cannot_approve` | 1 | `docs/design/03-contribution-and-review.md` | §3: reviewers who co-authored commits in the CR cannot approve it |
| `api/planned/test_planned_change_requests.py` | `test_quorum_requires_every_touched_scope` | 1 | `docs/design/03-contribution-and-review.md` | §5: approval needed from >=1 eligible reviewer of EACH touched owned scope |
| `api/planned/test_planned_change_requests.py` | `test_ownerless_scope_uses_general_pool` | 1 | `docs/design/03-contribution-and-review.md` | §5: ownerless scopes fall back to the general graph-reviewer pool |
| `api/planned/test_planned_change_requests.py` | `test_required_approvals_per_scope` | 1 | `docs/design/03-contribution-and-review.md` | §5: N is 2 for high_traffic or recently locked scopes (default 1) |
| `api/planned/test_planned_change_requests.py` | `test_inference_same_approval_bar_as_evidence` | 1 | `docs/adr/0004-peer-reviewed-change-requests.md` | inferences are reviewed to the same bar as evidence |
| `api/planned/test_planned_change_requests.py` | `test_lock_blocks_non_moderators_and_freezes_open_crs` | 1 | `docs/design/03-contribution-and-review.md` | §8 Locks: locked scopes refuse CRs from non-moderators; open CRs touching them freeze |
| `api/planned/test_planned_change_requests.py` | `test_lock_requires_reason_and_expiry` | 1 | `docs/design/03-contribution-and-review.md` | §8 Locks: reason and expiry are required |
| `api/planned/test_planned_change_requests.py` | `test_big_diff_needs_moderator_ack` | 1 | `docs/design/03-contribution-and-review.md` | §4.5 Validation: >200 changed rows needs a moderator acknowledgement (soft limit) |
| `api/planned/test_planned_change_requests.py` | `test_premise_cycle_rejected` | 1 | `docs/design/03-contribution-and-review.md` | §4.4 Validation: the premise graph must be a DAG |
| `api/planned/test_planned_change_requests.py` | `test_verdict_terms_advise_not_block` | 1 | `docs/design/03-contribution-and-review.md` | §4.6 Validation: verdict-term lint is advisory (reviewer attention), never a block |
| `api/planned/test_planned_data_store.py` | `test_prefixed_ulid_ids` | 9 | `docs/design/01-data-model.md` | §1.3 Stable opaque IDs: prefixed ULIDs generated by the app (CHAR(30)) |
| `api/planned/test_planned_data_store.py` | `test_ids_unique_and_time_sortable` | 1 | `docs/design/01-data-model.md` | §1.3: IDs never repeat and sort by creation time (merge-safe, no auto-increment) |
| `api/planned/test_planned_data_store.py` | `test_authorship_is_pseudonymous` | 4 | `docs/design/01-data-model.md` | §1.5/§1.1: created_by is a pseudonymous account id (acct_…), never an email or name |
| `api/planned/test_planned_data_store.py` | `test_retire_not_delete` | 1 | `docs/design/01-data-model.md` | §1.6 Soft delete: rows are retired with a reason; the app offers no hard delete |
| `api/planned/test_planned_data_store.py` | `test_older_schema_refused` | 1 | `docs/design/01-data-model.md` | §7 Schema evolution + design 03 §4.1: a CR whose schema version is older than main's is refused |
| `api/planned/test_planned_data_store.py` | `test_schema_module_exposes_version_and_tables` | 1 | `docs/adr/0006-code-data-split.md` | the data declares its schema version; the schema/validator live in the code repo |
| `api/planned/test_planned_data_store.py` | `test_workflow_tables_not_in_versioned_schema` | 1 | `docs/design/01-data-model.md` | §3.1 Workflow state (CRs, reviews, locks) lives OUTSIDE the versioned data tables |
| `api/planned/test_planned_data_store.py` | `test_forbidden_dolt_procedures_guarded` | 4 | `docs/design/04-security-and-threat-model.md` | §3.6: the api's Dolt user cannot reset --hard, push or alter remotes |
| `api/planned/test_planned_data_store.py` | `test_writes_target_cr_branch_never_main` | 1 | `docs/design/04-security-and-threat-model.md` | §3.6 + FR-20: no direct writes to main; CRs are Dolt branches |
| `api/planned/test_planned_data_store.py` | `test_settings_require_dolt_dsn_outside_dev` | 1 | `docs/design/04-security-and-threat-model.md` | §3.6: Dolt DSN is a required secret outside dev (no defaults, *_FILE capable) |
| `api/planned/test_planned_no_doc_storage.py` | `test_no_source_text_columns_in_schema` | 1 | `docs/adr/0001-no-document-storage.md` | + 01 §5 I8: no table has a column that could hold source text |
| `api/planned/test_planned_no_doc_storage.py` | `test_quote_text_anchor_off_by_default_and_capped` | 1 | `docs/design/01-data-model.md` | §5 I8: anchor.quote_text allowed only if OD-1 selects it, capped at 64 chars; default OFF |
| `api/planned/test_planned_no_doc_storage.py` | `test_excerpt_cache_is_ttl_and_memory_only` | 1 | `docs/design/02-evidence-pointers.md` | §5.4: resolved excerpts live only in an in-memory TTL cache (default 24h), never on disk |
| `api/planned/test_planned_no_doc_storage.py` | `test_valkey_excerpt_db_not_persisted` | 1 | `docs/design/02-evidence-pointers.md` | §5.4: the Valkey excerpt DB runs with appendonly no and no RDB snapshots |
| `api/planned/test_planned_no_doc_storage.py` | `test_fabricated_quote_is_not_displayed` | 1 | `docs/adr/0001-no-document-storage.md` | a fabricated quote cannot be displayed as source text; mismatch against the live text shows nothing |
| `api/planned/test_planned_no_doc_storage.py` | `test_source_corrections_propagate` | 1 | `docs/adr/0001-no-document-storage.md` | source corrections propagate: re-resolution after the source changes returns the new text, not a stored copy |
| `api/planned/test_planned_no_doc_storage.py` | `test_backup_manifest_excludes_resolver_cache` | 1 | `docs/design/00-SDD.md` | D1/D2 + design 06 §3: restic/pg_dump backups of the data never include a resolver cache |
| `api/planned/test_planned_pointers.py` | `test_resolve_route_returns_locator_and_job` | 1 | `docs/design/02-evidence-pointers.md` | §5 Resolution protocol: GET /api/pointer/{id}/resolve returns the locator immediately plus a job ID |
| `api/planned/test_planned_pointers.py` | `test_pointer_anatomy` | 1 | `docs/design/02-evidence-pointers.md` | §2 Pointer anatomy: key + locator + optional anchor + pin(sha256, extractor@version, retrieved_at) |
| `api/planned/test_planned_pointers.py` | `test_stable_key_per_adapter` | 4 | `docs/design/02-evidence-pointers.md` | §4 Adapters: stable keys are validated per adapter (doj EFTA id, courtlistener, edgar, wayback) |
| `api/planned/test_planned_pointers.py` | `test_quote_hash_anchor_roundtrip_and_no_text` | 1 | `docs/design/02-evidence-pointers.md` | §3 Option C: hashed shingles, no source text in the anchor, re-findable after text shifts |
| `api/planned/test_planned_pointers.py` | `test_empty_extraction_falls_back_to_page_level` | 1 | `docs/design/02-evidence-pointers.md` | §3 Option A fallback: scan-only page without text yields page-level anchor, never a fabricated span |
| `api/planned/test_planned_pointers.py` | `test_change_detection` | 6 | `docs/design/02-evidence-pointers.md` | §6 Change detection (FR-8): moved / changed / broken classification |
| `api/planned/test_planned_pointers.py` | `test_withdrawn_is_never_restored` | 1 | `docs/design/02-evidence-pointers.md` | §6 + ADR-0003: withdrawn source content is never restored, no cached copy served |
| `api/planned/test_planned_pointers.py` | `test_only_verification_outcome_persisted` | 1 | `docs/design/02-evidence-pointers.md` | §5.5 Resolution: only the verification outcome is written durably |
| `api/planned/test_planned_pointers.py` | `test_cannot_cite_unapproved_item` | 3 | `docs/adr/0007-evidence-catalog.md` | citation is gated by catalog review_state == approved |
| `api/planned/test_planned_pointers.py` | `test_after_the_fact_rejection_cascades` | 1 | `docs/design/03-contribution-and-review.md` | §7 Catalog review: rejecting an approved source/item marks every dependant broken and queues re-review |
| `api/planned/test_planned_redaction.py` | `test_lint_scope_is_user_authored_fields_only` | 1 | `docs/adr/0003-redaction-is-the-publishers-job.md` | human review + lints apply to USER-AUTHORED fields only, never to source documents |
| `api/planned/test_planned_redaction.py` | `test_pii_lint_flags_patterns_not_names` | 1 | `docs/adr/0003-redaction-is-the-publishers-job.md` | + 01 §5 I7: there is no victim-name list and no machine screening of names; the PII lint flags patterns only |
| `api/planned/test_planned_redaction.py` | `test_graph_review_checklist_items` | 1 | `docs/design/03-contribution-and-review.md` | §6: the graph reviewer checklist has the five documented items |
| `api/planned/test_planned_redaction.py` | `test_approve_requires_complete_checklist` | 1 | `docs/design/03-contribution-and-review.md` | §6 + ADR-0003: approve is refused until every checklist item is ticked |
| `api/planned/test_planned_redaction.py` | `test_takedown_needs_two_admins` | 1 | `docs/design/06-operations.md` | §6 takedown runbook step 3 + FR-41: main rewrite needs two distinct admins |
| `api/planned/test_planned_redaction.py` | `test_takedown_reason_category_is_controlled` | 3 | `docs/design/06-operations.md` | §5 + FR-41/NFR-7: every takedown is logged in the transparency log with a public reason category |
| `api/planned/test_planned_redaction.py` | `test_withdrawn_pointer_breaks_dependants_and_has_no_restore` | 1 | `docs/adr/0003-redaction-is-the-publishers-job.md` | + design 02 §6: pointers to items the source withdraws break by design (status broken, banner, no restore API) |
| `edge/test_edge_planned_bff.py` | `test_session_cookie_name` | 1 | `docs/design/04-security-and-threat-model.md` | §3.3 session cookie is named __Host-corroborate_session (oauth2-proxy.cfg currently sets __Host-corroborate) |
| `edge/test_edge_planned_bff.py` | `test_logout_invalidates_server_session` | 1 | `docs/design/04-security-and-threat-model.md` | §6.5 logout invalidates the server session (replaying the cookie -> 401) |
| `edge/test_edge_planned_bff.py` | `test_no_jwt_reaches_the_browser` | 1 | `docs/adr/0010-bff-sessions.md` | + NFR-2: the browser never sees an access, refresh or ID token (no JWT in any response) |
