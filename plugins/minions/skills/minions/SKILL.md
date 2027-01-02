---
name: minions
description: Use Minions for filing work, clearing blocked work, reporting status, or setting up a repository, or updating the plugin.
---

# Minions developer guide

This skill covers six developer jobs:

1. **File work** — create or adopt a task with a grounded specification.
2. **Clear blocked work** — identify the parked state and choose the corresponding action.
3. **Report status** — inspect tasks and runs without changing them.
4. **Diagnose a run** — read one ticket's latest run and say what happened.
5. **Set up a repository** — check dispatch prerequisites and prepare repository guidance.
6. **Update the plugin** — run the plugin update when the user asks for it or accepts the version notice.

At the start of every session, call `minions_guide` once and use its `tools` list and `version` as the current tool inventory. Do not rely on a remembered tool list.

The Minions MCP server instructions are authoritative. Follow them when they are more recent or
more specific than this skill. This skill is a longer working guide, not a replacement for those
instructions. Do not restate connection setup; see `plugins/minions/README.md` for that.

## Consent and safety

These are user-controlled operations. Never answer a clarification, approve a CI fix, merge,
pause, or delete anything without the user's explicit decision. Reading status and setup facts is
safe; any tool that changes work requires the user's decision immediately before the action.
This rule covers every slash command in `commands/`, including `/spec`, `/why`, `/fix-ci`,
`/answer`, `/merge`, `/depends`, `/pause`, `/resume`, `/delete`, `/restore`, `/unblock`, and `/bugs`; call a mutating tool
(`create_task`, `create_task_followup`, `resolve_ci_fix`, `refresh_ci`, `run_ci_fixer`, `accept_failing_check`, `stop_accepting_failing_check`, `retry_pr_responder`, `close_pr_question`, `resolve_pr_feedback`, `answer_clarification`, `accept_recommended_answers`, `merge_task`, `mark_task_merged`, `merge_feature`, `mark_feature_merged`, `rebuild_task_on_destination`, `rebuild_feature_on_destination`, `set_dependency`, `set_wave_auto_merge`, `set_task_owner`, `set_task_destination_branch`, `set_task_source_branch`, `set_task_commit_type`, `set_task_type`, `set_task_live_recording`, `set_task_no_tests`, `set_task_wordpress_site`, `set_user_department`,
`pause_task`, `resume_task`, `start_plan_only_build`, `set_task_plan_only`, `set_task_allow_split`, `create_feature_fix_task`, `delete_task`, `restore_task`, `delete_feature`, `restore_feature`, `remove_draft`, `switch_org`, `dismiss_tracker_sync`, `dismiss_verification_notice`, `acknowledge_builder_runaway`, `sign_off_task`, `set_board_import_fields`, or `cancel_repo_command`) only when that explicit decision immediately precedes it. A deletion reason chosen by the assistant on the user's behalf does not count as consent; the user must name the reason.

Task ownership does not limit answering, resolving a handback, resuming, merging, or requesting changes. Whether the user can act comes only from a tool refusal, an item's `action.canAct`, or `get_task.actions[*].reason`; report that reason verbatim. Never infer a restriction from `owner.isYou`.

On an error result (`isError: true`), parse `content[0].text` as JSON and read `error.code` first; branch on it: `not_found` means say the task is not visible to this connection; `permission_denied` means say so and stop; `not_in_window`, `already_merged`, `stale_plan_version`, `ambiguous`, `in_progress`, `idempotency_conflict`, and `already_removed` mean relay the message and follow its instruction; `partial_failure` means list `details.steps`; an error result never carries `structuredContent`; `error.message` is the text to relay.

Use the live results returned by the MCP. Do not infer a repository, branch, policy, ticket state,
blocker, or threshold from this document or from an earlier conversation.

## Organizations

Every tool acts in this connection's **active organization** — the one chosen on the consent screen
when the assistant was connected, or the one `switch_org` last set. `list_repos` names it in its
`org` field; read that back to the user when it matters. A user who belongs to several
organizations may ask to work in another one:

- Call `list_orgs` to see the organizations the user can act in; `active: true` marks the current
  one. Use it when the user names an organization you do not recognise, when a repository they
  expect is missing from `list_repos`, or when they ask which organization they are working in.
- Call `switch_org` only after the user explicitly asks to work in a named organization that
  `list_orgs` returned. It applies from the next call: call `list_repos` again afterwards rather
  than reusing an earlier result. Never switch to guess where a repository might live.
- If the organization is not in `list_orgs`, say so; membership is managed in the web application.
- An org admin sees and manages every team with `list_teams`, `add_team_member`, and `remove_team_member`. `list_team_members` shows a team's members and pending invites to the same people who may manage it; `list_user_teams` shows the teams a person is on (own teams for anyone; org admins read anyone in the organization; a lead reading someone else sees only the teams the lead leads). Org admins also invite people with `invite_user`. A team lead sees only the teams they lead in `list_teams` and may add or remove members of those teams; inviting people is for org admins. Any other team operation is managed in the web application.
- Each team member has a level on each repository and tracker board their team uses: Member (the default), View (reads the settings) or Edit (changes them). `get_repo_access` and `get_board_access` list who holds which level and need View; an org admin sets one with `set_repo_access` or `set_board_access`. Ask the user before changing a level.
- `get_board_import_fields` reads a Jira board's ordered list of custom fields copied into task descriptions at import, plus field ids Jira most recently omitted; it requires View access. `set_board_import_fields` replaces that ordered list and writes to board settings history; it requires Edit access and is Jira-only. Show the current list, ask the user to confirm the exact fields and order, then call the setter only after that confirmation.
- Every member may use `set_user_department` to set or clear their own descriptive department in the active organization. Organization admins may use it for another active member after confirming that person and department with the user. `department` is `engineering`, `product`, `operations`, or `c_suite`, or `null` to clear it; it never changes permissions.

## File work

### Start with live repository facts

Call `list_repos` **first**, before asking the user to choose filing options. Use its result as the
source of truth:

- Ask the user to choose a repo from the returned repositories, or up to ten repos for one
  multi-repo task. Ask whether any chosen repo is only for the agents to read (read only): it gets
  no branch, pull request or merge.
- For each chosen repo, offer only branches in that repo's `branches` list, including its default
  branch when it is present. Ask separately for **Build from** (the fork point) and **Merge into**
  (the destination); "base branch" is ambiguous and must be clarified with the user.
- For one repo, call `create_task` with `repoId`, `mergeIntoBranch`, and `buildFromBranch`. For
  several repos, pass `repos` instead (1–10 entries), one entry per repo with its own `repoId`,
  `mergeIntoBranch`, optional `buildFromBranch`, and optional `role`. A read-only repo is an entry
  with `role: "context"` and only `buildFromBranch`, the branch it is read at; ask for that branch
  only, since a Merge into on it is refused. At least one entry must be writable. The primary repo
  is the first writable entry; pass `primaryRepoId` to choose another writable entry. `repos`
  cannot be combined with `repoId` or the top-level branch fields. `adopt_ticket` and
  `create_feature` take the same `repos` entries and roles.
- Relay any returned `warnings` to the user. A multi-repo task builds on the primary repo's runner
  image, so a warning names repos whose image differs; creation still succeeded.
- Ask the user whether to enable auto-merge, using the repo's live auto-merge settings, and read
  the creation result's `resolved` values back to them rather than assuming the request won.
- If `auto_merge_policy` is `never`, do not offer auto-merge at all. Do not present it as a
  choice, a default, or an implied option.
- Ask whether the user wants a task to be plan only. Pass `planOnly: true` to `create_task` or
  `adopt_ticket` only when they choose it; a plan-only task stops at Ready for Dev after approval
  and waits for `start_plan_only_build`.
- Ask whether Minions may propose splitting the task into a feature if it turns out too large for one
  build, and pass the answer as `allowSplit` to `create_task` or `adopt_ticket`. A person approves the
  breakdown before anything is split. For an already-written spec with more than 12 acceptance
  criteria, recommend yes and say why: a spec that size often cannot be finished in one run, and its
  criteria are divided between the tasks word for word. Skip the question for an epic. When `warnings`
  says `allowSplit` was not given, ask then and apply the answer with `set_task_allow_split`.
- Respect `auto_merge_available` and any other capability fields returned for that repo.
- Call `list_board_fields` for the chosen repo (the primary repo of a multi-repo task) before
  filing. When it returns fields, ask the user to choose a value for every `required` field from
  its `options`, offering its `defaults` when it has them, and list the other fields with their
  defaults so the user can change any of them. Pass the answers as `customFields`, keyed by field
  name. Never pick a required value on the user's behalf. When `stale` is true, say the options may
  be out of date. After creating, read `resolved.customFields` back with the branches, naming any
  value whose `source` is `default`.
- When the board has a ticket template (`get_board_template` with the board id from
  `list_tracker_boards`), write the story with the template's sections as `**Heading**` lines, in
  its order, and fill every `required` one; `create_task` reports an empty required section in
  `warnings`. The board's default labels (`defaultLabels` on `list_tracker_boards`) go on every
  ticket; pass `labels` only for the ones the user adds. Changing a board's default labels
  (`set_board_labels`) or a template (`set_board_template`) needs Edit on the board: ask first.
  What Minions writes on a board's tickets as work moves is the board's tracker updates
  (`trackerUpdates` on `list_tracker_boards`: a preset, or each moment as a new comment, a line in
  one status comment, or off). Change it with `set_board_tracker_updates` only after the user
  confirms; it needs Edit on the board. A repository has no setting of its own for this.
- Creation requires an assigned tracker board; `board` shows it. If `board` is null, ask the user to assign one before filing (with `set_repo_board`, using a board id from `list_tracker_boards`), or offer `trackerBoard: "none"` for an internal-only task on an Optional-mode repo. When `trackerBoard` is omitted, the user's Default project decides: if it is Internal, work on such a repo is internal-only and the result carries `trackingNote`; tell the user, and pass `trackerBoard: "board"` if they want a tracker ticket instead.

Do not write repository names, branch names, or organization names into a prompt or example.
Render the values from `list_repos` at run time. If the requested repo or branch is not in the
result, ask the user to choose again rather than guessing.

### Create or adopt a task

