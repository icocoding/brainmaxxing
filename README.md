# Brainmaxxing

![brainmaxxing](brainmaxxing.png)

Stupid simple persistent memory for Claude Code and Codex. A markdown vault that your agent reads at session start and writes to when it learns something. It's also an [Obsidian](https://obsidian.md) vault, so you can browse your agent's memory yourself.

Comes with 16 engineering principles as starter content and six skills. Four form a learning loop: `reflect` after sessions, `ruminate` over past conversations, `meditate` to audit and prune. Two support structured work: `plan` for breaking down tasks into phased plans, `review` for principle-grounded code and plan review. Two hooks handle the plumbing: injecting the brain index at startup and rebuilding it when files change.

```mermaid
graph LR
    A[talk to your agent] --> B["/reflect"]
    B --> C["brain/"]
    C --> D["/meditate"]
    D --> E[your skills get better]
    D --> F[your principles evolve]
    F --> C
    F --> E
    G["/ruminate"] --> C
    G -. mines .-> H[conversation history]
    C -. principles .-> I["/plan"]
    I -. plans .-> C
    C -. principles .-> J["/review"]
    J --> K[accept or revise]
```

## Usage

In Codex, invoke the skills with `$reflect`, `$meditate`, `$ruminate`, `$plan`, `$review` and `$brain`. The slash commands below are for Claude Code.

**`/reflect`**: Run this at the end of a session, or after the agent makes a mistake and you correct it. It scans the conversation for things worth remembering and writes them to the brain. Most of your brain content will come from this.

**`/meditate`**: Run this after your brain has accumulated some content. It reviews your skills against what's in the brain, finds contradictions, and suggests improvements to them. Also prunes stale notes and surfaces unstated principles hiding across multiple entries.

**`/ruminate`**: Run this occasionally (weekly, monthly, whenever). It digs through your past Claude Code or Codex conversations looking for patterns that `/reflect` missed. Corrections you gave, preferences you repeated, knowledge that never got captured. Good for bootstrapping a brain from an existing conversation history.

**`/plan`**: Run this when you have a medium-to-large task that spans multiple files or has unclear scope. It breaks the work into small, phased plans grounded in your principles and writes them to `brain/plans/`. Planning only — it won't implement anything.

**`/review`**: Run this on code changes or plans. It walks through architecture, code quality, tests, and performance, numbering each issue with severity and tradeoff options. Checks principle compliance and scope discipline.

You don't need to use all of these. `/reflect` alone gets you most of the value.

## Installation

### Codex

Use Python 3.9+ and a trusted Git checkout. Ask Codex to install brainmaxxing from https://github.com/icocoding/brainmaxxing or install manually.

1. Copy `brain/` and the six directories in `.agents/skills/`. Preserve existing notes and merge skills with matching names.
2. Append the memory instructions from `AGENTS.md` to your project instructions.
3. Copy `.codex/hooks/brain.py` and merge the two event entries from `.codex/hooks.json` into your project hook configuration. Keep existing handlers and avoid duplicate registrations.
4. In the Codex CLI, review and trust both commands using `/hooks`. Start a new session.

The startup hook loads `brain/index.md`, `brain/principles.md` and optional `brain/session.md`. Keep the latter short and reserve it for project facts needed every session. Other notes are read on demand. Codex may truncate large hook outputs. The post-tool hook checks the index after Bash and patch commands that mention brain. For edits outside Codex, refresh it manually from the root.

```sh
echo '{"hook_event_name":"PostToolUse","tool_input":{"command":"brain/"}}' | python3 .codex/hooks/brain.py
```

Run `$ruminate` to review local Codex rollouts from the current repository. The extractor checks the session header before reading messages. Subdirectories and linked Git worktrees (including Noodle worktrees) share a Git common directory. Separate clones and nested repositories stay isolated, even when they share a remote.

When the startup hook runs in a linked worktree, it records an empty file named after the session UUID in the shared Git directory under `brainmaxxing/worktree-sessions/`. This allows the main checkout to recognize that session after cleanup. Older sessions from deleted worktrees without a record are skipped. No conversation text is stored there.

The skill proposes a checkpoint for each completed review. The local `brainmaxxing/review.json` file contains hashed rollout paths, file sizes and timestamps. Subsequent reviews skip unchanged files and reprocess changed sessions. For a full scan, omit both checkpoint flags when running the extractor. Run `python3 -m unittest discover -s tests` in the source checkout to test with synthetic data.

### Claude Code

Tell Claude Code:

> Install brainmaxxing from https://github.com/icocoding/brainmaxxing into this project.

It needs to:

1. Copy `brain/` into the project root (the starter vault)
2. Copy `.agents/skills/` (brain, reflect, ruminate, meditate, plan, review)
3. Copy `.claude/hooks/` and merge hook config into `.claude/settings.json`
4. Append the brain instructions from `CLAUDE.md` into the project's `CLAUDE.md`

## License

MIT
