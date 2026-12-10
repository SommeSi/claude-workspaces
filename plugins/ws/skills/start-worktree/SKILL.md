---
name: start-worktree
description: Create a new isolated workspace with git worktree. Use when the user wants to start working on a new feature, bugfix, or task in an isolated branch. Triggers on "new feature", "start working on", "create workspace", "new worktree", "isolate work".
allowed-tools: [Read, Write, Edit, Bash, Glob, Grep, AskUserQuestion, Skill, mcp__notion__notion-query-data-sources, mcp__notion__notion-update-page, mcp__notion__notion-create-pages, mcp__claude_ai_Gmail__search_threads, mcp__claude_ai_Gmail__get_thread, Agent]
---

**Respond in the user's language.**

You are creating a new isolated workspace using `git worktree`. Follow the steps below **in order**.

---

## Step 1 — Preflight (already run)

The preflight ran when this skill loaded (current git root). Output:

```json
!`/bin/bash "${CLAUDE_PLUGIN_ROOT}/scripts/ws-preflight.sh" 2>/dev/null`
```

If the block above shows a literal `!`-command instead of JSON, injection is unsupported: run the command yourself (one Bash call).

### Pick the project from the request (before anything else)

The preflight used the directory Claude runs in: that is only a default. Match the user's request against **repo names and project folder names**: `config.repos[].name` and the last folder of `git_root` for the current project, `repos` and the last folder of `root` for each entry of `other_projects`. A feature living inside a repo's code (an `arthur/` folder in a backend, say) is not a match.

- The request names repos or a project that only one `other_projects` entry has (e.g. "workspace arthur core agent" → `arthur`, `sommesi-core`, `sommesi-agent`) → re-run the preflight once on that root and use its output for every later step:
  `/bin/bash "${CLAUDE_PLUGIN_ROOT}/scripts/ws-preflight.sh" "<root>"`
- It names repos of several projects, or a project absent from both lists → ask which project before Step 2 (the folder path is enough).
- It names none → keep the current project.

Otherwise **do NOT re-run** the preflight.

### If the output contains `"error": "not_a_git_repo"`

Stop and tell the user:
> This directory is not inside a git repository. Use `/workspace:start-sandbox` instead.

### If the output contains `"error": "no_config"`

Guide the user through creating `.claude-workspaces.json` — see Appendix A at the bottom of this file.

### If the output contains `"missing_origins"`

Ask the user for the missing repo paths and offer to save them to `.claude-workspaces.local.json`.

### Otherwise

Parse the JSON output. You now have:
- `git_root`, `config`, `free_slot`, `color`, `emoji`, `repos_with_ports`, `workspaces_root`, `port_step`

Continue to Step 2.

---

## Step 2 — Derive branch, goal, spec from user message

**DO NOT ask the user for these — extract them from the conversation.**

### Step 2a — Pick a starting point: sprint card or client mail (only if `config.notion` or `config.mail` exists)

Run this **only when** `config.notion` is set **and** the user's message has no clear goal (e.g. just "start worktree"), or mentions the sprint / Notion / "mes cartes". If the user already described the task, skip to the derivation below — no extra call.

1. `week` = ISO week number of today (`%V`, no leading zero). Sprint value = `config.notion.sprint_format` with `{week}` replaced (e.g. `"Sprint {week}"` → `"Sprint 44"`).
2. **If the preflight output has `sprint_cards.cards`, use them and make no Notion call** (the preflight already queried the API: sprint, assignee, excluded statuses, priority order). Go straight to step 4. If `sprint_cards.error` is set, mention it in one line and fall back to the MCP query below.
   Otherwise (no token in the keychain), **your very first tool call** — no thinking out loud, no text before it — is **one** call to `mcp__notion__notion-query-data-sources`:
   ```json
   {"data": {"mode": "rows", "data_source_url": "<config.notion.data_source>", "limit": 30,
     "filter": {"type": "group", "operator": "and", "filters": [
       {"type": "property", "property": "<config.notion.sprint_property>", "propertyType": "multi_select",
        "operator": "enum_contains", "value": {"type": "exact", "value": "<sprint value>"}},
       {"type": "property", "property": "<config.notion.assignee_property>", "propertyType": "person",
        "operator": "person_contains", "value": {"type": "relative", "value": "me"}}
     ]}}}
   ```
