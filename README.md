# mattermcp

A proof-of-concept MCP server for Mattermost, written in [Blood](https://github.com/anomalyco/blood) 0.0.26. It calls the normal Mattermost REST API with a personal access token, so Mattermost's own permissions still apply. You read as yourself, and choose which of your accounts each post comes from. It was written from the public API and uses no Mattermost code.

**Not for production.** Blood is pre-alpha.

## Tools

| Tool | Effect |
|---|---|
| `list_channels`, `read_channel`, `read_thread`, `search_posts` | Read-only |
| `create_post` | Posts as the account named in `post_as`, which is required. Hidden until an identity has a `post_channels` entry |

## Set up

1. Build: `blood build mattermcp.main -o bin/mattermcp`
2. Copy `policy.example.json` to `policy.json` and edit it. Every field is required.
3. Save a token for each identity, pasting it when asked: `security add-generic-password -a my-bot -s mattermcp-my-bot -w`
4. Add it to Claude Code: `claude mcp add mattermost -- "$PWD/bin/mattermcp" "$PWD/policy.json"`

## Identities

Each entry in `identities` is a Mattermost account you control: yourself, or a bot you own. `name` is its username, without the @.

- `read_as` names the identity whose access decides what can be read. Normally that is you.
- `post_channels` lists where that identity may post. It has no wildcard; leave it empty for never.
- Set exactly one of `keychain_service` and `token_file`.
- `read_channels` may be `["*"]` for every channel `read_as` has joined. Direct messages are never included.

At startup the server checks that each token belongs to the named account, and stops if a bot belongs to someone other than `read_as`. If `read_as` isn't allowed to look up the bot's owner, it prints a note and carries on. To post, both `read_as` and the posting account must be in the channel.

**Off switch:** empty every `post_channels` and restart the client, or revoke the token in Mattermost.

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
- **Attribution:** a post sent as you looks the same as one you typed. Only the audit log tells them apart.
- **Undo (7):** there is no delete tool. Delete posts in Mattermost.
- **Prompt injection:** posts are labelled as untrusted, but a label doesn't stop a model from obeying them. The policy is the real control.
- **Log contents:** the audit log holds the full text of posts and searches, and isn't rotated.
