# bb - Bitbucket Cloud CLI

A modern command-line interface for interacting with Bitbucket Cloud.

## Features

- **Pull Request Management**
  - List, create, view, and review pull requests
  - Approve PRs, add comments, and request changes
  - Get PR diffs for piping to other tools
  - Smart reviewer selection with CODEOWNERS and default reviewers integration
  - JSON output support for agentic workflows (Claude Code, GitHub Copilot, etc.)
- Rich terminal UI for PR reviews

- **Configuration**
  - User-defined command aliases
  - TOML-based configuration

## Installation

```bash
pipx install bitbucket-cloud-cli
```

## Quick Start

### Authentication & API Token Scopes

To use this CLI, you'll need a Bitbucket API token with the following scopes:

**Required scopes** (when creating your token at https://id.atlassian.com/manage-profile/security/api-tokens):
- `read:user:bitbucket` - Read user account information
- `read:repository:bitbucket` - Read access to repositories
- `read:pullrequest:bitbucket` - Read access to pull requests
- `write:pullrequest:bitbucket` - Create, approve, comment on, and manage pull requests

**Note:** When creating your API token, Atlassian uses the newer scope naming format shown above. For reference, the equivalent older OAuth 2.0 scopes are `account` and `pullrequest:write`.

### Getting Started

1. Login to Bitbucket:
```bash
bb auth login
```

2. List your pull requests:
```bash
bb pr list --mine
```

3. Create a new pull request:
```bash
bb pr create
```

4. Review pull requests interactively:
```bash
bb pr review
```

5. View PR details:
```bash
bb pr view 123          # Human-readable output
bb pr view 123 --json   # JSON output for scripting
```

6. Get PR diff:
```bash
bb pr diff 123          # Output diff to stdout
bb pr diff 123 | less   # Pipe to pager
```

7. Approve a PR:
```bash
bb pr approve 123
```

8. Add a comment:
```bash
bb pr comment 123 --body "LGTM!"
```

9. Request changes:
```bash
bb pr request-changes 123 --body "Please fix the failing tests"
```

Configuration is stored in `~/.config/bb/config.toml`:

```toml
[auth]
username = "your-username"
app_password = "your-app-password"

# Optional aliases added through `bb alias`
[alias]
prm = "pr list --mine"
prr = "pr list --reviewing"
```

## Dev

```bash
git clone git@github.com/systemsoverload/bb
cd bb
rye sync
rye test
pipx install -e ./ --force
```
