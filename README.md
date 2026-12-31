![MatterMCP: Of course we used Blood](assets/banner.svg)

# mattermcp

A proof-of-concept MCP server for Mattermost, written in [Blood](https://github.com/anomalyco/blood) 0.0.28. It calls the normal Mattermost REST API with a personal access token, so Mattermost's own permissions still apply. You read as yourself, and choose which of your accounts each post comes from. It was written from the public API and uses no Mattermost code. It isn't affiliated with or endorsed by Mattermost, Inc.

**Not for production.** Blood is pre-alpha, and this is an experiment. Read [Token risks](#token-risks) before you save a token.

## Where it runs

On your own computer. Claude Code (or another MCP client) starts it as a local program and stops it when it's done. It has no web address and opens no network port, so nobody else can connect to it. It calls your Mattermost server over HTTPS.

Everyone who uses it runs their own copy, with their own tokens, policy file and audit log. It can't be hosted for other people: it has no network transport and no way to tell one user from another.

## Mattermost's own MCP server

Mattermost has an [official MCP server](https://docs.mattermost.com/agents/docs/mcp_server), built into its Agents plugin. If your server can use it, start there. People sign in through Mattermost, so nobody has to copy a token, and there's nothing to install on your computer.

As of December 2026, its docs say that connecting an outside client such as Claude Code needs Mattermost 12 or later, an administrator to turn it on, and an Enterprise license.

mattermcp is for servers without that. It also lets you choose which channels your agent can read and post in. Mattermost's docs don't describe a way to do that for outside clients: they get the same access as the person signed in.

## Token risks

**Don't use a system administrator's token.** Mattermost personal access tokens can't be limited to certain actions or channels. A token can do everything its account can do, so an administrator's token can typically:

- read private channels the administrator never joined
- change server settings
- create, change and deactivate accounts, and reset passwords
- grant roles, including administrator

This server never does those things. **But the token can, and this server is not what protects it.** The policy file limits calls made *through* the server. Anything that gets the token itself can skip the server and call Mattermost directly.

On your machine, that includes your AI agent. An agent with shell access runs as you, so it can read a Keychain item saved as described below, or a token file, without asking you. A malicious message, web page or repository that takes over the agent could do the same.

So:

1. **If your account is an administrator, move that role to a separate account first.** Use this server only with an ordinary account, and don't make a token for the administrator account.
2. **Give bots the least they need.** Avoid roles such as `system_post_all`, which lets a bot post in channels it hasn't joined.
3. **Never share a token.** Whoever holds it is that account. Use only your own account and bots you own.
4. **Never paste a token** into a chat, an issue, a command's arguments or a file in this repo.
5. **Revoke it** in Mattermost (your own under **Profile > Security > Personal Access Tokens**, a bot's under **Integrations > Bot Accounts**) when you stop using it, or if you think it leaked. Don't count on it expiring by itself.

If an administrator's token may have leaked, revoke it, then check for new accounts, tokens, role changes and integrations. Revoking the token doesn't undo what was done with it.

## Tools

| Tool | Effect |
|---|---|
| `list_channels`, `read_channel`, `read_thread`, `search_posts` | Read-only |
| `create_post` | Posts as the account named in `post_as`, which is required. Hidden until an identity has a `post_channels` entry |

Posts that use `@all`, `@channel` or `@here` are refused. So is any post past `max_posts_per_hour`, which counts all your identities together.

## Set up

You need:

- one of:
  - an Apple Silicon Mac with macOS 15 or later, and Apple's Command Line Tools (`xcode-select --install`)
  - x86-64 Linux with Clang 16 or later, installed before you build. It has been tested on Ubuntu with Clang 21. Linux has no Keychain, so use `token_file`
- [Blood](https://github.com/anomalyco/blood) 0.0.28, which step 1 installs
- a Mattermost personal access token for each account. An administrator has to turn these on, and by default only administrators can create them, so you may need to ask for permission

There are no [prebuilt binaries](#why-there-is-no-download). Then:

1. Install Blood. If you don't have it yet, this runs the installer from [Blood's README](https://github.com/anomalyco/blood#get-started):
   ```sh
   curl -fsSL https://blood-lang.org/install.sh | sh
   export PATH="$HOME/.blood/bin:$PATH"
   ```
   The `export` line lasts until you close the terminal. Add it to your shell profile to keep it.

   If `blood --version` shows anything other than 0.0.28, add that version too. The project picks the right one by itself:
   ```sh
   blood toolchain install 0.0.28
   ```
2. Get the code and build it:
   ```sh
   git clone https://github.com/Groundmark/mattermcp.git
   cd mattermcp
   blood build mattermcp.main -o bin/mattermcp
   ```
3. Copy `policy.example.json` to `policy.json` and edit it. Every field in it is required. Git ignores `policy.json`.

   List channels by ID, not name. To find one in Mattermost, open the channel's menu and choose **View Info**.

   `server_url` must be `https://`. If you reach Mattermost through a local tunnel, use https with a trusted certificate there too. For testing only, adding `"allow_http_loopback": true` accepts `http://127.0.0.1:<port>`: whoever holds that port on your machine, including another user while your tunnel is down, is sent your tokens. The server prints a warning when it's used.
4. Save a token for each identity. These commands wait for you to enter the token, so it stays out of your shell history. Run them again to replace one.

   On macOS, save it in the Keychain:
   ```sh
   security add-generic-password -U -a my-bot -s mattermcp-my-bot -w
   ```
   On Linux, save it in a file only your account can read. Nothing shows as you paste the token; press Enter when you're done:
   ```sh
   mkdir -p ~/.config/mattermcp
   (umask 077; read -rs token && printf '%s' "$token" > ~/.config/mattermcp/my-bot.token)
   ```
   Then, in `policy.json`, set that identity's `token_file` to the file's full path (`~` doesn't work there) and its `keychain_service` to `""`.
5. Add it to Claude Code, then restart Claude Code:
   ```sh
   claude mcp add mattermost -- "$PWD/bin/mattermcp" "$PWD/policy.json"
   ```

Start with one test channel. Keep your client's approval prompt on for `create_post`: it's the only point where a person sees a message before it goes out. Restart the client after you change the policy or rebuild.

## Identities

Each entry in `identities` is a Mattermost account you control: yourself, or a bot you own. `name` is its username, without the @.

- `read_as` names the identity whose access decides what can be read. Normally that is you.
- `post_channels` lists the IDs of the channels where that identity may post. It has no wildcard; leave it empty for never.
- Set exactly one of `keychain_service` and `token_file`.
- `read_channels` lists the IDs of the channels your agent may read. It may be `["*"]` for every channel `read_as` has joined. Direct messages are never included.

The policy uses IDs because a channel's name can be changed, and another channel can then take it. The tools still take names.

At startup the server checks that each token belongs to the named account, and stops if a bot belongs to someone other than `read_as`. If `read_as` isn't allowed to look up the bot's owner, it prints a note and carries on. To post, both `read_as` and the posting account must be in the channel.

The policy limits what your agent can do through this server. It isn't a way to control other people: everyone can edit their own copy. Mattermost's permissions are what limit each person.

**Off switch:** to stop posting, empty every `post_channels` and restart the client. To stop reading too, remove the server from your client (`claude mcp remove mattermost`) and revoke the tokens in Mattermost.

## Test

`blood test` runs the unit tests. `python3 tests/e2e.py` runs the built binary against a fake Mattermost, including attempts to get past each control.

## How it works

- `src/policy.blood`: the policy file and pure checks
- `src/api.blood`: runs `/usr/bin/curl`, which does TLS. The token goes to its stdin, never its arguments. Blood's own TLS is unaudited, so it isn't used
- `src/tools.blood`: the tools and every permission decision
- `src/audit.blood`: the audit log. A post is logged before it is sent, and refused if that fails

## Known gaps

- **Same user:** the agent's shell runs as you, so it could read the tokens, edit the policy or edit the log. See [Token risks](#token-risks). Fixing this means running the server under another account or on another machine.
- **Approval:** the server doesn't ask a person before posting. It relies on the client's tool prompt.
- **Post limit:** two servers running at once could each pass the check and go one over. Each machine counts separately. Reads have no limit.
- **Attribution:** a post sent as you looks the same as one you typed. Only the audit log tells them apart.
- **Undo:** there is no delete tool. Delete posts in Mattermost.
- **Bot ownership:** if Mattermost won't say who owns a bot, the server prints a note and carries on.
- **Prompt injection:** posts are labelled as untrusted, but a label doesn't stop a model from obeying them. The policy is the real control.
- **Blocked reads:** anyone who can post in a channel can stop the server reading it, or a thread in it, by posting enough very large messages. A response over 4 MB fails, with an error that looks like a network problem. Search has the same limit.
- **Hidden messages:** joins, leaves and other system messages are left out after a page is fetched. A flood of them can make `read_channel` return few or no real messages, without saying so.
- **Approved channels can swap names:** if two channels in your policy trade names, a post can go to the other one. It can't go to a channel you didn't list.
- **Log contents:** the audit log holds the full text of posts and searches, and isn't rotated.

## Roadmap

**Now:** a local proof of concept that each person builds and runs for themselves.

**Next, if there's demand and time:** a [hosted version](#sharing-it-with-a-team) that a whole team can share. The tools, policy checks and audit log can carry over. The new work is a network transport, sign-in through Mattermost, and safe storage for people's tokens.

We're choosing to wait until:

- **Blood settles.** It's pre-alpha, changes often, and its own docs advise against using its TLS and cryptography in production.
- **It has a home.** A service that holds everyone's tokens needs stable hosting and someone to look after it.
- **People ask for it.** Using the local version first will show whether it's worth running a service.

There are no dates. If you'd use a hosted version, [open an issue](https://github.com/Groundmark/mattermcp/issues) and say what for.

## Why there is no download

A prebuilt binary would be easy to ship: it's one 1 MB file that needs nothing beyond what comes with macOS, and people wouldn't have to install a pre-alpha compiler. We've held off because:

- **Trust:** people would be giving their Mattermost token to a program they can't easily inspect. Builds aren't byte-for-byte reproducible, so rebuilding the source wouldn't confirm that a download matches it.
- **Signing:** without an Apple Developer certificate, macOS will probably block a copy downloaded in a browser. People shouldn't learn to click past that warning.
- **Updates:** nothing updates automatically, so old copies with bugs would stay in use.
- **Little gain:** building takes one command and a few seconds once Blood is installed. Each person still needs a token and permission to create one.

It's worth another look when someone who doesn't want to install Blood needs this. Releases should then be built by GitHub from a tagged version, signed and notarized with an Apple certificate, and published with a checksum. If a whole team needs it, that effort is better spent on the [hosted version](#sharing-it-with-a-team), which needs no download.

## Sharing it with a team

Separate copies suit a few technical people. A whole team would need a hosted version, which doesn't exist yet:

- one server, with one policy that users can't edit
- each person approves access through their existing Mattermost login (OAuth), so nobody handles a token
- tokens stay on the server, out of reach of agents on people's computers

Mattermost offers only one OAuth scope, `user`, so those tokens would also carry the person's full access. The server would have to store them safely, and administrators should still use a separate account. Blood's own TLS and cryptography shouldn't be used for this; put a proven web server in front.

## Questions, bugs and ideas

Please use [GitHub issues](https://github.com/Groundmark/mattermcp/issues), so everything is in one place. For a bug, include what you did, what happened, and your operating system and Blood versions (`blood --version`).

**Leave out tokens, private messages and your audit log**, which holds the full text of posts and searches. If you find a security problem, don't open an issue. [Report it privately](https://github.com/Groundmark/mattermcp/security/advisories/new) instead. If a token may have leaked, revoke it first.

## About Groundmark

mattermcp is a small utility from the people behind [Groundmark](https://groundmark.org), an open protocol for personal agents.

We want agents to grow up on a free internet ("free" as in freedom). You should be able to choose who runs your agent, and its memory, context and capabilities should belong to you (and not to a company that makes its money by watching you and selling your data). You should also be able to take it with you when you switch providers, and use it anywhere on the web without a platform's permission.

That only works if a business can trust an agent it has never met. Groundmark lets your agent prove what it may do in your name, with facts checked at the source. The protocol builds on the DNS and open credential standards, so changing the provider that vouches for your agent means changing one DNS record.

The protocol is still a draft, and we're developing it in the open. If you build agents, host them or have to decide whether to trust them, we'd like your help;

- read the [current draft and where it stands](https://groundmark.org/#standards)
- poke around the [protocol repo](https://github.com/Groundmark/groundmark-protocol) (and open an issue where we've got it wrong)
- [get involved](https://groundmark.org/#join) in the policy, the building or the distribution

## License

Copyright 2026 Groundmark. Licensed under the [Apache License 2.0](LICENSE).
