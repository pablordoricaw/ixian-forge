---
status: accepted
---

# A self-managed Modal sandbox is the Sandbox Host

Cloud Agents run in a Modal sandbox that this repo starts itself (`agents/modal-sandbox-host`), because Databricks Sandbox isn't available to the workspace yet (#12). The hosted Omnigent server stays: the sandbox runs `omni host` against it, so Local and Cloud Agents are in one place. The server's own managed sandboxes are off, so it can't start one for us.

The Host belongs to `sp-cloud-agents`, never to the Operator (ADR-0002). Only a Host's owner can start sessions on it. So `sp-cloud-agents` creates one standing session and shares it with the Operator as an editor, and the Operator works through that, from the phone too.

The sandbox signs in with a short-lived OAuth secret of `sp-cloud-agents`, renewed by hand with one command. Signing in with Modal's identity token instead would store no secret, but the token lasts 48 hours and Databricks accepts at most 24 (refused 2026-12-27).

## Considered Options

- **Wait for Databricks Sandbox**: rejected. It has no date for this workspace.
- **The Host as the Operator**: rejected. The Operator could start sessions on it directly, but everything the agent runs could then act as the workspace and account admin.
- **A self-hosted Omnigent server** that manages its own sandboxes: rejected. It is one more service to run and secure, and the Local Hosts already use the hosted one.

## Consequences

- Modal stops a sandbox after 24 hours at most, and only a laptop can start the next one (#23). The replacement has the same Host ID, so the standing session continues, but the files are lost.
- It costs $0.38 an hour at 2 CPUs and 4 GiB, about $277 a month if it is always on. Model usage is extra.
- The agent can read its sign-in secret and use it elsewhere until it expires. What limits the damage is the secret's lifetime, an hour more than the sandbox's, and the few grants of `sp-cloud-agents`.
- The agent can also read the GitHub token it pushes with, which is the Operator's. A fine-grained token limits that to chosen repos and a few permissions, until it expires. The Operator can store their own `gh` login instead (`--use-gh-token`). Then the agent can act as the Operator on GitHub, wherever that login reaches, and none of the limits above apply there. So it asks for a confirmation, and isn't the default.
- Work the Operator asks for is recorded as `sp-cloud-agents`, not as the Operator, in usage and traces.
- Revisit when Databricks Sandbox reaches the workspace, or when Modal's identity tokens last 24 hours or less, which would remove the secret.
