# Modal Sandbox Host

A [Sandbox Host](../../GLOSSARY.md) for Cloud Agents: a Modal sandbox that runs `omni host` against the workspace's Omnigent server, signed in as `sp-cloud-agents`. The Operator gives Codex work on it from the Omnigent mobile app, with both laptops off. [ADR-0008](../../docs/adr/0008-self-managed-modal-sandbox-host.md) says why it is built this way.

`sp-cloud-agents` owns the Host, and only a Host's owner can start sessions on it. So there is one **standing session**, which `sp-cloud-agents` creates and shares with the Operator as an editor.

| File | What it is |
| --- | --- |
| [launch.py](launch.py) | Runs on a Local Host, through the `agents:sandbox:*` Mise tasks |
| [store_github_token.py](store_github_token.py) | Runs on a Local Host: `agents:sandbox:github-token` stores the agents' GitHub token |
| [Dockerfile](Dockerfile) | Omnigent's host image, pinned to 0.27.0, plus `ug`, the Databricks CLI and `databricks-sdk` |
| [sandbox_host.py](sandbox_host.py) | The sandbox's main process: signs in, sets up Codex, then becomes `omni host` |
| [ug](ug) | Wrapper that gives `ug` a token for a service principal |
| [github_access.py](github_access.py), [gh](gh) | git's credential helper and a `gh` wrapper, which fetch the agent's GitHub token when it is used |

The base image is pinned by digest, and what the Dockerfile adds directly by version, commit or checksum. The Python packages those pull in are not, so two builds can differ.

## Set up once

