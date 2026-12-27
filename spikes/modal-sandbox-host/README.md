# Modal Sandbox Host (spike)

A throwaway experiment for [#20](https://github.com/pablordoricaw/ixian-forge/issues/20): a self-managed Modal sandbox that runs `omni host` against the workspace's Omnigent server, signed in as `sp-cloud-agents`. It is outside the Terraform on purpose. **Only sign-in and the sandbox's start have worked live** (2026-12-27), with the OAuth secret. Federation failed, and Omnigent refused `sp-cloud-agents` while it had only Consumer access ("This API is disabled for users without the workspace-access entitlement"). The rest has run only against a fake workspace; see [what is unproven](#unproven-until-a-live-run).

| File | What it is |
|---|---|
| [launch.py](launch.py) | Runs on a Local Host: starts, checks and stops the sandbox |
| [Dockerfile](Dockerfile) | Omnigent's host image, pinned to 0.27.0, plus `ug`, the Databricks CLI and `databricks-sdk` |
| [sandbox_host.py](sandbox_host.py) | The sandbox's main process: signs in, sets up Codex, then becomes `omni host` |
| [ug](ug) | Wrapper that gives `ug` a token for a service principal |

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

Omnigent 0.27.0 has no CLI command for sharing. The script uses the documented REST call, `PUT /v1/sessions/{id}/permissions` with level 2 (edit).

## What is in the sandbox

No Operator credential. The Operator's Omnigent user ID, an email address, is passed to `session` for the grant. The secrets are:

| Secret | Where | Good for |
|---|---|---|
| Modal identity token (federation) | `~/.cloud-agent/modal-identity-token`, and the sandbox's initial environment | 48 hours, **even after the sandbox stops**, until the policy is deleted |
| OAuth client secret (fallback) | `~/.databrickscfg`, and the sandbox's initial environment | The lifetime set above, or until deleted |
| Databricks access tokens | Memory, and possibly tool caches | About an hour |

Anything the agent runs can read all of these and act as `sp-cloud-agents`. Egress is open.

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

A stopped App doesn't come back. The next `policy` or `launch` makes a new one with a new ID, which needs a new policy. Omnigent 0.27.0 has no call to delete a Host, so the server keeps an offline entry that only `sp-cloud-agents` sees.

## Unproven until a live run

- The hosted Omnigent server accepts a service principal once it has Workspace access, and keeps the Host connected past the first hour
- `sp-cloud-agents` can read the published Coding Agent Configuration, so that `ug configure` works
- `sp-cloud-agents` can list the GPT models in `system.ai`. If it sees none, `ug` says Codex's "gateway endpoint" is unavailable, whatever the grants on our own models
- Codex gets its tokens through the `ug` wrapper inside an Omnigent session
- An editor can send messages from the mobile app, and Codex's approval prompts can be answered there

## Next steps, not part of this

Replacing the sandbox on a schedule without a laptop, the agent GitHub credential and PR flow, and any Terraform.
