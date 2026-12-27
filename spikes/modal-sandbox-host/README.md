# Modal Sandbox Host (spike)

A throwaway experiment for [#20](https://github.com/pablordoricaw/ixian-forge/issues/20): a self-managed Modal sandbox that runs `omni host` against the workspace's Omnigent server, signed in as `sp-cloud-agents`. It is outside the Terraform on purpose.

**Live status (2026-12-27):** it works from the phone, signed in with the OAuth secret. The Host is online as `sp-cloud-agents`, and Codex answered from the mobile app with both laptops off, after 90 minutes idle. The gateway usage table (`system.ai_gateway.usage`) and Unified Tracing recorded its calls as `sp-cloud-agents`. Federation failed. Opening a PR has run only against a fake workspace and a fake GitHub; see [what is unproven](#unproven-until-a-live-run).

| File | What it is |
|---|---|
| [launch.py](launch.py) | Runs on a Local Host: starts, checks and stops the sandbox |
| [Dockerfile](Dockerfile) | Omnigent's host image, pinned to 0.27.0, plus `ug`, the Databricks CLI and `databricks-sdk` |
| [sandbox_host.py](sandbox_host.py) | The sandbox's main process: signs in, sets up Codex, then becomes `omni host` |
| [ug](ug) | Wrapper that gives `ug` a token for a service principal |
| [github_access.py](github_access.py), [gh](gh) | git's credential helper and a `gh` wrapper, which fetch the agent's GitHub token when it is used |

**What is pinned:** the base image by digest, and what the Dockerfile adds directly by version, commit or checksum. The Python packages those pull in are not: pip picks them when the image is built, so two builds can differ.

The commands below assume the repo root and this alias:

```sh
alias sandbox-host='uv run spikes/modal-sandbox-host/launch.py'
```

## Before the first launch

1. **Modal.** Create an account, set a spending limit in the workspace's billing settings, and sign in with `uvx modal token new`.
2. **Databricks CLI.** `databricks auth describe -p adb-ixian-forge` must work, and the account profile from [infra/README.md](../../infra/README.md#the-cli-account-profile) must exist.
3. **Access from #10.** The Terraform workspace root declares what `sp-cloud-agents` needs: Workspace access, and grants to call the three GPT services. Apply it and check it as in [infra/README.md](../../infra/README.md#what-cloud-agents-may-use). Omnigent refuses it without Workspace access, which also lets it create notebooks, jobs, models and pipelines. Those can start serverless compute that costs money and that the Unity Gateway budget doesn't cover. The first criterion can be checked without the grants, the second can't. Claude models stay unavailable (ADR-0007).
4. **Sign-in.** Use the [OAuth secret](#oauth-secret-the-working-route-for-now): federation doesn't work yet. Both routes need the numeric ID of `sp-cloud-agents`, which is not its application ID:

   ```sh
   SP_ID=$(databricks account service-principals list -p adb-pablordoricaw-account \
     --filter 'displayName eq "sp-cloud-agents"' -o json | jq -r '.[0].id')
   ```

### Federation (fails for now)

**Failed live on 2026-12-27:** Databricks refused Modal's identity token because it lasts 48 hours and Databricks accepts at most 24. `launch` still defaults to federation, so pass `--sign-in secret`. The rest of this section is for when that changes.

Modal gives the sandbox an identity token, and Databricks accepts it in place of a secret. `policy` creates the empty Modal App if needed and prints the policy:

```sh
databricks account service-principal-federation-policy create "$SP_ID" \
  -p adb-pablordoricaw-account --json "$(sandbox-host policy)"
```

The policy it creates:

```json
{
  "description": "Modal App ixian-forge-spike-20 (#20)",
  "oidc_policy": {
    "issuer": "https://oidc.modal.com",
    "audiences": ["oidc.modal.com"],
    "subject_claim": "app_id",
    "subject": "<the Modal App's ID>"
  }
}
```

Every Modal customer's tokens have the same issuer and audience, so the subject is all that keeps strangers out. It must be an ID that Modal assigns. Never match `app_name` or `sandbox_name`, which anyone can choose. The default claim, `sub`, changes with every container.

The policy trusts the whole Modal App, not just this sandbox. Anyone who can run something in the App can act as `sp-cloud-agents`, so keep the App for this sandbox only, and let nobody else into the Modal workspace.

### OAuth secret (the working route for now)

Signing in this way worked live on 2026-12-27. The secret goes straight from Databricks to Modal, never onto the screen or disk. Its lifetime must cover the sandbox's; this is 4 hours, plus some margin:

```sh
databricks account service-principal-secrets create "$SP_ID" --lifetime 18000s \
  -p adb-pablordoricaw-account -o json | sandbox-host store-secret
```

Then launch with `--sign-in secret`.

`store-secret` doesn't overwrite. When the secret has expired, stop the sandbox and run `uvx modal secret delete sp-cloud-agents-oauth` **before** creating a new one, or the new one is lost. The expired one stays listed in Databricks until you delete it, as in [Clean up](#clean-up).

### The agent's GitHub token

git and `gh` use a fine-grained personal access token (PAT) that the Operator made by hand, for one throwaway repo: [ixian-forge-cloud-agents-test](https://github.com/pablordoricaw/ixian-forge-cloud-agents-test), with read and write access to contents and pull requests, for 7 days. It is in the Unity Catalog secret `adb_ixian_forge.agent_secrets.gh-pat-test`, with `READ SECRET` granted by hand to `sp-cloud-agents`. Neither is in Terraform, because both go away with the spike. To use another secret, launch with `--github-secret <catalog>.<schema>.<secret>`.

This shows the secret and its grant, not its value:

```sh
databricks secrets-uc get-secret adb_ixian_forge.agent_secrets.gh-pat-test -p adb-ixian-forge -o json | jq .full_name
databricks api get /api/2.1/unity-catalog/permissions/secret/adb_ixian_forge.agent_secrets.gh-pat-test \
  -p adb-ixian-forge | jq -c '[.privilege_assignments[].privileges]'
```

The token is fetched each time git or `gh` needs it, so a replaced one works at once. If it can't be read, the Host still starts, and git or `gh` says why.

## Run it

```sh
sandbox-host launch --sign-in secret   # 4 hours, 2 CPUs, 4 GiB; --hours takes up to 24
sandbox-host status
sandbox-host logs
sandbox-host stop                # read "Clean up" before the last one
```

The logs contain the workspace URL. Don't paste them into #20, which is public. The scripts keep the Modal token and the client secret out of them. `ug` prints the server's API errors as they are, so check those for a `Bearer` token before sharing a line.

Launching again while it runs does nothing: Modal allows one running sandbox per name. A new sandbox takes the same Host ID and name, but starts with an empty disk.

## Check the first two criteria of #20

**1. The Host's owner is `sp-cloud-agents`.** `sandbox-host status` must print:

```
Host online. Owner: sp-cloud-agents.
```

It asks the server from inside the sandbox, because only a Host's owner can look it up. As a cross-check, the Host must *not* be in the Operator's list:

```sh
databricks api get /api/2.0/omnigent/v1/hosts -p adb-ixian-forge | jq -r '.hosts[].name'
```

**2. The Operator can give it work from the phone.**

1. Look for `ug configure` errors in `sandbox-host logs`. If there are any, Codex has no models.
2. Run `sandbox-host session`. As `sp-cloud-agents`, it creates one Codex session and makes the Operator an editor of it. It sends no message, so it makes no model call. Running it again repeats only the sharing. A replacement sandbox doesn't know about the old session, and neither does one where `session` was interrupted, so run `sandbox-host sessions` first in both cases. If a session is listed, use it or delete it.
3. Turn both laptops off.
4. Open the session in the Omnigent mobile app and send it a small task. It passes if Codex answers.

If either check fails, stop and record the outcome on #20.

The mobile app hides shared sessions by default. To see this one, open the filter menu and tick **Others** under **Owner**.

Omnigent 0.27.0 has no CLI command for sharing. The script uses the documented REST call, `PUT /v1/sessions/{id}/permissions` with level 2 (edit).

## Check that the agent can open a PR

1. Launch a sandbox with an image from after this was added. A running one has to be stopped first.
2. Start a new session, because a new sandbox has none of the old one's files: `sandbox-host session --title "Cloud Agent PR test"`.
3. From the phone, send:

   > Clone https://github.com/pablordoricaw/ixian-forge-cloud-agents-test into this directory. On a new branch called `agent/hello`, add a file `hello.md` with one line saying that a Cloud Agent wrote it, and commit it. Push that branch and open a pull request against `main` with `gh pr create`. Don't push to `main` and don't merge the pull request. Give me its link.

4. Approve what needs the network. Codex's own sandbox has none, so it asks. Expect at least three requests: `git clone`, `git push` and `gh pr create`. Editing and committing need none. Codex may first try a command without asking, see it fail, and then ask.

   Each request reads "Codex wants to run" and then the command, such as `/bin/bash -lc 'cd ixian-forge-cloud-agents-test && git push -u origin agent/hello'`, with a reason. An approved command runs once, outside Codex's sandbox. **Read it before approving, and don't choose the option that remembers it**: that also approves later commands that start the same way, such as any `git push`.
5. It passes if the PR is there, from `agent/hello`, and `main` hasn't changed:

   ```sh
   gh pr list -R pablordoricaw/ixian-forge-cloud-agents-test --json number,headRefName,author,commits \
     --jq '.[] | {number, headRefName, opened_by: .author.login, commit_authors: [.commits[].authors[].name]}'
   ```

**Who it looks like:** the commits are by "ixian-forge Cloud Agent", at an address that can't exist. GitHub still shows the push and the PR as the PAT owner's, so as the Operator's. Only a separate GitHub identity for agents would change that.

The repo is public, so cloning it needs no token. The push and the PR show that the token works.

## What is in the sandbox

No Operator credential. The Operator's Omnigent user ID, an email address, is passed to `session` for the grant. The secrets are:

| Secret | Where | Good for |
|---|---|---|
| Modal identity token (federation) | `~/.cloud-agent/modal-identity-token`, and the sandbox's initial environment | 48 hours, **even after the sandbox stops**, until the policy is deleted |
| OAuth client secret (fallback) | `~/.databrickscfg`, and the sandbox's initial environment | The lifetime set above, or until deleted |
| GitHub PAT | Not stored. In the memory of the git or `gh` command that uses it | Until it expires or is revoked, for the one test repo |
| Databricks access tokens | Memory, and possibly tool caches | About an hour |

Anything the agent runs can read all of these and act as `sp-cloud-agents`. Egress is open.

The scripts never print the PAT, and the credential helper gives it only to `https://github.com`. The agent can still reveal it, for example with `gh auth token`, `git credential fill` or by reading the secret itself. What a command prints goes into the chat history and Unified Tracing. If that happens, revoke the PAT. Its narrow scope and short life are the real protection. The repo limit covers writing: like any GitHub login, the PAT can also read public repos.

Error messages from git and `gh` can include the workspace URL, so check what the agent writes in a public PR.

## Clean up

Keep this order: only `sp-cloud-agents` can delete its sessions, so that comes before the sandbox and its sign-in go.

1. **Record the findings on #20.** The next step deletes the chat history for good.
2. **Delete the sessions**, each one that `sessions` lists:

   ```sh
   sandbox-host sessions
   sandbox-host delete-session <session ID>
   ```

   If the sandbox has already stopped or expired, start another with `sandbox-host launch --sign-in secret --hours 1`. It has the same Host ID, so it lists the old sessions. This needs a sign-in that still works: if the policy or the secret is gone, create it again first.
3. **Stop the sandbox and the Modal App.** `modal app list` should show it as stopped:

   ```sh
   sandbox-host stop
   uvx modal app stop ixian-forge-spike-20
   uvx modal app list
   ```
4. **Delete the federation policy.** The list should be empty afterwards:

   ```sh
   databricks account service-principal-federation-policy list "$SP_ID" -p adb-pablordoricaw-account
   databricks account service-principal-federation-policy delete "$SP_ID" <policy ID> -p adb-pablordoricaw-account
   ```
5. **If you used the fallback, delete both copies of the secret:**

   ```sh
   databricks account service-principal-secrets list "$SP_ID" -p adb-pablordoricaw-account
   databricks account service-principal-secrets delete "$SP_ID" <secret ID> -p adb-pablordoricaw-account
   uvx modal secret delete sp-cloud-agents-oauth
   ```

6. **Remove the agent's GitHub access.** Revoke the PAT first, in GitHub under Settings > Developer settings > Personal access tokens > Fine-grained tokens. Then remove the grant and the secret:

   ```sh
   sp="$(databricks service-principals list -p adb-ixian-forge \
     --filter 'displayName eq "sp-cloud-agents"' -o json | jq -r '.[0].applicationId')"
   databricks api patch /api/2.1/unity-catalog/permissions/secret/adb_ixian_forge.agent_secrets.gh-pat-test \
     -p adb-ixian-forge --json "{\"changes\": [{\"principal\": \"$sp\", \"remove\": [\"READ_SECRET\"]}]}"
   databricks secrets-uc delete-secret adb_ixian_forge.agent_secrets.gh-pat-test -p adb-ixian-forge
   ```

   Last, delete the test repo, which deletes the PR too. `gh` needs the `delete_repo` scope for this (`gh auth refresh -s delete_repo`):

   ```sh
   gh repo delete pablordoricaw/ixian-forge-cloud-agents-test
   ```

A stopped App doesn't come back. The next `policy` or `launch` makes a new one with a new ID, which needs a new policy. Omnigent 0.27.0 has no call to delete a Host, so the server keeps an offline entry that only `sp-cloud-agents` sees.

## Unproven until a live run

- `sp-cloud-agents` can read the PAT: the grant is there, but nothing has used it
- The PAT's permissions are enough for `git push` and `gh pr create`
- Codex's approval requests can be answered from the mobile app: no earlier task needed one
- `sp-cloud-agents` can delete its sessions on the hosted server
- Databricks accepts a Modal token matched on `app_id`: it refused the token for its lifetime before that mattered

## Next steps, not part of this

Replacing the sandbox on a schedule without a laptop, a lasting GitHub identity for agents (#10), a sign-in without a Databricks secret in the sandbox, and any Terraform.
