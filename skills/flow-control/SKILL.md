---
name: flow-control
description: Drive Google Flow (free stills, Omni Flash / Veo video clips) and Google Flow Music via the local `flow` MCP server and Flow Control account pool. Use whenever the user asks to generate images, video, or music in Google Flow, check Flow credits/accounts, or manage Flow sessions.
---

# Flow Control

Full rules and tool reference: see `AGENT_GUIDE.md` in your Flow Control install folder.

## Workflow
1. **Check status first:** Call `flow_status` — report the active `account`, `credits_remaining`, and reset date.
   - If `limits.cooldown_until` is set, Google flagged the account: **stop, tell the user, and wait.** Never retry by hand or switch accounts to bypass a flag.
2. **Unique project per task:** Always pass a clear `project` name (e.g. `ProductLaunch-2026-12`) to `flow_generate`, `flow_assets`, `flow_characters`, and `flow_download` so each folder gets its own Flow project.
3. **Stills first (0 credits):** Lock framing, style, and characters with image generation (`flow_generate` / `flow_agent_images`) before queuing video. Respect the hourly/daily pace caps (`24/hr`, `150/day`).
4. **Video (spends credits):** Tell the user the expected credit cost, pass `max_credits`, queue via `flow_generate`, and poll with `flow_wait` (using `task_id` on `still_working` — never repeat `flow_generate`). Ask the user before calling `flow_edit` or `flow_continue`.
5. **Music:** Call `flow_music` with the same `project` name (~10 Flow Music credits per song, instrumental by default).
6. **If a session was moved:** Follow any `[Flow Control]` notice on the next tool result—keep polling moved job IDs with `flow_wait`, and rebuild any `blocked` jobs using the local files from the previous account's output folder.

## CLI Helpers (run in the Flow Control folder)
- `python flow.py accounts` — view all accounts, credits, pacing, and cool-downs
- `python flow.py switch` — switch to the ready account with the most credits (only when credits run out, never on a flag)
- `python flow.py console` — start the Flow Control dashboard on `http://127.0.0.1:8700`