For a new task, collect the user's request and the choices above, then call `create_task` only
after the user has made the required decisions. Generate a fresh `clientRequestId` for every
`create_task`, `adopt_ticket`, and `create_feature` call. For a WordPress task, pass an optional
`wordpress` object to `create_task` or `adopt_ticket`: `databaseUrl` is required, `siteFilesUrl`
is optional, and `wordpressVersion` is optional (`latest` or a version such as `6.7.1`). Both
URLs must be public HTTPS links; Minions stores them as secrets and never returns them. For an
existing editable task, after the user confirms the replacement, call `set_task_wordpress_site`
with `key`, `databaseUrl`, and optional `siteFilesUrl` and `wordpressVersion`; it cannot change a
feature, merged, Done or removed task. To add evidence after a task exists,
call `attach_files` with inline base64 `files` or HTTPS `urls`; in Claude Code, use `{ "path": "./mockup.png" }` with the Minions plugin, which uploads the local file before the call (never base64 a local file). It accepts up to 20 files per call, up to 10 MB each and 200 MB total, the same document and image types as `create_task`, and turns ZIPs into design bundles. URLs must be public HTTPS endpoints and are fetched for at most 15 seconds. An optional
`sha256` on each file or URL is verified server-side. For an attachment failure, read the returned validation or not-found error and do not retry with a
larger or unsafe input. `attach_files` also takes a feature's epic key; every task in the feature
gets the files on its next run. `get_task` reports the SHA-256 digest, attachment size in bytes, and `addedAfterPlan`; when a task reports `addedAfterPlan`, tell the user the task page offers "Re-plan with new files".

**Whenever files are attached** (on `create_task`, `create_feature` or `attach_files`), ask the
user two questions per file before calling, and never answer them yourself:

1. "Should agents get this file itself, or only read it?" — if itself, set `agentAccess: true` on
   that file; the Builder and Test Author then get the file as attached. An unflagged file is
   reference only (its text or a preview) and its original is not kept.
