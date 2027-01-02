---
description: Answer a Minions clarification question
argument-hint: "[ticket key]"
---
Use the Minions skill's Clear blocked work section for `$ARGUMENTS`.
When `$ARGUMENTS` names a ticket, call `list_blockers` with `key` set to that ticket key.
If `$ARGUMENTS` is empty, ask for the ticket key.
Show the choices and take an action only after the user explicitly chooses one. For a Reviewer test choice, do not offer a typed answer: ask the user to choose one listed option, and pass an optional `note` with `answer_clarification` only when they add a note to that choice.
When the chosen option has `note: "required"`, ask what the user saw (the error text) and pass it as `note`; the answer is refused without it. When it has `note: "optional"`, pass a `note` only when the user adds one.
When the chosen option has a `fileRequest`, ask for the requested files' local paths and send them with the answer.
