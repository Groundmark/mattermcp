# mattermcp

A proof-of-concept MCP server for Mattermost, written in [Blood](https://github.com/anomalyco/blood) 0.0.26. It calls the normal Mattermost REST API with a personal access token, so Mattermost's own permissions still apply. It was written from the public API and uses no Mattermost code.

**Not for production.** Blood is pre-alpha.

## Tools

| Tool | Effect |
|---|---|
| `list_channels`, `read_channel`, `read_thread`, `search_posts` | Read-only |
| `create_post` | Posts as the token's user. Hidden until `post_channels` names a channel |

## Set up

1. Build: `blood build mattermcp.main -o bin/mattermcp`
2. Copy `policy.example.json` to `policy.json` and edit it. Every field is required.
3. Save the token, pasting it when asked: `security add-generic-password -a mcp-test -s mattermcp-test -w`
4. Add it to Claude Code: `claude mcp add mattermost -- "$PWD/bin/mattermcp" "$PWD/policy.json"`

Set exactly one of `keychain_service` and `token_file`. `read_channels` may be `["*"]` for every joined channel; direct messages are never included. `post_channels` has no wildcard.

**Off switch:** empty `post_channels` and restart the client, or revoke the token in Mattermost.

## Test

`blood test` runs the unit tests. `python3 tests/e2e.py` runs the built binary against a fake Mattermost, including attempts to get past each control.

## How it works

- `src/policy.blood`: the policy file and pure checks
- `src/api.blood`: runs `/usr/bin/curl`, which does TLS. The token goes to its stdin, never its arguments. Blood's own TLS is unaudited, so it isn't used
- `src/tools.blood`: the tools and every permission decision
- `src/audit.blood`: the audit log. A post is logged before it is sent, and refused if that fails

## Known gaps

Measured against the agent design precepts:

- **Same user (3, 4):** the agent's shell runs as you, so it could read the Keychain item, edit the policy or edit the log. Fixing this means running the server under another account or on another machine.
- **Approval (7, 11):** the server doesn't ask a person before posting. It relies on the client's tool prompt.
- **Post limit (6):** two servers running at once could each pass the check and go one over. Reads have no limit.
- **Undo (7):** there is no delete tool. Delete posts in Mattermost.
- **Prompt injection:** posts are labelled as untrusted, but a label doesn't stop a model from obeying them. The policy is the real control.
- **Log contents:** the audit log holds the full text of posts and searches, and isn't rotated.