3. Drop rows whose `<config.notion.status_property>` is in `config.notion.exclude_status`. Sort by priority (Critical → Low).
4. **No cards / Notion error** → say so in one line and fall back to the normal derivation (ask for the goal only if the message has none).
   **Client mails** (only if `config.mail` is set): **if the preflight output has `mails.threads`, use them and make no Gmail call** (a cache warmed in the background at session start; `mails.age_min` = its age, say it only if > 30). `mails.refreshing` (cache not built yet) or no `mails` key → in the **same message** as the Notion MCP call above — or as your very first tool call when the cards came from the preflight — call `mcp__claude_ai_Gmail__search_threads` `{"query": "<config.mail.query>", "pageSize": 10}`. Keep threads whose last message is from outside the company and that don't already read as fixed ("corrigé", "c'est bon", "résolu" from us). Gmail unavailable → skip mails silently.
5. Otherwise, immediately `AskUserQuestion` (single-select, max 4 options; "Other" covers free text). Mix both sources: up to 2 most recent client mails first, then the top cards by priority to fill 4.
   - card → label `🗂 <title ≤ 5 words>`, description: `<Type> · <Feature> · <Priority> · <Statut>`;
   - mail → label `📧 <subject ≤ 5 words>`, description: `<client domain> · <date> · <last sender name>` (from the cache: `domain`, `date`, local part of `sender`).
   **A mail is picked** → invoke the project skill named in `config.mail.skill` (e.g. `bug-from-mail`) on that thread, starting at its thread-reading step: it reads the thread, splits it into bugs, dedupes against Notion and creates the card(s). Then use the created (or existing) card exactly like a picked card in step 6.
6. From the chosen card:
   - **Goal** = title + `Description générale` (if any)
   - **Branch** = `<prefix>/<feature-slug>/task-<ID>-<2–3 title keywords>`, prefix from `Type`: `Bug`→`fix`, `Refacto`→`refactor`, `Documentation`→`docs`, else `feat`; `<ID>` = `userDefined:ID`. **Keep `task-<ID>`** — the GitHub Action moves the card (In Review / Staging / Production) by finding it in the branch name.
   - **Spec** = card `url`
7. After the pick, go **straight to the Step 3 recap** in the same reply (no tool call in between).

If the user picks "Other", treat their text as the goal and continue below.

### Step 2b — Derive

- **Goal**: what the user described wanting to do. If unclear, use a short summary.
- **Branch**: derive from the goal using conventional format (`feat/*`, `fix/*`, `chore/*`, `refactor/*`, `docs/*`, `test/*`, `style/*`, `perf/*`). Extract 2–4 keywords, slugify. **Pure string manipulation — NO tool calls.**
- **Spec**: if the user mentioned a ticket/URL, use it. Otherwise `none`.

If the user explicitly provided a branch name, use it as-is.

Compute:
- `slot` = `free_slot` from preflight
- `slug` = branch with `/` replaced by `-`
- `workspace_path` = `<workspaces_root>/<slug>`
- ports from `repos_with_ports`

### Optional repos (opt-in)

Some repos in `repos_with_ports` may have `"optional": true`. These are **skipped by default** — most workspaces don't need them, and skipping a repo avoids an extra worktree + base-branch pull.

Include an optional repo **only when the user's message explicitly asks for it** (e.g. "with webhook", "avec le webhook", "+ webhook"). Build:

- `WS_INCLUDE` = comma-separated names of the optional repos to include (empty string if none).

Non-optional repos are always created.

---

## Step 3 — Recap and confirm

