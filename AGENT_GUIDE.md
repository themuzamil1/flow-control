# Flow Control — Agent Guide

> Instructions for AI coding agents (Claude Code, Antigravity, Cursor, Codex, OpenCode) using the `flow` MCP server.

---

## 1. First-Time Setup Check (for Agents Helping a User)

If the user asks you to set up Flow Control on their Windows 11 machine:

1. Verify `engine/dist/index.js` exists in this repo. If missing, run:
   ```powershell
   python setup.py --yes
   ```
   *(Pass `--output "D:\MyFlowOutputs"` if the user specifies an output folder.)*
2. Check if the `flow` MCP server is connected in your client (snippets are generated in `mcp-configs/`).
3. Tell the user to open Flow Control (`python flow.py console` → `http://127.0.0.1:8700` or their desktop icon), click **`+ Attach accounts`**, paste their Gmail(s), and click **Sign in** + **Check** by hand in each Chrome window.
   - **Never ask for or handle Google passwords.**
   - **Never run `Install Flow Control.cmd` from a sandboxed shell** that redirects the Windows Startup folder — tell the user to double-click `Install Flow Control.cmd` in Windows Explorer.

---

## 2. Core Rules for Generating Media

Follow these rules on **every** session:

1. **Always call `flow_status` first.**
   - Report which `account` is active, its `credits_remaining`, and reset date.
   - If `limits.cooldown_until` is set, Google flagged that account: **stop, tell the user, and wait.** Never retry flagged generations by hand and never switch accounts to dodge a flag.
2. **Always pass a clear, unique `project` name** (e.g. `BrandAd-2026-12-13`).
   - Each `project` folder automatically gets its own Google Flow project (`FLOW_MCP_PROJECT_PER_FOLDER=1`), preventing parallel sessions from colliding.
   - Pass the exact same `project` to `flow_assets`, `flow_characters`, `flow_download`, and `flow_trash`.
3. **Stills first, video second.**
   - `flow_generate` (images) and `flow_agent_images` cost **0 credits**. Lock the visual style, framing, and characters on stills before spending video credits.
   - Respect pacing limits (**24/hour, 150/day** by default). Queue only what the task needs.
4. **Always quote credit cost & pass `max_credits` for video.**
   - Approximate costs at 720p: Omni 1.2 Flash `3` credits a second up to 10 s, then `6` a second · Veo 3.1 Lite `10`. Flow retired Omni 1.1 Flash and Veo 3.1 Fast and Quality on 2026-12-05.
   - State the expected credit cost before queuing video, and always set `max_credits`.
   - **Ask the user before calling `flow_edit` or `flow_continue`** (these spend credits without a pre-quote), and before `flow_extend`.
5. **Wait cleanly — never duplicate calls.**
   - Calls return within ~45 s. If a reply contains `still_working` and a `task_id`, pass that `task_id` to `flow_wait` repeatedly until `finished` is `true`. Never re-submit the same generation.
6. **Music (`flow_music`).**
   - Uses Google Flow Music (`flowmusic.app`, Lyria 3.5) with its own credit balance (~10 credits/song, instrumental by default).
   - Pass the same `project` folder as your video, specify genre, mood, instruments, tempo, and target length in the prompt, and combine with `flow_assemble`.
7. **Save a `prompts.md` log.**
   - In the project output folder (`<OUTPUT_ROOT>/<slug>/<project>/`), keep a short `prompts.md` recording prompt, model, credits spent, and keep/reject notes.
8. **Never press Google's notices for the user.**
   - If a job stops at Flow's `"Rights to use this image"` notice, ask the user to read it and press `"I agree"` in that account's Chrome window, then run the job again.

---

## 3. Account Pool & Session Moves

- **Automatic leasing:** On your first generating call (`flow_generate`, `flow_agent_images`, `flow_music`, `flow_edit`, `flow_continue`, `flow_character`, `flow_character_edit`, `flow_extend`, `flow_new_project`), `flow.py serve` automatically assigns the least busy Ready account to your session.
- **Credits out:** If the active account drops below `20` credits and its queue is empty, the pool automatically moves your session to the next Ready account between tool calls, or you can run `python flow.py switch` (when safe).
- **Manual move from dashboard (`Move with jobs`):**
  - If the user moves your session in the Flow Control dashboard while jobs were waiting, your next Flow tool output includes a `[Flow Control]` notice.
  - Jobs that moved cleanly keep their same `job_id` — keep calling `flow_wait`.
  - If any jobs are listed as `blocked` (because they reference characters/uploads created only in the old account's Flow project), rebuild them immediately without asking: recreate characters with `flow_character` using their `looks` or local portrait file, replace missing assets with the local files from the old account's folder path given in the notice, and re-submit with `flow_generate` in the same `project`.

---

## 4. Tool Quick Reference

| Step | MCP Tool | Credit Cost |
|---|---|---|
| Status & balance | `flow_status` | 0 |
| Characters | `flow_character` · `flow_character_edit` · `flow_characters` | 0 |
| Generate stills | `flow_generate` (image) · `flow_agent_images` (batch up to 50) | **0** |
| Generate video | `flow_generate` (video, pass `max_credits`) · `flow_wait` | ~7–100 |
| Continue / Edit | `flow_continue` · `flow_edit` (**ask user first**) | ~20–40 |
| Make a clip longer | `flow_extend` (**ask user first**, pass `max_credits`) | quoted first |
| Captions / Transcript | `flow_transcribe` · `flow_captions` | 0 |
| Download / List | `flow_assets` · `flow_download` (1080p/2K upscale = 0) | 0 |
| Music | `flow_music` | ~10 Flow Music credits |
| Voice & Rough Cut | `flow_narrate` · `flow_assemble` | 0 |
