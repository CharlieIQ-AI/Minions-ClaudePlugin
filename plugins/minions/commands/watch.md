---
description: Watch a Minions task or feature and alert me when it needs me
argument-hint: "[ticket key …] [progress|quiet] | settings [notify <event> on|off | progress on|off|ask]"
---
Use the Minions skill's Watch tasks section for `$ARGUMENTS`.
Running this command starts the plugin's watch monitor in this session; in an app that starts none (the desktop app), `watch_tasks` is refused with a background command to run instead.
If `$ARGUMENTS` is empty, use the task or feature created, adopted, started or resumed most recently in this session; if there is none, ask for the ticket key.
Call `watch_tasks` with those keys, and set `needToken` true unless the plugin said a watch token is held.
If `$ARGUMENTS` includes `progress`, also pass `progress: true` (a line each time a watched item changes stage or an agent run finishes); `quiet` passes `progress: false` (alerts only when it needs the user). With neither, pass neither: the plugin says whether to ask.
`settings progress on|off|ask` changes only the computer's default: call `watch_tasks` with no keys and `progressSetting` set to that value, then confirm it in one line. `settings` or `settings notify …` chooses the desktop notifications: follow the skill's **Notification settings**.
Report each task's or feature's current state in one line, and say you will alert the user when one needs them.
