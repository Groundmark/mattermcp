# Changelog

Until 1.0, a new minor version (such as 0.3.0) may break your policy file or change the tools' inputs. Those changes are listed first.

## 0.2.0 - Dec. 30, 2026

First public release: a proof of concept, not for production. See [Known gaps](README.md#known-gaps) before you use it.

**Breaking changes**

- The policy file lists channels by ID, not name. The server won't start until you replace the names
- `http://127.0.0.1` in `server_url` needs `"allow_http_loopback": true`, and is for testing only
- `search_posts` no longer accepts `in:` or `channel:` in the search terms. Use the new `channel` option
- Building it now needs Blood 0.0.28, up from 0.0.26. If you have another version, run `blood toolchain install 0.0.28`

**Fixed**

- `@channel`, `@all` and `@here` are refused even when written with HTML character codes
- Posts from webhooks, plugins and OAuth apps no longer look as if a person wrote them
- Searches only cover the channels your policy allows, so hidden matches can't crowd out results
- One oddly built post can't make a whole channel or search unreadable
- Being added to a lot of group messages can't stop every tool from working

## 0.1.0 - December 2026

Private proof of concept.