Show a clear summary. Example:

```
Ready to create workspace:

  Project:   /Users/you/code/my-app
  Branch:    feat/polo/export-csv
  Slug:      feat-polo-export-csv
  Slot:      w3
  Color:     🟣 #2a1a3a (Purple)
  Path:      /Users/you/workspaces/feat-polo-export-csv

  Repos:
    back  →  /Users/you/workspaces/feat-polo-export-csv/back  (port 3030)
    front →  /Users/you/workspaces/feat-polo-export-csv/front (port 4030)

  Hooks:
    post_create: cd $WORKSPACE_PATH/back && bundle install
    db_create:   (none)

Confirm? [Y/n]
```

**List only the repos that will be created** (non-optional repos + any in `WS_INCLUDE`). If there are optional repos you are NOT including, add a one-line hint so the user knows they exist, e.g.:

```
  (webhook is optional and skipped — say "with webhook" to include it)
```

Wait for the user's response. Accept: `y`, `yes`, `o`, `oui`, or empty. **Anything else cancels.**

---

## Step 4 — Create the workspace (single Bash call, in the background)

Run the orchestrator **with `run_in_background: true`** (it takes ~30–60 s: git pulls, DB clones, installs). Right after launching, tell the user in one line that the workspace is being created and that they can keep talking (e.g. describe the feature); do not poll — the completion notification triggers Step 5. It chains **worktree creation → file generation → DB isolation → post_create hook → registry update → terminal color** in one bash process.

```bash
WS_INCLUDE="<comma-separated optional repos, or empty>" \
/bin/bash "${CLAUDE_PLUGIN_ROOT}/scripts/ws-create.sh" \
  "<workspace_path>" "<slot>" "<branch>" "<color>" "<emoji>" "<git_root>" "<spec>" "<goal>"
```

**If the workspace comes from a Notion card**, send in the **same message** as the Bash call above (parallel, zero added latency) one `mcp__notion__notion-update-page` call: `{"page_id": "<card url>", "command": "update_properties", "allow_async": true, "properties": {"<config.notion.status_property>": "🔄 In Progress"}}`. A Notion failure never blocks creation — mention it in one line at the end.