1. **Modal.** Create an account, set a spending limit in the workspace's billing settings, and sign in with `uvx modal token new`. Let nobody else into the Modal workspace: whoever can run something there can use the sign-in secret.
2. **Databricks CLI.** Both profiles in [infra/README.md](../../infra/README.md) must work: `adb-ixian-forge` and [the account profile](../../infra/README.md#the-cli-account-profile), which needs `az login`.
3. **Access.** Apply the workspace root, which gives `sp-cloud-agents` [what it may use](../../infra/README.md#what-cloud-agents-may-use): Workspace access and the three GPT services. Claude models aren't available to Cloud Agents (ADR-0007).
4. **GitHub, for `git push` and `gh`.** Run `mise run agents:sandbox:github-token`, which [stores a token](#the-github-token) as the Unity Catalog secret `adb_ixian_forge.agent_secrets.github_credential`. Then [plan and apply the workspace root](../../infra/README.md#store-a-secret-for-cloud-agents), which lets `sp-cloud-agents` read it. Do this before the first full apply: the grant fails without the secret. To use another secret, name it at launch with `--github-secret <catalog>.<schema>.<secret>`. A missing secret doesn't stop the Host: only `git push` and `gh` fail, and they say why.

## Daily use

**If the sandbox is running, there is nothing to run.** Open the standing session [on the phone or a computer](#on-the-phone-or-a-computer) and send a task.

**If it has stopped, start a new one** from a laptop, at the repo root:

```sh
az login                                      # only if the login has expired
mise run agents:sandbox:secret -- --hours 8   # a new sign-in secret for the sandbox
mise run agents:sandbox:launch -- --hours 8   # starts the sandbox and waits for the Host
```

Use the same `--hours` for both, 1 to 24. The default is 4. The secret lasts an hour longer than that, so launch soon after renewing it.

**The first time only**, when `launch` has printed `Host online`, create the standing session and share it with yourself. It stays when the sandbox is replaced:

```sh
mise run agents:sandbox:session
```

**When `launch` has printed `Host online`** and there is a standing session, send a task. The laptop can be closed: the sandbox runs on Modal.

**When you're done**, the sandbox stops by itself after its `--hours`. To stop paying sooner, run `mise run agents:sandbox:stop`. Its files are lost either way, so have the agent push what you want to keep.

What the commands do:

- **`secret`** creates a short-lived OAuth secret for `sp-cloud-agents` and puts it in the Modal Secret `sp-cloud-agents-oauth`, in place of the old one. The value is never shown or written to disk. It also deletes the principal's expired Databricks secrets, and no others: a running sandbox may be using one. A running sandbox keeps the secret it started with.
- **`launch`** returns when this sandbox's Host is online as `sp-cloud-agents`, or fails with the reason. The server can call the Host of a sandbox you just replaced online for up to 90 seconds, and that doesn't count. Once the sandbox has started, it waits at most 10 minutes, also when Modal doesn't answer. Time the laptop sleeps counts. Building the image, if that changed, comes before that and isn't limited. If the sandbox already runs, it starts nothing and ignores the options, but still waits for the Host. A Host that comes online after the 10 minutes doesn't count: `launch` fails, and the sandbox is probably still running and costing money. Run `launch` again to check, or `stop` it.
- **`session`** shares the standing session, and creates it if there is none. It sends no message, so it makes no model call. Running it again is safe. Archived sessions and those of sub-agents don't count. If there are several, it lists them, and you choose with `-- --id <session ID>`.

These help in between:

```sh
mise run agents:sandbox:status
mise run agents:sandbox:logs -- --lines 300
mise run agents:sandbox:sessions                           # all of them, archived ones too
mise run agents:sandbox:delete-session -- <session ID>     # with its chat history, for good
mise run agents:sandbox:stop
```

The logs contain the workspace URL, so don't paste them anywhere public. The scripts keep the client secret out of them. `ug` prints the server's API errors as they are, so check those for a `Bearer` token before sharing a line.

### On the phone or a computer

Open the standing session in Omnigent and send it a task. The list hides shared sessions by default: open the filter menu and tick **Others** under **Owner**.

This was proven live on 2026-12-27. A task sent from the phone finished with both laptops off, also after 90 minutes idle. Another cloned a repo, committed, pushed and opened a PR, with the approvals answered from the phone. After the sandbox was replaced, the same session went on and still knew what it had done.

### Approvals

Codex's own sandbox has no network, so Codex asks before a command that needs it. Expect at least `git clone`, `git push` and `gh pr create`. Editing and committing need no approval. Codex may first try a command without asking, see it fail, and then ask.

Each request shows the command and a reason. An approved command runs once, outside Codex's sandbox. **Read it, approve it once, and don't choose the option that remembers it**: that also approves later commands that start the same way, such as any `git push`.

### Who the work looks like

Commits are by "ixian-forge Cloud Agent", at an address that can't exist. The push and the PR are the token owner's on GitHub, so the Operator's: only the commit's author is the agent.

Model calls are recorded as `sp-cloud-agents`, in the gateway's usage table (`system.ai_gateway.usage`) and in Unified Tracing.

## The GitHub token

```sh
mise run agents:sandbox:github-token                          # a token for 30 days
mise run agents:sandbox:github-token -- --days 7
mise run agents:sandbox:github-token -- --repo <owner>/<name>   # also check a repo; repeat it for more
```

GitHub has no API to create a personal access token, so the command opens GitHub's form with the name, expiry and permissions filled in: Contents and Pull requests, both read and write. It prints the link too. **Choose the repos there yourself**, under **Only select repositories**. Create the token, copy it, and paste it into the terminal, which doesn't show it.

Before storing the token, the command checks with GitHub that it works, whose it is and when it expires. With `--repo`, it also checks that the token can see that repo, and stores nothing if it can't. That doesn't prove it can push. For a public repo it proves nothing about your choice of repos, because any token can see those.

**To renew it**, run the command again before it expires. The secret is updated in place, so the grant stays and no apply is needed. A running sandbox uses the new token at the next git or `gh` command, if it was launched with this secret's name. Then delete the old token on GitHub.

### Your own gh login instead

```sh
mise run agents:sandbox:github-token -- --use-gh-token
```

This stores the token `gh` uses on the laptop, so there is nothing to create. **It is your own GitHub login.** Cloud Agents, and anything they run, can then read it and act as you, on every repo and with every permission it covers. It isn't limited to repos you choose, and it may have no expiry. The command says this too, shows the account and its scopes, and reads the token only after you type `yes`.

Prefer the fine-grained token. To go back to one:

1. Run `mise run agents:sandbox:github-token` and paste a fine-grained token. That replaces the stored one.
2. Revoke the `gh` token, because an agent may have kept a copy. `gh auth logout` on the same laptop does that in gh 2.106.0, and says if it couldn't. An older gh may only sign out locally: then revoke **GitHub CLI** on GitHub, under **Settings** > **Applications** > **Authorized OAuth Apps**.
3. Run `gh auth login` again on the laptop.

If `gh` uses a token you gave it yourself, such as `GH_TOKEN`, revoke that token instead.

## Replace the sandbox

Modal stops a sandbox after its `--hours`, 24 at most. Replacing it needs a laptop for now (#23). To replace one that still runs, for example to use a new image or other options:

```sh
mise run agents:sandbox:secret
mise run agents:sandbox:stop
mise run agents:sandbox:launch
```

The new sandbox is the same Host, with the same Host ID, so the standing session continues on it, with its chat history. **The files are gone**: `/root/work` starts empty. Have the agent push what matters, and tell it to clone again.

## What is in the sandbox

None of the Operator's Databricks, Azure or Modal credentials. The GitHub token is always the Operator's, and how much it opens depends on how it was stored:

- A fine-grained token opens only the chosen repos, for pushing and PRs.
- **With `--use-gh-token`, git and `gh` in the sandbox fetch the Operator's own GitHub login.** The agent can then do on GitHub whatever that login can.

The Operator's Omnigent user ID, an email address, is passed to `session` for the sharing. The secrets are:

| Secret | Where | Good for |
| --- | --- | --- |
| The OAuth client secret | `~/.databrickscfg`, and the sandbox's initial environment | Its lifetime, **even after the sandbox stops**, or until deleted |
| Databricks access tokens | Memory, and possibly tool caches | About an hour |
| The GitHub token, if there is one | Not stored. In the memory of the git or `gh` command that uses it | Until it expires or is revoked |

Anything the agent runs can read all of these and act as `sp-cloud-agents`: call the GPT models, read the secrets granted to it, and create notebooks, jobs and pipelines, which can cost money ([why](../../infra/README.md#what-cloud-agents-may-use)). It can reach any internet host.

`sp-cloud-agents` can't use the Operator's laptops: it was refused with a 403 when it tried to create a session on a Local Host (2026-12-27).

The scripts never print the GitHub token, and the credential helper gives it only to `https://github.com`. The agent can still reveal it, for example with `gh auth token`. What a command prints goes into the chat history and Unified Tracing. If that happens, revoke the token. A narrow scope and a short life are the real protection, and [your own `gh` login](#your-own-gh-login-instead) has neither.

Error messages from git and `gh` can include the workspace URL, so check what the agent writes in a public PR.

## Cost

Modal billed $0.38 for an hour at 2 CPUs and 4 GiB, idle or not. Always on, that is about $277 a month. Model usage is extra: Azure bills it, and the Unity Gateway budget doesn't cap it (ADR-0007). `stop` ends the sandbox's cost.

## Troubleshooting

| What you see | What to do |
| --- | --- |
| `launch` says the sandbox stopped before the Host was online | Look at `agents:sandbox:logs`. Often the sign-in secret has expired: run `agents:sandbox:secret`, then launch again |
| `launch` times out | The last reason is in the error. Look at the logs, then stop the sandbox or run `launch` again to keep waiting |
| `no Modal Secret sp-cloud-agents-oauth` | Run `agents:sandbox:secret` |
| `secret` fails to create the Databricks secret | Databricks allows five for each principal. The message says how many there are; [delete](#remove-it-all) one that nothing uses. The old Modal Secret still works until it expires |
| `secret` fails to store it in Modal | It tries to delete the new Databricks secret, and says whether that worked. If it didn't, nothing uses that secret, and it expires by itself. Run `secret` again before the next launch |
| `ug configure` errors in the logs | The Host runs, but Codex has no models. [Check the access](../../infra/README.md#check-the-access) |
| git or `gh` can't read the GitHub token | The secret is missing, or `sp-cloud-agents` has no `READ SECRET` on it. [Store it, then apply](../../infra/README.md#store-a-secret-for-cloud-agents) |
| GitHub refuses a push or a PR | The token has expired, or doesn't cover that repo or permission. [Renew it](#the-github-token). Pushing changes to workflow files needs the Workflows permission, which the form doesn't fill in |
| `github-token` fails to store the token | It may have been stored all the same. Run it again. If you don't, and you made the token for this, revoke it on GitHub |
| `this sandbox's Host isn't connected to the server` | Normal for a few minutes after a launch. If it stays, look at the logs. It relies on the lines `omni host` 0.27.0 writes to its log, so check it after updating Omnigent |
| The session isn't on the phone | Set the filter to **Owner** > **Others**, and run `agents:sandbox:session` again |
| The app says "The session is offline. Reconnect it to send." | The sandbox has stopped. [Start a new one](#daily-use), then send the message in the same session |
| `this Host has several sessions` | Choose one with `--id`, or delete the others |

## Remove it all

Keep this order: only `sp-cloud-agents` can delete its sessions, so that comes first, while the sandbox runs. If it doesn't, renew the secret and launch it with `--hours 1`.

1. Delete each session that `sessions` lists. This deletes the chat history for good:

   ```sh
   mise run agents:sandbox:sessions
   mise run agents:sandbox:delete-session -- <session ID>
   ```
2. Stop the sandbox and the Modal App, and delete the Modal Secret:

   ```sh
   mise run agents:sandbox:stop
   uvx modal app stop ixian-forge
   uvx modal secret delete sp-cloud-agents-oauth
   ```
3. Delete the Databricks secrets, each one that the list shows:

   ```sh
   SP_ID=$(databricks account service-principals list -p adb-pablordoricaw-account \
     --filter 'displayName eq "sp-cloud-agents"' -o json | jq -r '.[0].id')
   databricks account service-principal-secrets list "$SP_ID" -p adb-pablordoricaw-account
   databricks account service-principal-secrets delete "$SP_ID" <secret ID> -p adb-pablordoricaw-account
   ```
4. Revoke the agents' GitHub token on GitHub, if there is one. Then remove its grant from Terraform, apply, and delete the Unity Catalog secret.
5. To take away the access of `sp-cloud-agents` too, see [Revoke them](../../infra/README.md#revoke-them).

Omnigent 0.27.0 has no call to delete a Host, so the server keeps an offline entry that only `sp-cloud-agents` sees.
