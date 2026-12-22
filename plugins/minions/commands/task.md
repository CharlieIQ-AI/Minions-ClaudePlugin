---
description: File a work request with Minions
argument-hint: "[what to build]"
---
Use the Minions skill to file the work described in `$ARGUMENTS`.
Treat the argument as the work to file; if it is empty, ask what work the user wants to file.
Follow the skill's filing rules and flow instead of restating them here.
Ask whether Minions may propose splitting the task into a feature if it is too large, and pass the answer as `allowSplit`.
Show the proposed ticket details and wait for the user's explicit confirmation before writing anything.
Creation requires the repo to have an assigned tracker board; `list_repos` shows it as `board`. If it is null, ask the user to assign one (or, on an Optional-mode repo, offer an internal-only task with `trackerBoard: "none"`) before filing. When `trackerBoard` is omitted, the user's Default project decides: if it is Internal, work on such a repo is internal-only and the result carries `trackingNote`; tell the user, and pass `trackerBoard: "board"` if they want a tracker ticket instead.
If filing is refused with `manual_steps_undecided`, follow the skill's Person-only steps rule: show each quoted line with its AC number, ask the user to choose keep, remove or automate, and never choose for them.
