# Terms notes

Read the current Google Antigravity terms before each release. These notes record how the plugin stays inside the pattern that the [PRD](../PRD.md) calls allowed. They are not legal advice.

## What the plugin does

- Runs the unmodified `agy` CLI from Google's own install script.
- Runs `agy` in headless mode (`agy -p`), as a subagent of another coding agent.
- Uses a login that the user makes in person, through Google's own OAuth flow, inside the VM.

## What the plugin never does

- Extract, copy, export, or proxy the Google OAuth token or session.
- Drive a logged-in browser session, inject into a web page, or reuse session cookies.
- Swap in a Gemini API key or a Google Cloud project to replace plan quota.
- Turn on paid AI credit overages.