**Client meeting (Noota)** — only if the `mcp__noota__search_contacts` tool exists and the goal, card or mail names a client person or company. Also in the **same message** as the Bash call, launch **one background agent** so the user never waits on it: `Agent` with `run_in_background: true`, `model: "sonnet"`, description `Noota meeting link`, and this prompt filled in (from a mail, the client is the sender's domain without TLD):

```
Find the client meeting behind this task and return its link. Ask nothing; on any failure answer `none`.
Task: <goal>. Client person: <name or none>. Client company: <company or none>. Notion card: <card url or none>.
1. mcp__noota__search_contacts {"name": "<person>"} (no person: {"company": "<company>"}).
2. mcp__noota__search_records {"contact_ids": [<up to 10 ids>], "start_date": "<today − 120 days>T00:00:00", "limit": 10, "user_timezone": "Europe/Paris"}. Keep up to 2 meetings whose title or summary relates to the task; none relates → the most recent one.
3. Link per meeting: <only if config.noota.notion_data_source is set:> mcp__notion__notion-query-data-sources {"data": {"mode": "rows", "data_source_url": "<config.noota.notion_data_source>", "limit": 2, "filter": {"type": "group", "operator": "or", "filters": [{"type": "property", "property": "<config.noota.meeting_id_property, default Meeting ID>", "propertyType": "text", "operator": "string_is", "value": {"type": "exact", "value": "<record ID>"}}]}}} → the row url (the meeting's Notion page: report + full transcript). Not found → https://app.noota.io/dashboard/meetings/<record ID>.
4. Card given → mcp__notion__notion-update-page {"page_id": "<card url>", "command": "insert_content", "position": {"type": "start"}, "allow_async": true, "content": "🎙 Réunion client : [<title> (<YYYY-MM-DD>)](<link>)"} (one line per meeting).
5. Answer only the lines `- 🎙 <title> (<YYYY-MM-DD>) : <link>`, or `none`.
```

Once **both** the creation and the agent have notified (any order), append the agent's lines under `## Spec` in `<workspace_path>/CLAUDE.local.md` (one Edit) and show them in Step 5 — or in one line if Step 5 was already shown. `none` or an agent failure → nothing to say; never wait on it before Step 5.

`WS_INCLUDE` opts optional repos in (see Step 2). Omit it or pass `""` to create only the default (non-optional) repos.

What it does internally:
- **worktree-create**: parallel `git worktree add` per repo + base-branch pull
- **generate-files**: CLAUDE.local.md, .worktree-env.sh, .vscode/settings.json, .code-workspace, .env.local with port substitution, Rails credentials
- **db-isolate**: rewrites DATABASE_URL / CACHE_DATABASE_URL / etc. to `<name>_w<slot>`, clones via `CREATE DATABASE … TEMPLATE`. Fallback to `bin/rails db:create db:schema:load`
- **post_create hook**: runs with `$SLOT`, `$BRANCH`, `$SLUG`, `$PORT`, `$WORKSPACE_PATH` substitution
- **registry update**: adds the workspace entry atomically
- **terminal color**: applies the workspace color

**On failure** the orchestrator self-cleans (removes worktrees + branches, deletes `$WS_PATH`) and exits non-zero. The registry is NOT updated. Stop and report the error.

---

## Step 5 — Summary

Show a concise success message:

```
✓ Workspace created!

  🟣 [w3] feat/polo/export-csv
  Path: /Users/you/workspaces/feat-polo-export-csv

  Repos:
    back  →  port 3030
    front →  port 4030

  🎙 Point client X (2026-07-29) : <link>
```

(The 🎙 line only when the Noota agent of Step 4 already answered with a meeting.) Then ask:

> Want me to open the dev layout? (`/workspace:open`)

---

## Rules

- **Never create without confirmation.** Always show the recap (Step 3) and wait for explicit approval.
- **If a hook fails, stop and report.** Do not leave partial state.
- **Expand `~` to `$HOME` in all paths** before running shell commands.
- **Do NOT spawn subagents or reimplement script work inline** (only exception: the background Noota agent of Step 4).
- **Do NOT use tool calls to derive branch names.** Pure string manipulation only.

---

## Appendix A — Creating a new config

Guide the user through creating `.claude-workspaces.json`, **one question at a time**:

1. **How many repositories does this project use?** (1 for single repo, or a number for multi-repo)
2. For **each repo**, ask:
   - **Name** (e.g. `back`, `front`, `app`)
   - **Port base** (e.g. `3000`)
   - **Is this the current repo?** If yes, `origin` is `"."`. If no, ask for the relative path — explain this goes in the **local** config.
3. **Where should workspaces be created?** (default: `~/workspaces`)
4. **Port step** — how many ports to skip between slots? (default: `10`)
5. **Any setup hooks?** (all optional):
   - `post_create` — runs after worktree is created (e.g. `bundle install`, `yarn install`)
   - `db_create` — sets up a database
   - `db_destroy` — tears down the database

Generate **two JSON files** and show for confirmation:

**Shared** (`.claude-workspaces.json` — committed):
```json
{
  "workspaces_root": "~/workspaces",
  "port_step": 10,
  "repos": [
    { "name": "back", "origin": ".", "port_base": 3001 },
    { "name": "front", "port_base": 3000 }
  ],
  "hooks": {
    "post_create": "cd $WORKSPACE_PATH/back && bundle install"
  }
}
```

**Local** (`.claude-workspaces.local.json` — gitignored):
```json
{
  "repos": {
    "front": { "origin": "../frontend-app" }
  }
}
```

Check if `.claude-workspaces.local.json` is in `.gitignore`. Then re-run Step 1 (preflight).
