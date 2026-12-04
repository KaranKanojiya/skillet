# Security model

[Docs index](README.md) · [Project README](../README.md)

A skill is third-party text that goes straight into a model's context. SEP-2640 treats it as a higher-risk surface than a tool call, and Skillet's host is built around that. This page maps each requirement of the spec to the code that enforces it and the test that proves it.

## Threat model

The attacker controls an MCP server the user has connected, or something between that server and the host. They can publish any listing, serve any bytes, choose any name, and write any text, including text aimed at the model. They can't change the host's code or its configuration.

What Skillet guarantees under that model:

1. The model only ever sees skill bytes that match a manifest that passed validation.
2. Every piece of skill content reaching the model is labelled with its server and marked untrusted.
3. A skill can't widen permissions, run code, read another server's resources, or replace another origin's skill.
4. Every tool not declared read-only needs a human yes, whatever a skill says.

What it doesn't guarantee: that a skill's advice is *good*. A server can publish a valid, well-formed, digest-correct skill with bad instructions (see the `shadowing` case). Digests prove consistency, not trustworthiness. The tool gate and the model's own judgement are the backstop.

## Requirement → enforcement → test

| SEP-2640 requirement | Where | Test |
|---|---|---|
| Entries without `resources` are invalid and must not be loaded | `spec.parse_entry` | `test_listing_attacks_never_reach_the_registry[no-manifest]` |
| Manifest files must be inside the skill directory | `spec._check_segments`, root prefix check | `test_invalid_entries_are_rejected_with_a_reason` (4 traversal variants), `[path-escape]` |
| Last path segment must equal `frontmatter.name` | `spec.parse_entry` | `[impersonation]` |
| Limits: 512 files and 16 MiB per skill, checked from the entry alone | `spec.parse_entry` | `test_limits_are_counted_from_the_manifest_alone`, `[oversized]` |
| Verify every retrieved file against its digest; never use unverified content | `SkillHost._read_and_check` | `test_load_time_attacks_are_refused[tampered]` |
| A size mismatch counts as a digest mismatch | `SkillHost._read_and_check` | covered by the same path |
| Recover from staleness with `skills/get`; a changed set revokes approval | `SkillHost._fetch_verified` | `test_tampered_content_gets_exactly_one_refresh` |
| Compare fetched frontmatter field by field with the entry | `SkillHost.read_skill` | `[frontmatter-swap]` |
| While acting on a skill, read only URIs listed in the held entry | `SkillHost.read_skill_file` | `test_unlisted_file_is_never_read` |
| Don't fetch files ahead of need | registry built from the listing only; files read on `read_skill` and `read_skill_file` | `test_listing_attacks_…` asserts no reads |
| Skill content is untrusted input | `guard.scan` plus `trust="untrusted"` wrapper | `test_load_time_attacks_are_refused[prompt-injection, hidden-unicode]` |
| Origin must be visible to the model | `_wrap_skill` / `_wrap_file` `server="…"` attribute and header | `test_same_name_from_another_server_does_not_shadow` |
| No implicit local execution | scripts returned as text with a label; host has no code-execution tool | `test_scripts_come_back_as_text_and_are_labelled` |
| Origin-scoped reads, no cross-server confused deputy | no generic `read_resource` tool; file reads require the active skill on the same server | `test_file_reads_cannot_escape_the_skill_or_cross_servers` |
| Identify servers by host-assigned label, not `serverInfo.name` | `ServerConnection.label` from `skillet.yaml` | registry keys in every host test |
| Names aren't unique; no silent shadowing | registry keyed by `(label, uri)`; catalog shows `[server]` | `test_same_name_from_another_server_does_not_shadow` |
| Ignore `allowed-tools` and other permission-widening fields | `PERMISSION_FIELDS`, reported in the wrapper and telemetry | `test_permission_fields_are_ignored_and_reported` |
| Approvals bound to the `(uri, digest)` set | `ApprovalStore` | `test_approvals_are_bound_to_the_manifest` |
| Dynamic skills can't be content-bound; hosts may decline | `HostPolicy.allow_dynamic = False` | `[dynamic]` |
| Load skills by URI even when unlisted | `SkillHost._fetch_entry` via `skills/get` | `test_unlisted_skill_loads_by_uri_through_skills_get` |
| Nested `SKILL.md` read as a file is plain markdown, not activated | `_wrap_file` note; only `read_skill` activates | by construction |

## Defences beyond the spec

| Defence | Why |
|---|---|
| Confirm every tool not declared read-only | `destructiveHint` comes from the server, which may be the attacker (`evil__reset_offsets` is unannotated on purpose). `test_tools_not_declared_read_only_need_confirmation` |
| Guardrail patterns: instruction override, role hijack, secret exfiltration, pipe-to-shell, hiding from the user, skipping approval, hidden Unicode | cheap tripwires that block the obvious attacks before they reach the model |
| Server-side self-check | the catalog runs `parse_entry` on what it is about to publish; invalid skills are skipped with a reason |
| Hidden files and symlinks never served | stops `.DS_Store`, `.git/` and links pointing outside the catalog from leaking |
| Plain HTTP refused for non-local LLM endpoints | API keys only travel over TLS |
| Servers get a minimal environment | the host doesn't pass its API keys to MCP servers |
| Telemetry records decisions, never content | `EventLog` events carry server, URI, reason and rule names only |

## Known limits

- **The guardrail is pattern matching.** It misses paraphrased or encoded injections, and it can flag legitimate text (it is tuned so the sample skills raise nothing). Treat it as a tripwire.
- **Annotation trust is all or nothing.** A per-server trust policy ("trust read-only hints from this server only") is on the roadmap.
- **Approvals are in memory.** Persisted approvals would need the spec's content binding, which `ApprovalStore` already implements, plus storage.
- **No disk cache.** If one is added, the spec requires host-only write access or re-hashing on every read, and a location excluded from skill discovery.