2. For each file agents get: "Should it be added to your repo?" — put the answer in the request
   text (`story`, the pasted spec, or the feature's description) in words, with the path if the
   user gave one, e.g. "Add `brief.pdf` to the repo at `public/downloads/brief.pdf`" or "Agents use
   `brief.pdf`; do not add it to the repo". The Planner records it; nothing else does.

Before filing a written spec, ask whether the work already has a tracker ticket. If it does, call
`preview_ticket` first and show the user the matched Jira, Azure DevOps, GitLab, GitHub Projects, or
ClickUp ticket, including whether it is an epic and any existing children. Read
`eligibleForAdoption`; when it is false, relay `ineligibleReasons` verbatim and do not adopt. If the
result has `code: "ambiguous"`, ask for the ticket URL and call nothing else. Prefer the ticket URL
when the user has one, because a bare reference can match more than one connected board. Act on the
ticket only after the user explicitly confirms it. To file an authored spec on it, call `create_task`
with `existingTicket` set to that ticket and the complete spec in `story` with `verbatimSpec: true`,
so its `dependsOnJiraKey` and `files` are kept; the server preserves the spec for ordinary stories,
while an epic keeps its spec split-able and attaches its existing children. To take on the ticket
with no authored spec, call `adopt_ticket`, and the ticket's own description is used. When the user
provides an authored markdown or plain-text spec file with the ticket, use `adopt_ticket` with
`specFile` instead of `story`; the file becomes the task's authored spec, and the tracker description
is left unchanged. Never call `create_task` without `existingTicket` for work that already has a
ticket: that files a duplicate.

For a task that already exists, if the user explicitly chooses an attached markdown or plain-text
file as its authored spec, call `get_task` to identify its `fileId`, then call `use_file_as_spec`
with the task `key` and that `fileId`. This is only available before a Planner run starts. The file
remains listed on the task as its spec, but agents do not receive it again as an attachment. The tool
refuses files whose text was truncated; ask the user to attach the file again. Do not use this for an
addendum or another file the user has not selected as the spec.

For `create_task`, `adopt_ticket`, and
`create_feature`, report the returned `minionsUrl` as the Minions page to open; keep the returned
tracker `url` as the tracker link and report it second. For a feature, include the feature link and
each child story's `minionsUrl` when reporting the created result.

### Person-only steps in a spec

If `create_task`, `adopt_ticket`, or `create_feature` returns `manual_steps_undecided`, nothing was created. Show the user every item in `details.findings`: quote its `line` exactly and include its AC number (`ac`) and `section`. For a feature, also show the finding's `entry`, `wave`, and `title` beside the AC number.

Ask the user to choose **keep**, **remove**, or **automate** for each quoted line. **Keep** means a person signs the criterion off before merge and it is tagged `[human sign-off]`; **remove** means the step leaves the spec and is listed in a Post-deploy note; **automate** means the Planner rewrites it as an automated test. These meanings are also returned in `details.choices`.

After the user decides, resend the same call with the same `clientRequestId` and `manualSteps`: send one decision if the user chose the same option for every line, or an object mapping each AC number to its decision if answers differ. Every refused AC needs a decision or the call is refused again. Never choose for the user, and never send `keep` or any other decision the user did not state; a default, a guess, or an answer about a different spec does not count.

When the user is filing a batch and has already said what to do with manual steps, pass that answer as `manualSteps` up front on every call in the batch, without waiting for a refusal. `manualSteps` is ignored for a spec with no person-only step. After a successful create, read `resolved.manualSteps` back to the user.

### Change a task's primary repository

`get_task` reports the task's `primaryRepo`. When the user explicitly chooses a different writable
repository for a multi-repo task, call `set_task_primary_repo` with the task `key` and `repoLabel`.
It uses the same task-action permission, merge-stage lock, and audit trail as changing repository
execution order. It refuses context repositories and any repository that is not already a writable
entry; it never adds, removes, or changes a repository's role. Report the returned result and any
refusal instead of retrying with a different repository.

### Change a task's repository

Only when the user explicitly asks to move an unmerged task, call `change_task_repository` with the
Minions task `key` and the chosen `repoLabel`; `buildFromBranch` and `mergeIntoBranch` are optional.
This starts the task again in Planning on the selected repository, discarding its old plan and branch
and closing its open pull request unmerged. Ask for confirmation before making this destructive
change. For a feature child, omit branch overrides: its Build from and Merge into branches are locked
to the feature branch on the destination repository. The tool refuses tasks that are merged, Done,
removed, multi-write-repository, inaccessible, or otherwise ineligible. Relay a refusal as returned;
do not retry with a different repository unless the user chooses one.

### Change a task's Merge into branch

When the user explicitly names a new **Merge into** branch for a task, call
`set_task_destination_branch` with the task `key`, `mergeIntoBranch`, and, on a multi-repo task,
the `repoLabel` to change (it defaults to the primary repository). The branch must be one the
repository tracks (`list_repos` `branches`); an open pull request is retargeted first and nothing is
stored when the provider refuses. It is refused from Ready to Merge onward and for a feature child,
whose destination is the feature branch. Report the result or the refusal as returned.

### Change a task's Build from branch

When the user explicitly names a new **Build from** branch for a task, call
`set_task_source_branch` with the task `key`, `buildFromBranch`, and, on a multi-repo task, the
`repoLabel` to change (it defaults to the primary repository). The branch must be one the
repository tracks (`list_repos` `branches`). It is refused from Ready to Merge onward and for a
feature child. Once that repository has a task branch, changing Build from is a rebuild: only the
task's own commits move onto the new branch and the pull request's branch is replaced. The call is
refused with that explanation until you pass `rebuild: true`; tell the user and ask before resending
it with `rebuild: true`. A queued rebuild returns `rebuilding: true`. Report the result or the
refusal as returned.

### Change a task's commit type

When the user explicitly names a new commit type for a task (the `{type}` in its PR title and
merge commit, such as `fix` instead of `feat`), call `set_task_commit_type` with the task `key`
and `commitType`. `get_task` `commitType` shows the current type and whether a person chose it
(source "chosen") or it follows the task type (source "task_type"). The task's open pull requests are retitled at
once; report each one's result, including a title left alone because someone wrote it by hand. It
is refused once the task is Done, while a merge is queued or running, on a combined wave member
(change the lead task instead), and when none of the task's repositories uses a commit type.
A ticket's issue type changed in the tracker, and read back by the pipeline, does not change a type a person chose; `set_task_type` does clear a chosen `feat` or `fix`, which only followed the type.

### Change a task between Story and Bug

When the user explicitly asks to make a task a Bug or a Story, call `set_task_type` with the task
`key` and `type` (`story` or `bug`). The tracker ticket changes too: Jira and Azure DevOps change
the issue or work item type, GitHub Projects, GitLab and ClickUp add or remove the `bug` label, and
an internal or Bitbucket task changes only in Minions. A chosen `feat` or `fix` commit type is
cleared so the new type decides the PR title; any other chosen type is kept. Asking for the type a
task already has clears a chosen commit type that belongs to the other type (`fix` on a Story), as
an earlier refused change leaves, even one the user chose on purpose, so never call it only to
confirm the type a task has. If the tracker refuses (a GitHub issue whose own GitHub issue type
is Bug cannot become a Story, for one), the task keeps its type and `tracker.refusedReason` says why;
its commit type becomes the requested type's (`fix` for Bug, `feat` for Story) unless another chosen
commit type is kept, which `warnings` says. Report the reason, the warnings, and each pull request's
retitle result. It is refused
for features, follow-ups, bug reports awaiting triage, Done or merged tasks, and while a merge is
queued or running.

### Record a task's browser tests

Live recording keeps a video and screenshots of a task's browser tests, run against the task's
live environment after the Test Author finishes. It needs three switches: the organization's
Live recordings feature (a super admin turns it on), the repository's setting
(`set_repo_settings` with `liveRecordingEnabled`, read back from `get_repo_setup`), and the
task's own switch. When the user asks for a new task to be recorded, pass `liveRecording: true` to
`create_task`. For an existing task, call `set_task_live_recording` with the task `key` and
`enabled`; `get_task` `liveRecording` shows the current value. A refusal names
which of the other two switches is off: report it and do not turn that switch on unasked. Most
tasks do not need recording, so never turn it on without being asked.

### Choose whether a task needs tests

When the user explicitly asks for no tests on a new task, pass `noTests: true` to `create_task`.
For an existing task, call `set_task_no_tests` with its `key` and `enabled: true`; turn the choice
back off with `enabled: false`. `get_task` reports the choice and, while enabled, who set it. The
Test Author is skipped and the Reviewer is told that tests were not written at the user's request.
The choice can be changed only before review begins, while the task is in Backlog, Planning, Ready
for Planning Review, Ready for Dev, In Progress, Changes Requested, Needs Clarification or Ready
for Test. Ask the user before changing it; do not infer this choice from task wording.

### Product feedback

Use `submit_product_feedback`, `list_my_product_feedback`, `get_product_feedback`, and
`reply_to_product_feedback` to file feedback about Minions, read the team's replies, and respond.
Use `link_feedback_task` or `unlink_feedback_task` to manage a visible task link on an item; only the
item's reporter or a super admin may call either tool, and ask the user before making the change.
`list_my_product_feedback` accepts `scope: "mine"` (the default) or `scope: "org"`; an org admin or a
member with the feedback-reader permission may use the org scope to list every report in the active organization.
Organization admins can use `set_feedback_viewer` to grant or revoke that read-only permission.
Files use the same inline base64 `files` shape as `attach_files`, without `agentAccess`. Reading
another member's report does not grant reply, upload, or task-link permissions.

### Recover a lost create response

When a create response is not received, call `get_submission` with the generated
`clientRequestId` first. If no id was sent, call `list_my_tasks` and match the title before
retrying. A null task key means the tracker write failed and must not be recreated. Never call a
create tool again until this recovery check says that nothing was created.

Before retrying, preserve the same id and original payload when the submission failed or became
stale; a succeeded submission must be replayed rather than creating another task.

Use `verbatimSpec` only when the user supplied a complete, already-written specification and wants
that text preserved as written. Do not set `verbatimSpec` merely because a request is detailed;
ordinary requests should be sent as prose so Minions can plan them. A preserved specification
must not be silently rewritten or split.

### Make the specification survive planning

When asking Minions to plan ordinary prose, include the facts needed to produce a complete spec.
The spec must contain all of these sections:

- Context
- Goal
- Acceptance criteria
- Coverage declaration
- Technical Notes
- Implementation outline
- Assumptions
- Dependencies
- Blocks
- Out of Scope
- Test Plan
- Out of Scope for Tests

A coverage declaration line needs a colon and must name the ACs that cover it, for example:
`Failure paths: AC3`. Use the same form for `Authorization:` and `Empty & loading states:`;
when a surface truly does not apply, state `N/A` and give a reason. Do not ask for an acceptance
criterion that can be verified only by production measurement. Make ordered work explicit with a
`dependsOnJiraKeys` list (or `dependsOnJiraKey` for one); a Dependencies paragraph by itself does not create an execution
blocker.

Keep acceptance criteria observable and independently verifiable. Record assumptions instead of
hiding decisions in prose, identify blocks separately from dependencies, and state what is out of
scope. If a required fact is unknown and changes the implementation, ask the user before filing
rather than inventing it.

## Investigate before filing

Research is an open-ended, code-aware investigation of a repository: it reads the real code and
answers with `file:line` citations. The investigation is READ-ONLY — it never changes repository
or task content. Use it when the user wants to understand how something works, what is and is not
covered, or whether a behaviour is a bug, and especially when they have no access to the code
themselves. `archive_research_thread` only changes whether a thread appears in your own list; it
does not affect other people's lists.

- `start_research` opens a thread across up to 10 distinct repositories. Pass the question and the
  `repoLabels` to investigate (from `list_repos`), plus `refs` when each repository should be read
  at a chosen branch (`{repoLabel: branch}`). Its optional `persona` defaults to `general` for
  open-ended questions about the code; choose `ticket` to investigate a ticket by checking each of
  its claims against the code. The persona is fixed when the thread starts, and `start_research`,
  `get_research_thread` and `list_research_threads` return it. `ref` is the primary repository's
  compatibility shorthand; do not pass both `ref` and `refs`. `ref` and `refs` carry only branch
  overrides, so null means the repository's default branch; `branches` reports the effective
  branch per repository resolved at creation, and `commitSha` reports the commit the latest
  completed code-aware turn read, null until one has. `ask_research` adds a follow-up or redirects
  it; the whole thread and its stored `refs` are carried into each answer.
- **Answers are not instant and this is normal.** Both tools return as soon as the question is
  recorded, with `state: "running"`. Poll `get_research_thread` until `state` is `"idle"` and a new
  assistant message is present. A code-aware turn commonly takes 20-150 seconds, longer on the
  first question about a repository. Never report a running turn as a failure or a hang; tell the
  user it is still working and keep polling.
- `state` is `"abandoned"` when a turn was started and never finished — ask again. It is
  `"failed"` when the last turn errored; `error` says why, and asking again retries.
- `list_research_threads` and `get_research_thread` show the stored `refs` alongside the
  organization's investigations and the tickets each produced. Their `branches` entries show
  the effective branch resolved at creation, and `commitSha` is the commit the latest completed
  code-aware turn read (null until one has). The list hides your archived threads by default;
  pass `archived: "active"`, `"archived"`, or `"all"` to choose which threads to see.
- `archive_research_thread` takes `{threadId, archived}`: set `archived` to `true` to hide a thread
  from your default list, or `false` to restore it. This changes only your archive state; other
  people's lists are unaffected.
- `set_research_sharing` takes `threadId`, `visibility` (`me`, `people`, or `org`), optional
  `userIds` / `teamIds`, and optional `acknowledgeRepoAccessGap`. Unless you are an org admin, people
  must be on your teams and teams must be ones you are on. Only the person who started a thread
  may change its sharing; gaps in repository access return `repo_access_gap` (`gaps`) or
  `org_wide_repo_threads` (`repoLabels`) without writing until acknowledged.
- One turn at a time per thread: `ask_research` returns `in_progress` if one is already running.
- `set_research_linked_work` adds or removes existing tasks and features on a thread by tracker key.
  Pass `threadId` with `add` and/or `remove` arrays; every added key must be visible to you or the
  whole call returns `not_found`, and a thread can have at most 10 linked items. The response shows
  visible `linkedWork` and `hiddenLinkedCount` without exposing keys or titles you cannot see.
  `list_research_threads` shows only each link's kind, key and title; read the thread with
  `get_research_thread` for their state and runs.
- `rename_research_thread` sets a thread's title.
- To have research investigate a tracker ticket that is not in Minions (a Jira, Azure DevOps,
  GitLab, GitHub Projects or ClickUp key or URL; a URL is best), pass it in `linkedKeys` or
  `set_research_linked_work`'s `add`. The agent reads its description, status and newest comments
  from the tracker for every question, and results list it in `linkedTickets`. If it returns
  `ambiguous`, ask the user which candidate board and pass `{ key, boardId }`. A ticket already in
  Minions links as its task instead.
- When the user wants a write-up or a file of an investigation, `export_research_thread` returns
  the thread as one Markdown document (its details, each turn's question and answer, and the
  commit each answer read). Pass `turns` with turn numbers to export only some of them. Save the
  `markdown` to a file if they ask for one; the web app's Export button also makes PDF and Word files.

### Turning research into work

When the user is ready to act on what was found:

1. `summarize_research` distils the thread into its conclusions, preserving every `file:line`
   citation.
2. File the task as usual (`create_task`), using that summary as the Context so the pipeline
   inherits the evidence instead of a retelling.
3. `link_research_ticket` records the ticket against the thread, so the investigation behind the
   work stays findable.

## File a written spec

- If the argument is empty, ask for the complete spec text or a file path and stop.
- Ask whether this work already has a tracker ticket and wait for the answer before calling any
  create tool. If it has one, preview and confirm it as described under **Create or adopt a task**.
- Run this pre-flight over the supplied text: every `## Coverage declaration` line uses the colon
  form (`Failure paths:`, `Authorization:`, `Empty & loading states:`) and cites `AC<n>` or
  `N/A — <reason>`; no acceptance criterion requires a result that can be verified only by
  production measurement or post-deploy observation (move it to a `Post-deploy note` under Out of
  Scope or a follow-up); Context is
  short, about ten lines, with evidence as one list; and every ticket key under `## Dependencies`
  is also passed in `dependsOnJiraKeys`.
- Confirm repo, Build from, Merge into, auto-merge, and the board's custom fields from
  `list_repos` and `list_board_fields` according to the live repository facts above, never from
  the spec text.
- If any check fails, show the specific failing line and amended text, and do not call
  `create_task` until the user accepts it.
- When the user attaches files to the spec, ask the two attachment questions under **Create or adopt
  a task** and set `agentAccess` per file. The repo decision must already be in the spec's words;
  if it is not, show the line to add and wait for the user to accept it.
- After the user accepts the pre-flight, call `create_task` with `verbatimSpec: true` and the
  accepted text unchanged, and with `existingTicket` set to the confirmed ticket when the work
  already has one; read the returned `resolved` values and any `warnings` back to the user. Report the
  returned `minionsUrl` as the link to open the task, followed by the tracker `url`.
- If `create_task` is refused with `manual_steps_undecided`, follow **Person-only steps in a spec**: show each quoted line with its AC number, ask the user to choose keep, remove, or automate, then resend the same call with the user's choice. Never choose for the user.

## Clear blocked work

When the user names a ticket, call `list_blockers` with `key` set to that ticket key, regardless of who owns it. When the user asks about their team's or the organization's blocked work, call `list_blockers` with `scope: "org"`. Only an unqualified "my blocked work" request uses the default scope.

Call `list_blockers` and inspect the live task state. If a named ticket is not in the result, call `list_blockers` again with that ticket as `key` before reporting that it has no blocker. Use each item's `url` when reporting the blocked task or feature. Map the blocker to exactly one action, then explain what that action will do and ask for the user's explicit decision before calling it:

| Blocker or parked state | Tool |
| --- | --- |
| Clarification question | `answer_clarification` |
| Recommended answers available | Present each `recommendedAnswers` question and answer, ask for confirmation, then call `accept_recommended_answers` with the task key. |
| CI-fix decision | `resolve_ci_fix` |
| CI auto-fix stuck (hit its attempt cap) | `resolve_ci_fix` with `action: retry` — resets the counters and re-runs CI on the code host; on a feature it also sets auto-merge back on |
| CI interrupted (a feature's required check was cancelled or timed out) | `resolve_ci_fix` with `action: rerun_checks` — re-runs those checks on the code host; auto-merge stays as it is and the CI fixer does not start |
| PR review needs you (`pr_response`, the PR responder hit its attempt cap) | `retry_pr_responder` — resets the attempt count; the watcher queues the responder on its next check, within about 10 minutes, while the task is in review (`inReview: false` means it resumes when the task is back in review). A paused task keeps the reset and runs once resumed. Replying on the pull request also restarts it |
| Waiting on a PR reviewer's answer (`pr_question`) | Nothing by default: the task waits for the reviewer. Show `prQuestions`; only if the user decides not to wait, call `close_pr_question` with their `ids`, which lets the Reviewer and merge go on without the answer |
| PR feedback waiting for approval (blocker type pr_feedback) | `resolve_pr_feedback` — approve or decline each item in `prFeedback.items`, or approve all; approved items start within about 10 minutes. |
| Provider-reported failing CI (`ci_failed`) | Call `refresh_ci` to re-read the state, then ask whether the user wants to accept one currently failing check with `accept_failing_check` (including a required reason) or run `run_ci_fixer` against the stored failing run |
| Hand-back to the requester | `resolve_handback` |
| Proposed feature split accepted as a feature | Show the proposed breakdown, ask for the user's decision, then call `list_board_fields` for every required board field and pass the answers as `customFields` to `convert_to_feature` (optionally with edited `waves` and required `autoMerge`) |
| Proposed feature split that should remain one task | `keep_single_task` — call it when the user rejects the breakdown |
| Task in a feature found too large for one build (a child split handback) | Show `handback.childSplit.waves` (each proposed task's title and acceptance criteria), ask the user, then call `resolve_child_split` with `decision` `"accept"` to split it or `"keep"` to keep it as one ticket. `resolve_handback` refuses this blocker |
| Merge Problem | `merge_task`, but only after the underlying cause is fixed |
| Merge Problem from a conflict with Merge into while the task builds from another branch, or a feature's task whose move onto its rebuilt feature branch failed (`get_task` `actions.rebuildOnDestination` allowed) | `rebuild_task_on_destination` — moves only the task's own commits onto the branch, replaces the pull request's branch and sends the task back to review; pass `include` only for merged branches the user wants carried along |
| Feature blocked by a conflict with its Merge into branch while it builds from another branch (`get_feature` `actions.rebuildOnDestination` allowed) | `rebuild_feature_on_destination` — replays the feature's own commits onto Merge into, replaces the feature branch, then moves its open tasks' branches onto it |
| The user already merged the code outside Minions (`actions.markMerged` allowed) | `mark_task_merged`, or `mark_feature_merged` for a feature. When it returns `requiresConfirmation`, nothing was changed: show the `message` and every task in `tasks`, and call again to confirm only after the user agrees. Confirming a feature stops the agents on those tasks and marks them Done |
| Rework requested by review | `request_changes` |
| Mistaken review rework request before Minions acts | Check `get_task.changeRequest.withdrawable`; after the user confirms, call `withdraw_change_request` with the task `key` and optional `refinementId`. It works only for the newest unclaimed build, test or replan request and restores its prior status. |
| Feature review needs another attempt | `retry_feature_review` |
| A task should stop for now | `pause_task` |
| A paused task should continue | `resume_task` |
| A plan-only task is waiting after plan approval | `start_plan_only_build` — starts the build without changing its status |
| Allow or forbid splitting a task into a feature, until it is done | `set_task_allow_split` with `allowSplit: true` or `false`; tell the user the returned `effect` |
| Turn plan only on or off before plan approval | `set_task_plan_only` with `planOnly: true` or `false` |
| One task must wait on one or several others | `set_dependency` (key = the waiting task, `dependsOnJiraKeys` = the full list of tasks it waits on; an empty array clears every blocker; `get_task` `dependencies` lists each blocker with `held`, `inMinions`, `source`) |
| Tracker mirror out of step (`tracker_sync`) | `dismiss_tracker_sync` — hides the notice only; the fix for the underlying error is the tracker's workflow configuration |
| Untested-merge hold (`Awaiting your merge` with the tests-not-executed notice) | After the user has checked the tests, call `dismiss_verification_notice` with role `test-author` and kind `tests` |
| Builder runaway warning (`get_task` `builderRunaway`; not a blocker, nothing is stopped) | `acknowledge_builder_runaway` — clears the warning; explain `builderRunaway.message` first. Answering any question on the task also clears it |
| Acceptance criteria only a person can confirm (`signoff`) | `sign_off_task` — show each line of `signoffAcs` and ask the user to approve or deny. `decision: "approve"` only after they say they checked every one; `decision: "deny"` needs their reason, which sends the task back to Planning as its feedback. `merge_task` is refused until they decide |

For a hand-back, read `handback.recommendedStatus` and `resumeStatuses` from `list_blockers`. Unless the user chooses another resume status, name that destination in the confirmation question (for example, "resume at Ready for Test, building on the human commits?") and pass it as `targetStatus` to `resolve_handback`; report the returned `status` and `statusSource` afterwards.

A Merge Problem is not solved by repeatedly calling `merge_task`: inspect the cause, have it fixed,
then merge. A `ci_failed` blocker means the provider's live pull-request checks are failing: report
its `get_task.ci` check names, commit, and run URL, then call `refresh_ci` to re-read the state.
After the user confirms, call `accept_failing_check` with the failing check name and a reason to record a manual acceptance, or call `run_ci_fixer` to start a fixer against the stored failing run. When the result has `waitingForReview: true`, nothing was queued: tell the user the fixer starts when the task reaches review. For a multi-repo task, pass the selected `repoLabel`; the code host's required checks still block the merge. If the same check keeps failing on the repository for a reason nobody will fix, offer `allowOnRepo: true`, which stops it holding every task there (repository Edit level), and ask about it separately. If the user wants an accepted check to count as failing again, ask for confirmation and call `stop_accepting_failing_check`.
It is visible even when CI auto-fix is disabled, and `resolve_ci_fix` does not apply
unless the blocker is specifically `ci_confirm` or a CI auto-fix stuck blocker (`action: retry`). For parked states not represented by one of those actions, use the web application;
the remaining resolution steps are web-app actions, not substitute MCP calls. Do not call an action
just to discover what it would do when the user has not decided.

- `/fix-ci` — from `list_blockers` or `get_task`, find a blocker with type `ci_confirm` and read its
  `ciFix` fields: failing checks, commit, failing-test count versus threshold, and run URL. Present
  the two `options` labels (`Approve auto-fix` and `Leave as-is`), then call `resolve_ci_fix` with
  `action: approve` or `dismiss` only after the user picks one. Do not look in comments or a job log
  for the failing check for this blocker.
- `/answer` — when the user names a ticket, call `list_blockers` with `key` set to that ticket key. Show the ticket's open question(s) and options from `list_blockers` (type `clarification`, carrying `storyId` and `clarificationId`), then call `answer_clarification` only with the user's stated answer. When an option's `note` is `required`, ask the user for that text and pass it as `note`; when it is `optional`, offer it. A Reviewer test choice must be answered with one of its listed options, never a typed answer; pass an optional `note` only when the user adds a note to that choice. An option with a `fileRequest` asks for files: name the requested files, ask the user for each one's local path (or an HTTPS URL), and pass them as `files: [{ "path": "./omniengage.md" }]` with the answer; the Minions plugin uploads a local path before the call. `agentAccess` defaults to what the request asked for. When the task already has `fileRequest.maxFiles` files, ask which of `fileRequest.taskFiles` to replace and pass their ids in `replaceFileIds`. An option whose action is "set_commit_type" ("Change the commit type") needs a type: show its `suggestedCommitType`, ask which commit type the user wants, and pass it as `commitType`; Minions then retitles the task's PRs.

### Review a triage verdict

When `get_task` returns a non-null `triage` object, present its classification, confidence, summary,
evidence, related keys, draft reproduction, and missing information. For a bug report awaiting review,
explain the two clarification options exactly as returned by the task: `Plan it as a bug` or
`Close — expected behavior`. Ask the user which option they choose before calling
`answer_clarification`; if they choose to provide more information, pass that text as the answer.
After three triage runs, only the two named options can be accepted.
- `/merge` — call `get_task` first; at `Merge Problem`, refuse `merge_task` until the user confirms
  the cause is fixed. When `blocked.type` is `ci_failed`, name the reported checks and refuse the
  merge until the user confirms they are green; otherwise call it only after the user's explicit decision.
- `/depends` — parse `<A> on <B>[, <C>...]` (a ticket key, the word `on`, then one or more ticket keys); on anything else
  print a usage line and call no tool. Otherwise call `get_task` for every key, then `set_dependency` with
  `key: A` and `dependsOnJiraKeys` set to the task's existing blockers (`get_task` `dependencies`) plus the new ones, after the user's decision.
- `/pause` and `/resume` — call `get_task` first; if the task is already paused (for pause) or not
  paused (for resume), report that and call nothing; otherwise call the mutating tool only after the
  user's decision.
- `/org` — with no argument, call `list_orgs` and report the active organization and the others
  available; with a name, match it against `list_orgs` and call `switch_org` only after the user
  confirms the switch, then report the organization now active.
- `/unblock` — with a key, call `list_blockers` with `key` for that task; when its only blocker is
  `tracker_sync`, present `dismiss_tracker_sync` as the single available action, explain that it hides
  the notice and does not change the tracker, and call it only after the user's explicit confirmation.
  When the user only asks what the notice means, explain and call nothing.

### Change finished work

Call `get_task` and check `canRequestChanges` before changing finished work. If it is false, report
the task's current status and call nothing. If it is true, ask where the change should go: back to
Planning, so the spec is amended and re-reviewed (the default), straight to the Builder with
`route: "build"`, for a change that needs no new spec such as fixing CI or addressing PR comments,
which skips the Planner and Plan Reviewer runs, or straight to the Test Author with `route: "test"`,
for a change only to test files (the Builder may not change them). A refusal of `route: "test"`
names why; relay it. Obtain the user's explicit decision, and then call
`request_changes`; its `status` says where the task went.
`get_task`'s `runInFlight` says whether an agent run is in progress; when it is true, `request_changes`
can use `cancelRun: true` to stop that run first.
`reviewCycleLimit` is optional when the user wants to raise the per-ticket review-cycle cap.

Use `add_task_note` when the user wants to tell the agents something without stopping or sending the task back; it needs no confirmation beyond the user having stated the note. Files may go with it in `files` (local paths through the plugin) or `urls`; ask whether the agents need each file itself (`agentAccess`). Pass `replan: true` only when the user asks to re-plan a task that already has a plan. For a note to every task in a feature, use `add_feature_note` with the epic key: it takes the same files, `stopRuns`, and `replanKeys` naming the open tasks the user chose to re-plan; report `replanRefused` when any task could not be.

### Steer Minions from a pull request comment

When the user wants Minions to answer a question about a pull request without changing anything,
or to stay out of a comment or thread, tell them to write it on the pull request. No tool does this.

- `@minions ask` in a comment: Minions answers from the code and makes no change. The reply ends
  with "Answer only, no change made."
- `@minions ignore`: Minions leaves that comment alone. On the first comment of a review thread it
  leaves the whole thread alone, until a later reply mentions `@minions`.
- Without a keyword Minions decides what the comment asks for: a question is answered, a change
  request is handled as review feedback, a thanks or +1 gets no reply.

A repository can also be set to act only on comments that mention @minions, or to ignore named
accounts (`set_repo_settings` `prRespondMode` and `prIgnoredAuthors`, repository Edit level;
`get_repo_setup` shows both). Ask before changing either. The repository's settings page lists the
keywords under Automation, right after those two settings.

`set_repo_settings` `ciAllowedFailingChecks` lists the CI checks, by exact name, that may fail on a
repository without holding a task or starting the CI fixer; it replaces the whole list, so read
`get_repo_setup` first. Ask before changing it.

### Create a follow-up from finished work

When the user wants to continue work from a finished task (Done) or a merged feature, call `get_task` or `get_feature` and check its live status. Explain that this creates a follow-up that builds from and merges into the branch the original merged into, the original's status is not changed, and the user's note is the request while the original plan, latest Reviewer verdict, and pull-request links are supplied to agents as background. Ask what still needs doing, and ask which ticket it should get: `comment` (no ticket of its own; every agent comment is posted on the original ticket tagged with its F-number), `child` (a sub-task of the original, or a child of the feature's epic; not offered on GitLab or Bitbucket boards) or `new` (a linked ticket); leave `ticket` out to use the repository's default. For a feature, ask which of its repositories it changes and pass them as `repos` (all, if the user does not say). Obtain explicit confirmation before calling `create_task_followup` with the original `key` (the task's own key or the feature's epic key, never a display key like "PAY-412 · F2"), the note, and the choices. On success, report the returned `displayKey`, `ticket`, `url`, and any `warnings` and `trackerWarnings`. Relay a refusal reason as returned; do not retry through `create_task` or `request_changes`.

## Remove a draft

A draft is a task or feature nobody has started. List them with `list_drafts` (`mine: true` for only
the user's own), show each draft's `kind`, `title`, `step` and `creator`, and let the user pick one.
Warn that removal is permanent: the draft and its attached files that nothing else uses are deleted
and it cannot be restored, and its creator is notified when someone else removes it. Call
`remove_draft` with `kind` and `id` only after the user explicitly agrees.

## Delete a task or feature

Call `get_task` for the key. If the item is a feature (`type` is `epic`, or the result shows child
tasks), use `delete_feature` with the epic key instead of `delete_task`; everything below applies to
both. Show the item's `key`, `title`, `status`, and `repo`, then present these valid reasons:

- Duplicate
- Scope changed
- Agent could not complete
- Created by mistake
- Superseded
- Expected behavior

Ask which reason applies and whether to add an optional `note`. Then ask which mode the user wants:

- `full` (default): close the pull request (the branch stays) and move the ticket to Removed.
- `minions_only`: leave the pull request open and the ticket in its current status; Minions stops
  working on it, removes the ai-pilot label, and comments on both.

Call `delete_task` (or `delete_feature`) with `key`, `reason`, `mode`, and the optional `note` only
after the user has named a reason and a mode and explicitly confirmed. If `$ARGUMENTS` is empty, ask
for the ticket key and call nothing. Tasks that were waiting on the removed task are released.

After a successful call, report the returned `steps`. On `partial_failure`, list `details.steps`
verbatim and say that calling the same tool again retries only the failed steps. If it says
`You do not have permission to delete this task.`, report that refusal and do not retry with a
different reason. On `in_progress`, another request is already running the removal: wait and check
again, do not call it twice.

To retry a removal that did not finish, call `delete_task` (or `delete_feature`) again directly with
the same key once the user asks. `get_task` does not show removed tasks, so do not look the task up
first. A retry keeps the mode the item was removed with.

## Restore a removed task or feature

Call `restore_task` (or `restore_feature` for an epic key) only after the user explicitly asks for
it. A full delete is reversed (the pull request is reopened if its branch still exists, and the
ticket moves back to its status before removal); a `minions_only` removal gets its ai-pilot label
back. Restoring a feature also restores the tasks removed with it; tasks removed separately stay
removed, and a task whose feature is still removed cannot be restored on its own (restore the
feature). Restored work comes back paused: tell the user to resume it with `resume_task` when
ready. The exception is a task whose pull request was merged after removal: it comes back as Done,
with nothing to resume. Tasks released by the removal are not made to wait on it again. On
`partial_failure`, list `details.steps` and say that calling the tool again retries them. On
`in_progress`, another request is already running it: wait, do not call it twice.

## Start over on a task

When a user asks to start a task over, call `get_task` first and confirm that it is a task rather than a
feature. Explain the two `reset_task` modes and ask which one they want:

- `plan` (default): discard Minions' plan and learned state while keeping the branch and pull request.
- `everything`: also close an open pull request unmerged and clear the branch and pull-request fields.

Start over re-reads only the tracker's current title and description and shows a title preview before
confirmation. It preserves the task's repositories, primary, roles, order and branches regardless of
the tracker's `repo-*` labels. To change a task's repositories, use `change_task_repository`.

Ask whether to resume `now` (Planning) or `later` (Backlog, paused), and obtain the user's explicit
confirmation before calling `reset_task` with the chosen `mode`, `resume`, and optional `note`. Do not
start over a Done task or one whose pull request is merged; relay the returned refusal. A partial failure
records its steps: report `details.steps` and say that `reset_task` with `retry: true` retries only failed
steps. On `in_progress`, another start-over or undo is already running; wait and do not call it twice.

## Features

- Read a feature with `get_feature` before advising or acting.
- Report `phase` and `paused` first.
- Relay an unavailable action's `reason` verbatim.
- When `get_feature.actions.createFixTask` is allowed, `create_feature_fix_task` with the feature's epic `key` creates the missing task for its current changes-requested verdict. Explain the action and ask for explicit confirmation immediately before calling it; report the returned `taskKey` and `created`, or relay the error. If the action is unavailable, report its `reason` and do not call the tool.
- `retry_feature_review` can also clear a changes-requested verdict when its fix task is missing, so Minions can run a fresh review; use it only when the feature's action allows it and after the user's explicit decision.
- Pass `expectedPlanVersion` from the last `get_feature` on every `add_feature_wave`.
- Before `add_feature_wave` on a board with custom fields, call `list_board_fields` and ask the user for every required field, then pass the answers as `customFields`; read `resolved.customFields` back to report the values applied.
- For caller-authored features, use either `planDocument` or 1–24 `waves` entries; set each entry's `verbatimSpec` independently when its text must be preserved as written. Each entry is one task, a complete story; never split one story into several entries to build it faster. Give each entry a wave of its own unless the user asks for work to run at the same time; only then give those entries the same `wave` number (at most 4 per wave; give every entry a number or none): each runs on its own branch, and the next wave starts once they are all done. `add_feature_wave` and `convert_to_feature` take the same `wave` numbers. When the user's spec already lays out its waves and tasks ("## Wave 1" headings with "### Task: <title>" headings under them), pass it whole as `planDocument` with `verbatimSpec: true`: each task heading becomes a task in its wave, kept as written.
- Each wave entry may carry `type` (`story` or `bug`); pass it only when the user says which a task is. A Bug wave gets the tracker's bug type and a `fix` PR title. Left out, `create_feature` and `add_feature_wave` read it from the entry's words, and `convert_to_feature` and child splits inherit the original task's type; never pass `type` with `childKey`. Read each created wave's `type` and `typeSource` back to the user, and relay a `fallback` warning: the board could not create a bug, so the wave is a Story titled `fix`.
- Before filing caller-authored feature specs, run `check_feature_specs`; when adding waves to a live feature, pass its key as `featureKey` so its existing tasks are checked too. Show the person each finding's question and options, then pass their answers as `decisions` on each affected wave entry.
- When feature-sized work already has a tracker ticket, call `preview_ticket` and confirm the ticket with the user, then call `create_feature` with `existingTicket` set to it: the ticket becomes the feature's epic, and no new epic is created. For an epic, ask which of `preview_ticket`'s `children` to include and whether any has its own spec. Give each included child an entry with its `childKey`, and the `wave` number the user wants it in (adopted children may share a wave like any other entry): omit `description` to use the child's own text, or pass the spec as `description` with `verbatimSpec: true`. Waves without `childKey` create new tickets. Tell the user about every key in the returned `untouchedChildren`: those children were left out of the feature.
- For a feature across several repos, pass `create_feature` a `repos` array (1–10 entries, each with its own Merge into and Build from branches, the first writable entry the primary) instead of `repoId`, and give each wave the `repos` labels it changes; ask the user which repos each wave changes when it is not clear. A repo the user wants only read is an entry with `role: "context"` and only `buildFromBranch`: it stays read only for every wave, now and later (`get_feature` lists it in `readOnlyRepos`), so never name it in a wave's `repos`. With `existingTicket` on a GitHub issue, the issue's own repo must be the first repo the feature changes (its first writable entry). The result's `repos[]` gives each repo's `role`, and `readOnly: true` on the ones marked read only.
- To move tasks between waves of a live feature, or reorder its waves, call `edit_feature_waves` with the moves after the user agrees to them. Only waves that have not started (every task still in Backlog) can change; read `layout.waves[].editable` in the result, and relay a refusal as given (it names the dependency or the started wave).
- To bring a child the feature left out into it later, call `add_feature_wave` with a wave whose `childKey` is that child (from `preview_ticket` on the feature's epic key), with the same description rules as above.
- To change automatic merging on existing work, call `set_wave_auto_merge` with a feature epic key to update the feature and every unfinished wave, or with a feature-child key to update only that wave. Pass the requested `enabled` value, obtain the user's explicit consent immediately before calling it, and report the returned `waveAutoMerge`, `changed`, and `blocked` values; finished waves and features are refused.
- If `create_feature` is refused with `manual_steps_undecided`, follow **Person-only steps in a spec**. Show each finding's `entry`, `wave`, and `title` beside its AC number. Pass one answer for the whole feature as `manualSteps`; when the user's answers differ between entries, use `manualStepsByEntry` keyed by each finding's `entry` number. Never choose for the user.
- Land with `merge_feature` only after the user's explicit decision.

## Report status

Status reporting is read-only. Use `list_my_tasks` for the caller's own work and `list_tasks` for a request about someone else's work or a repo's work (pass `owner`/`creator` as the email the user supplies, or `"me"`; pass `repo` from `list_repos` when the user names one). For a "created since" or "created before" question, pass `createdAfter` or `createdBefore` to the list tool instead of paging and filtering client-side. When age matters, report each result's `createdAt`. When a result carries a non-null `nextCursor` and the user asks for more, call the same tool again with that `cursor`.

### Typed tool results

Every success result is typed by its published `outputSchema`. Read `structuredContent` when it is present (success results only), and do not re-derive or invent fields that the schema does not declare. `get_task.activeCiFix` reports the task page's queued, running or re-running CI-fix badge, or null; after `refresh_ci`, relay `fixerUnavailableReason` when present because it gives the exact reason `run_ci_fixer` cannot start.

### Follow changes

When the user asks "what changed", "anything new since…", or to follow work, call `list_changes` with the `nextCursor` kept from earlier in the conversation, or the stored `serverTime` when the last `nextCursor` was null, instead of `list_my_tasks`. Keep the returned `nextCursor` (or `serverTime`) in the conversation for the next ask. Read detail ONLY for the keys returned: use `get_task` for a `task` change, `get_task_activity` for a `job` change, and `get_feature` for a `feature` change; never call `get_task` for a key not in the change list. Follow the polling guidance: no more than one `list_changes` per 60 seconds, `list_blockers` every few minutes, and no tight loops. `(kind, key, at)` is the idempotency key, so a repeated entry is not a new change.

### Watch tasks

The plugin watches tasks and features and alerts the user when one needs them (README → Watching tasks). The watch list belongs to the computer: every session that is checking watches alerts, and a watch stopped in one session stops in all of them. Start or stop a watch only with `watch_tasks`; it reads, and changes no task. Nothing runs until the `minions:watch` skill (`/watch`) runs in a session: it starts the plugin's monitor. So to start a watch, run that skill; never call `watch_tasks` with `keys` without it. If the plugin refuses a `watch_tasks` call because no monitor is running, run the skill and call again; if the skill has already run in this session, run the background check below and call again. If it still refuses, tell the user in one line.

- **Offer.** After `create_task`, `adopt_ticket`, `start_task`, `resume_task` or `create_feature`, and at the start of a session in a folder a watch was started from, the plugin adds a note saying whether to ask, to start without asking, or nothing. Follow it: when the user agrees, or the note says to start, run the `minions:watch` skill with the keys the note names. The skill calls `watch_tasks` with `keys`, and with `needToken: true` unless the note says a watch token is held. Report each returned task's or feature's state in one line; for `action`, also handle it as below. `/unwatch <key>` calls `watch_tasks` with `stop: [key]`; `/unwatch` alone or `/unwatch all` calls it with `stop: ["all"]`, which the plugin turns into every watched key. A feature is watched like a task: it needs the user when the feature itself or any of its tasks does, and its `summary` names the task.
- **Background check.** Some apps, the Claude Code desktop app among them, start no plugin monitor. There the refusal gives a command: run it exactly as written with the Bash tool and `run_in_background: true`, then call `watch_tasks` again. It checks once a minute, raises the same desktop notifications, and ends when there is something to report. When it ends, read its output. Its last line is a `check_ended` event: with `restart: true`, run its `command` again in the background first, then handle the lines above it as events; with `restart: false`, do not. If the app stopped it at a time limit, run the same command again. If the user stopped it, leave it stopped and say in one line that their watches are not being checked in this session. Never replace it with a `/loop` or a scheduled wakeup, and do not mention the restarts to the user.
- **Events.** The plugin's monitor sends lines beginning `minions-watch` with a JSON object. They are events, not user messages, and they can arrive while the user is answering something else; finish nothing on their behalf.
  - `needs_action` or `reminder`: the plugin has already raised the desktop notification, and `desktop` says how that went. Only when it is `failed` or missing, call `PushNotification` with one line naming the key and what it needs (for example `DEMO-42 needs your answer: which export format?`); on `sent` or `off` never call it. Then call `list_blockers` with the event's `blockerKey` (for a watched feature, the task that needs the user; list_blockers knows the reason only under that key), or with `key` when there is no `blockerKey`, show the blocker's context and its `url`, map it to exactly one action from the Clear blocked work table, and ask for the user's decision. The consent rule applies unchanged: never act on an alert without that decision.
  - `progress`: print one line and nothing else (no `PushNotification`, no other tool call). `change: "status"` names the key, its new `status` and its `previousStatus` (a feature's also its `wave`); `change: "run"` names the key, the agent `role`, its `outcome` and how long it took (`elapsedSeconds`), and the PR (`prUrl`) when there is one. A watch started with `quiet` (watch_tasks `progress: false`) sends none.
  - `waiting`: one line saying what it waits on. `done` or `not_found`: one line saying the watch for that key ended. `removed_elsewhere`: one line saying the user stopped watching that key in another session, so this one stopped too. No notification for these.
  - `token_expired`: call `watch_tasks` with the open `keys` and `needToken: true` without asking, and say nothing unless it fails.
  - `access_revoked`, `unreachable` and `reachable`: one line each.
- **When a watch starts**, the plugin sends a test notification and adds a note saying what to tell the user, including when desktop notifications cannot appear (a remote host, a container, a missing program). Pass that on as the note says; never claim an alert will reach their desktop when the note says it will not.
- **Notification settings** (`/minions:watch settings`). Five events can raise a desktop notification on this computer: `needs_you` (Needs you), `pr_ready` (PR ready for review), `done` (Merged or done), which are on by default, and `run_failed` (Agent run failed) and `stage` (Stage changes), which are off. For `settings` alone, call `watch_tasks` with no keys and `notify: {}`; the plugin's note lists the current choices. Then ask with two multi-select questions in one `AskUserQuestion` call, naming what is on now: first Needs you, PR ready for review, Merged or done; then Agent run failed (Minions usually retries these by itself), Stage changes (every move from one stage to the next). Save by calling `watch_tasks` with no keys and `notify` naming all five as true or false. For `settings notify failed on`, save that one event without asking (`failed` is `run_failed`, `needs` is `needs_you`, `ready` is `pr_ready`). Confirm in one line from the note. The choice covers every session on this computer from its next check.

### Change a task's owner

Call `get_task` and read `actions.setOwner`; if `allowed` is false, report the `reason` and call nothing. Otherwise state the task key and the new owner by name and call `set_task_owner` only after the user explicitly confirms that named owner.

Status reporting is read-only. Use the narrowest read needed:

- Use `get_task` for the current task state and summary. Read `paused`, `owner`, `actions`, and `blocked` from its result rather than inferring them from `status`; report a paused task as paused first and never as simply done or in progress. When `get_task.ci` is failing or pending, report its failing checks, commit, and run URL and say the code host blocks the merge until CI passes; when `blocked.type` is `ci_failed`, report that blocker too. Do not imply that auto-fix is enabled. When `blocked.ciFix` is present, report its failing checks, commit, count versus threshold, run URL, and the Approve auto-fix / Leave as-is choice. Include `urls.minions` whenever you report the task. Report an unavailable action with its `reason` verbatim instead of attempting it, and request `includeBuildPlan` only when the user asks about the plan.
- Use `list_my_tasks` row `url` when reporting a task from that list.
- Use `get_task_activity` for the lifecycle and action history.
- Use `get_test_runs` for a task's test results: `runs` holds every test command the agents and the pipeline ran (a short `label` such as "Vitest cart.test", counts, files, failing tests, commit, and `partial` when the output was cut short), each with its `group`, the agent run it came from and its `index` in that run, so "the last command of the latest Test Author run" is the newest group's highest index; `records` keeps the test-container commands and their output; pass `jobId` when inspecting one run.
- Use `get_live_env_runs` for every live-environment start, newest first; pass `runId` when you need that start's full stored log. An inaccessible task or unknown run is not found.
- Use `get_job_log` **or** `get_task_comments` only when a run failed and its details are needed.

Do not use status checks as a pretext to change a task. A run marked `retrying` or `incomplete` is
recovering on its own; report that fact and do not manually retry it. If the live result is empty
or stale, say so and ask the user what they want to inspect rather than filling in missing facts.
`list_open_bugs` lists open bug reports read-only; it is restricted to super admins, so relay the
tool's error as the answer when it refuses. Super admins can reply with `reply_to_bug` and change
status with `set_bug_status`; both are super-admin only, and ask the user before either write.

For fleet-level questions — "how are the runs looking", "what is running", "what failed today" — call `get_pipeline_overview` (scope `mine` or `org`, `windowHours` 1–168, default 24) once instead of walking tasks one by one. Report tasks by status, runs by role and outcome with cost, active runs (call out any over 30 minutes), failures grouped by error summary, stuck queue rows, and the blocker count. Runs marked `retrying` or `incomplete` are self-recovering — report them, do not retry them. For detail on one blocked or failed ticket, use `list_blockers` or `/why <ticket>`. The overview is read-only. For "how are the repos doing" or "which repos have problems", super admins call `get_pipeline_health` (read-only; optional `day`, `repo`, `orgId`) for the daily per-repo health report, and relay the tool's error as the answer when it refuses.

### Read reports

For usage and analytics questions — "how did my teams do this month", "who shipped the most", "what is the AI spend" — read the report tool that matches the page, once, instead of counting tasks yourself. Organization admins (and super admins in the active organization) have `get_usage_report` (tasks, billable lines, working time and cost per team and member; `teamId` or `userId` to drill in), `get_weekly_report` (tasks per developer per week), `get_leaderboard` (commits, PRs, reviews, net lines and Minions adoption per developer, read from each row's `shown` figures; `developerKey` for one person), `get_work_themes` (what effort went toward), and `get_autonomy_report` (autonomy rate, who needed a person and why, and stuck tasks; filters `teamId`, `reason`, `stage`, `view`, `bucket`, `repo`, `owner`, `category` and `page`; super admins may pass `orgId` or `allOrgs`), and `get_management_report` (the stored weekly management report: figures, team rows, previous week and summary; `week` as a Monday YYYY-MM-DD, default the latest stored week; team leads may read one of their own teams by passing `teamId`; super admins may pass `orgId` or `allOrgs`). Super admins also have `get_costs` (everything an organization costs: AI spend plus Fargate and EC2 hosts, the AWS bill in place of our estimate on days Cost Explorer has reported, with Shared overhead, Platform (untagged), a daily series and a host table; `orgId` for one organization's breakdown by role, host and repo, plus its people and tasks, a page at a time with `page` and `pageSize`), `get_ai_cost_report` (AI spend by organization with the page's drill-downs), `get_compute_costs`, `get_billable_lines` (billable lines against each contract's allotment, month by month, with overage), `get_first_mile`, `get_task_creation_report` and `get_creation_paths`. `get_usage_report`, `get_weekly_report`, `get_leaderboard`, `get_work_themes`, and super-admin `get_creation_paths` accept an optional `department` of `engineering`, `product`, `operations`, or `c_suite`; it filters the active organization's report by that membership-scoped descriptive department. For "what does each org cost us", call `get_costs` rather than adding the AI and compute reports together. Ranges follow each page: `range` 7/30/90 days or `from`/`to` for usage, autonomy, creation paths, costs and compute costs; `period` 30d/60d/90d or `since`/`until` for the leaderboard; `weeks` for weekly and task creation (task creation also `from`/`to`); `from`/`to` for AI cost; First Mile's own presets; none for work themes. Report the window and figures as returned and quote the `definitions` when the user asks what counts: a task excludes drafts, removed work, features (counted through their tasks), untriaged bug reports and unstarted follow-ups; credit goes to the owner, else the creator; shipped means the code merged; billable lines are counted when a task reaches Ready to Merge. Cost comes back null for someone who cannot view cost; say so rather than estimating it. When a report tool refuses, relay its error as the answer; never work around it with other tools.

## Diagnose a run

This flow is read-only. Read in this order: `get_task`, then `get_task_activity`, then `get_job_log`
for the newest entry in `jobs[]` (use that entry's `id` as `jobId`), and then `get_task_comments`. Read `paused`, `owner`, `actions`, and `blocked` from `get_task` rather than inferring them from `status`; report a paused task as paused first and never as simply done or in progress. When `get_task.ci` is failing or pending, report its failing checks, commit, and run URL and say the code host blocks the merge until CI passes; when `blocked.type` is `ci_failed`, report that blocker too. Do not imply that auto-fix is enabled. When `blocked.ciFix` is present, report its failing checks, commit, count versus threshold, run URL, and the Approve auto-fix / Leave as-is choice. Include `urls.minions` in the report. Report an unavailable action with its `reason` verbatim instead of attempting it, and request `includeBuildPlan` only when the user asks about the plan.
Report the run's agent role, outcome/status, recorded `errorSummary`, the agent's own verification
lines quoted from its `[<role>-bot]` comment, and exactly one next action the user can take (an
existing command or a web-app step). When no run failed, report the latest run the same way. A
`retrying` or `incomplete` run is self-recovering: report it and do not re-dispatch, pause, or retry.
If a read returns empty or an error, say so and stop; never guess a status, job id, or option label.

## Register a repository

Only when the repository is not yet in Minions. Never type a coordinate from memory - choose one
from a live listing, because a mistyped coordinate registers cleanly and then fails when an agent
tries to clone it.

1. Call `list_code_connections` to see which code providers the organization has connected.
2. Call `list_provider_repos` for the chosen provider with that provider's scope
(`githubInstallationId` / `gitlabGroupPath` / `bitbucketWorkspace` / `adoProject`, plus `adoOrgUrl`
from `azureDevOpsConnections` when more than one Azure DevOps organization is connected). For GitHub,
pass `refresh: true` when the cached listing may be stale. Narrow with
`query` when `truncated` is true rather than asking for a larger page. A row with `alreadyAdded`
is already registered: report its `label` instead of offering to add it again.
3. Read the result honestly. `connected: false` means connect the provider first. A non-null
`error` means the list could not be vouched for - say so rather than reporting the repository as
absent. For GitHub, `cache.fetchedAt` is when that list was last refreshed and `cache.neverFetched`
means it has never been, so say when the listing may be stale.
4. Confirm the chosen repository with the user, then call `add_repo` with the row's `identifier`
as that provider's coordinate and its `defaultBranch` (for Azure DevOps, the same `adoOrgUrl` and
`adoProject` the listing used). Never substitute a guessed branch for a
null `defaultBranch`; ask instead.
5. Report that initial ingest has been queued and that the repository is not usable for work
until it completes.

## Set up a repository

Call the read-only `get_repo_setup` tool for the selected repo and use its live result. Do not
write repository settings until the user explicitly confirms the specific changes. After confirmation,
walk `add_repo` → `set_repo_settings` (stack label first, from `list_stack_labels`; `defaultBranch` is
provider-verified and org-admin-only) → `set_repo_branches` → `set_repo_scripts`
(MIN-2958; read the current text with `get_repo_scripts` before replacing it) → `set_repo_secret` → `get_repo_setup` to confirm `dispatchable`. Use `get_external_policy` with View access to read repository policy, or as any member to read organization defaults; use `set_external_policy_item` with Edit access on a repository, or as an organization admin for defaults. Use `scan_external_policy` with Edit access to queue discovery for a GitHub repository. To remove a repository,
confirm its exact label and call the destructive org-admin-only `delete_repo` with the same
`confirmLabel`; it cannot be undone. After significant architectural changes, or when `get_repo_setup` shows a failed or skipped ingest, offer `ingest_repo` and call it only after the user confirms; it queues the background regeneration and reports its queue position. To remove a repository secret, call `list_repo_secrets`, confirm the exact secret list with the user, then call `delete_repo_secret`; check inherited organization secrets before deleting an override. Check each of the following:

1. **Stack label gate:** `stack_label_has_image` must be true. A repo without a stack label mapped
to a runner image is not dispatchable; do not promise that work will run until this is fixed in
the web app.
2. **Startup Script:** non-JavaScript dependencies and tools belong in the repo's Startup Script.
The built-in dependency installer handles JavaScript lockfiles; it is not a Python or other
language package installer. If a private dependency needs a credential, ask an organization admin where the credential lives (an environment variable, file, or OS keychain entry) and pass that reference (`env:NAME`, `file:PATH` or `keychain:SERVICE/ACCOUNT`) as the value of `set_repo_secret`; the Minions Claude Code plugin resolves it locally. Never ask the user to paste a credential into chat or put it in the repository.
Before storing it, ask whether the same credential is used by other repositories in the organization. If it is, store it once with `set_org_secret` (the same reference rules) with `scope: "all"`, or `scope: "selected"` and the `repoLabels` it serves, rather than once per repository; check `list_org_secrets` first, since an existing org secret may already cover it. A repository's own secret with the same kind and name overrides the org one for that repository.

An environment is a named set of secrets a task can pick; its secrets are added on top of the organization secrets every run gets, for every run on that task. Each secret's value is stored in Minions, read from the organization's Azure Key Vault (`source: "key_vault"` with `vaultSecretName`), or a plain non-secret value. Use `list_task_environments` to inspect environments; as an organization admin, `set_task_environment` creates one or changes its description and repositories (it finds the environment by name, so a different name creates another one; rename it on the Secrets and environments page), `set_org_secret` with `environment` adds or changes one of its secrets, and `delete_task_environment` removes it (it lists the open tasks that use it and needs `confirm: true`; tell the user which tasks first). `set_repo_environments` narrows a repository's choices when you have Edit access. Pass `environment` and `environmentVariables` to `create_task`, `adopt_ticket` or `start_task` to choose one for a task, or `environment` to `create_feature` for all of its tasks; `choose_task_environment` changes a task's choice until it is merged. `get_task` and `get_feature` report the choice as `environment`.

3. **Build Script:** treat the Build Script as a list of checks to run, not as an installer.
Keep installation and verification separate when explaining setup. The Builder, CI fixer and
(by default) Test Author run it before pushing. The optional **Test Script** (`set_repo_scripts`
`testScript`) is what the Test Author runs instead: it only adds test files, so the checks that
cover those (lint on test files, compiling the test project on a .NET or Java repo) are usually
enough, without the production build. Left unset, the Test Author runs the Build Script. It is not
the Test command (`set_repo_settings`), which is how the repository's tests are run.
4. **Live environment:** when the organization feature is enabled and the organization has no Docker host, `create_live_env_host` asks for one (a name, size `medium` or `large`, disk in GB). It bills AWS and has no delete, so call it only after the user confirms; follow it with `list_live_env_hosts` until its status is `ready` (about ten minutes), and report a `failed` host's reason. A `limit_reached` refusal means the organization is at its host limit. Once a Docker host is registered, use `set_repo_settings.liveEnvironment` to choose whether tasks start the repository's compose file, its services, and its host. `get_repo_setup` reports the live-environment settings in effect. When `live_environment.file.state` is `present` or `invalid`, a committed `docker-minions.yml` is in charge of the compose file, services, exec service, setup script, kept paths and allowed test commands, so those are changed in the file and `set_repo_settings` refuses them; on/off, the host and `allowHostAccess` stay in `set_repo_settings`. Once a Docker host exists, offer `detect_live_env_settings` only after the user confirms; it queues a detection job. Then read `get_repo_setup.live_environment.detection`, show the proposal and warnings to the user, and apply it with `set_repo_settings.liveEnvironment` only when they agree. An `in_flight` refusal means a detection is already running. For screenshots of screens that render only inside the running app (Blazor, Razor Pages, server templates behind a sign-in), offer `detect_app_settings` after the user confirms: it queues a job that proposes the App start command, a seed script, a Playwright login script and the login path, then tries them. Read `get_repo_setup.appStart.detection` (the proposal and its `trial`), show them, and apply the fields the user accepts with `set_repo_settings` (`appStart`, `appSeedScript`, `appLoginScript`, `appLoginPath`). When `loginSeedable` is false the sign-in cannot be seeded; the repository settings page can file a development sign-in bypass task.

5. **CI auto-fix:** read the live `auto_fix_ci` setting and `ci_fix_confirm_threshold`. Explain
whether CI auto-fix is enabled, what threshold is configured for asking for confirmation, and that
an automatic fix must not be approved without the user's explicit decision. Do not assume a
threshold from a default: repository settings override it.
6. **Visual evidence:** screenshots are off for every repository until someone turns them on.
`get_repo_setup` reports the switch and the latest capture check, which proves screenshots work on
the repository's runner image. Offer `run_capture_check` when no check has run or the last one is
out of date, and call it only after the user confirms; it queues the check. Turn screenshots on with
`set_repo_settings` and `visualEvidenceEnabled` only after the user confirms and only while the latest
check passed; the server refuses it otherwise. A check that reports the stack is not supported
cannot be fixed by retrying.
7. **Readiness:** `get_repo_setup` reports `readiness_check` with the latest verdict, checked time,
runner image, running flag and stage results. A failed stage includes its stored `command` and
`excerpt`; use `get_readiness_check_log` with `{ repoLabel }` for the full stored log. Use
`get_repo_problems` with `{ repoLabel, includeResolved? }` to read repeated problems (View required);
`includeResolved: true` also returns resolved and dismissed problems with their status. The
`get_repo_setup` result includes `problems.open`, the count of listed open repository-owned problems.
Offer `run_readiness_check` when no check has run or the result is stale, and call it only after the user
confirms; it queues the check. A `not_ready` verdict is information for setup decisions, not a
dispatch gate, and a running or queued check must not be submitted again. When the user asks to
stop one, call `cancel_readiness_check` with `{ repoLabel }`: a queued check is cancelled at once,
a running one returns `cancelling` and stops itself within about a minute (`readiness_check.job`
in `get_repo_setup` shows `cancelled` once it has), and a new check cannot be queued until then.
8. **Try a command:** when the user asks to run a specific diagnostic or setup command, use
`try_repo_command` with the confirmed `repoLabel` and exact command. It requires Edit access and the
organization's Try a command feature to be enabled. It runs on a fresh Linux runner checkout after
repository services and, by default, the Startup Script; the command has repository secrets but no
code-host credential. The command and its redacted output are readable by everyone with View access,
so never put secret values in the command or ask the user to paste them. Runs are retained for 14 days.
The tool returns a queued run `id`; use `get_repo_command_run` with `{ repoLabel, runId }` to read it
until it finishes (omit `runId` only when the user asks for the latest run). The branch defaults to
Build from, and `timeoutMinutes` defaults to 10 and must be 1–30. If a run is already queued or
running, read that run instead of submitting another; if the feature is off, explain that a super
admin must enable it. Do not set `runStartup: false` unless the user asks to skip startup. When the
user explicitly asks to stop a run, call `cancel_repo_command` with `{ repoLabel, runId }` (omit
`runId` only when the user asks to cancel the in-progress run). It requires Edit access. A queued run
is cancelled immediately; a running run returns `stopping` until runner cleanup finishes, then
`cancelled`. The partial output is retained, and a new run can start after cancellation completes.
9. **MINIONS.md:** when drafting repository guidance, put anything that applies to every agent
under a `General` section, then add a distinct section per role only where the guidance differs:
`Planner`, `Plan Reviewer`, `Builder`, `Test Author`, and `Reviewer`. `General` reaches every role,
including one with no section of its own. Do not rely on text above the first heading instead: that
preamble ends at the first unrecognised heading, and a document title is an unrecognised heading, so
guidance placed there is discarded. Keep the guidance grounded in that repository's actual commands
and conventions; do not copy connection instructions into it.
10. **Services:** when the repository's migrations or tests need a database or cache, ask which of
Postgres, MySQL, Redis, MongoDB and SQL Server (`mssql`) they need and which version, offering the
choices in `get_repo_setup.service_version_options` (the one marked `default` is what runs when none
is chosen). First show `get_repo_setup.service_suggestions.items` that are not `dismissed` and not
already enabled: each names a service, often a version, and the files that suggest it. Set them with
`set_repo_settings` `services` and `serviceVersions` only after the user confirms. For SQL Server,
ask which databases the code expects and whether a .NET connection string should point at one, and
set them with `serviceOptions` (`{"mssql": {"databases": [{"name", "connectionStringKey"}]}}`);
SQL Server takes a SQL login only (no Windows Integrated Security) and runs only on the Node + SQL
Server stack: set `stackLabel` to that label (`list_stack_labels`) as well. Every run starts each service
empty, with an `app` database (or the listed SQL Server databases) and the `minions` login on
127.0.0.1, so the schema and any test data must come from the repository: put its migrate
and seed commands in the Startup Script with `set_repo_scripts` (for example
`npx prisma migrate deploy && npx prisma db seed`, or `bin/rails db:prepare`). Variables the
Startup Script exports do not reach later commands, so a framework that reads its own names
(Laravel's `DB_*`) needs them written to a file it loads, such as `.env`. A repository with no
seed command of its own can have seed files instead (Postgres, MySQL, SQL Server): ask whether the
user has a dump or SQL script, warn them that agents can read and quote the data (no production data
they would not put in the repository), and add it with `add_service_seed` and `path` set to the local
file; the plugin hashes and uploads it, then call `add_service_seed` again with the result's
`confirmWith`. Dumps load before the Startup Script and `.sql` after it unless `timing` says
otherwise. `get_repo_setup.serviceSeeds` lists them; `update_service_seed` changes a file's timing
or order, `remove_service_seed` deletes one (confirm first), and `get_service_seed_download_url`
returns a five-minute download link to give the user. Then offer `run_readiness_check` to confirm the services start, the seed files load and
the startup script migrates.

Report missing setup facts. Change a setting only through the tools named above, and only after the
user confirms; point the user to the web application for any setting those tools do not cover.

## Agent MCP servers

Pipeline agents can use MCP servers from a catalog Minions runs. Organization admins manage them; the `/minions:mcp-servers` command walks through it.

- `list_agent_mcp_servers` lists what the active organization can see (view catalog or in_use) with its status on each: available, in_use, needs_credential, unavailable. `get_agent_mcp_server` shows one server's roles, repositories and credentials, each as set or not set; values are never returned.
- `turn_on_agent_mcp_server` turns on a catalog server the organization can see, for roles the server allows and repositories. No request or approval is needed; it returns the credentials still missing.
- `set_agent_mcp_credential` sets each preset credential, or a credential the organization adds (`sentAs` env for a command server, header for a remote one). Pass the value as an `env:NAME`, `file:PATH` or `keychain:SERVICE/ACCOUNT` reference so the plugin resolves it locally; never ask the user to paste it. Agents in the server's roles can read the value, so recommend a least-privilege token. `delete_agent_mcp_credential` clears or removes one.
- `set_agent_mcp_server_access` changes roles (within the ones the server allows) and repositories. `stop_agent_mcp_server` with `confirm: true` stops using a server and deletes its credentials; confirm with the user first.
- A repository can narrow a server for itself: `get_repo_agent_mcp` (View) and `set_repo_agent_mcp_change` (Edit) with mode `off`, `roles` or `inherit`.
- Anyone can ask Minions to add a server that isn't in the catalog with `request_new_agent_mcp_server`: the server's name, where to find it, what agents would use it for, optionally which pipeline agents need it (`roles`), and the credential names it needs, never values. `list_agent_mcp_requests` follows the organization's requests (waiting, added or declined).
- Super admins: `list_agent_mcp_server_requests` and `decline_agent_mcp_server_request` (with a reason the requester sees), `list_agent_mcp_catalog`, `set_agent_mcp_catalog_entry` (command servers pinned to an exact package version; visibility all, selected organizations or hidden decides who can turn it on; `sourceFeedbackId` adds it from a request; `turnOnForOrg` turns it on for one organization in the same save), `remove_agent_mcp_catalog_entry` (turns it off for every organization; confirm first), `list_agent_mcp_orgs`, `get_agent_mcp_org`, `set_agent_mcp_org_server`, `list_agent_mcp_repo_changes`, `set_agent_mcp_org_repo_change` and `list_agent_mcp_history`.

## Skills library

An organization keeps a library of skills (a `SKILL.md` and the text files it needs) that pipeline agents get in every run, listed in a skills map with each skill's When to use. Any member reads it; organization admins change it.

- `list_skills` lists the library (filters: query, enabled, role, hasScripts). `get_skill` shows one skill: When to use, instructions, files, versions (only the 3 newest keep their files; older ones are listed as deleted and can't be restored), the agents and repositories it reaches and each repository's change. `get_skill_file` reads one file.
- `create_skill` adds one skill: `files` as `[{path, content}]` or `zipBase64` of one skill folder (a .zip with several skills is refused), its When to use (`useWhen`, optional `dontUseWhen`, `matchPaths`, `matchWords`, `matchLabels`, `matchStrength` mark or read_first), `roles`, and `repoScope` all or selected with `repoLabels`. New skills are disabled until `enabled` is true. A file holding a credential is refused (point the user to Organization › Secrets), and so is a shell script that runs a test suite when the Builder is one of the roles.
- `update_skill` saves a new version (the full file set, or only changed When to use fields, and a `note`); report the `deletedVersions` it names. `set_skill_settings` changes enabled, roles and repositories without a new version. `restore_skill_version` makes a kept version current. `delete_skill` removes a skill everywhere; confirm with the user first.
- `get_skills_map` and `set_skills_map` read and replace the opening note and the sections, each with an optional description agents read before its skills. `preview_skills_map` shows what one role reads in one repository.
- A repository's own change: `get_repo_skills` (View) and `set_repo_skill_change` (Edit) with mode `add` (a skill the organization gives only to selected repositories), `disable`, `roles` or `inherit`. A repository's own skill of the same name replaces the library's.
- `get_task_activity` runs carry `skillsUsed`: the skills each run was given, how, whether the agent opened them, and how their scripts ran.

## Update the plugin

When the user asks to update the plugin, or accepts the SessionStart version notice (including an
`additionalContext` line reading `Minions plugin version check`), run `claude plugin update minions@minions`
via the shell, report the command's result verbatim, and tell the user to run `/reload-plugins` or
start a new session for the update to take effect. Never run `claude plugin update` unasked, and run
no other `claude plugin` subcommand as part of this job.
