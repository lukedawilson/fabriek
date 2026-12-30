# Actions, tools, and loaders

An extension is a Python class that adds something to fabriek:

| You want to | Add | Runs |
| --- | --- | --- |
| Reuse a script as a step | [An action](#custom-actions) | In the sandbox |
| Give agents a new ability | [A tool](#custom-tools) | **On your machine** |
| Read tasks from somewhere other than a Markdown file | [A document loader](#document-loaders) | On your machine |
| Run steps somewhere other than Docker | [A backend plugin](plugin-api.md) | Wherever the plugin does |

## Loading an extension

Put the module in `~/.fabriek/extensions/`, or install it next to fabriek:

```bash
pipx inject fabriek my-extension
```

Then list it as `module:Class`:

```yaml
extensions:
  - team_checks:TeamChecks
```

Extensions run with your permissions, so fabriek refuses to load one from inside
the repo, where an agent could change it. Everyone who runs the pipeline needs
the extension installed.

## Custom actions

An action is a shell script with a name:

```python
# ~/.fabriek/extensions/team_checks.py
class TeamChecks:
    name = "team-checks"

    def register(self, registry):
        registry.add_sandbox_action(
            "require-changelog",
            "grep -q '^## {version}$' CHANGELOG.md")
```

Use it as a step:

```yaml
- name: changelog
  action: require-changelog
  params: { version: "2.4.0" }
  mounts: [{ path: ., mode: ro }]
  on_pass: commit
  on_fail: { goto: dev, retry: true }
```

- The action passes if the script exits with code 0.
- `{name}` is replaced by the value in `params:`, and `{subject}` by the run's
  subject. A missing value is an error. Write `{{` and `}}` for literal braces.
- Values are put into the script as they are, without quoting. Do not pass text
  that you do not control.
- An action can use `mounts:`, `network:`, and `egress:`, but not `secrets:`. Use
  a command step if it needs a secret.

## Custom tools

A tool gives agents an ability besides the terminal. Tools are classes from the
[OpenHands SDK](https://github.com/OpenHands/software-agent-sdk):

```python
class TeamTools:
    name = "team-tools"

    def register(self, registry):
        from team_tools.ticket import TicketTool
        registry.add_tool("ticket", TicketTool)
```

Then list it in the agent's prompt file:

```markdown
---
name: dev
tools: [terminal, ticket]
---
```

**A tool runs on your machine, outside the sandbox, with your permissions.** The
agent chooses its input. Check that input as you would a request from a
stranger, and keep each tool narrow: "read one ticket by number" rather than
"call this URL".

Names must be unique. Fabriek refuses to replace an existing tool.

## Document loaders

A loader turns a command-line flag into the text that agents receive. `--plan`
is a loader. To add one:

```python
# ~/.fabriek/extensions/tickets.py
import json
from pathlib import Path

from fabriek.plugin import DocumentLoaderRegistry


class TicketLoader:
    name = "ticket"
    defaultable = False

    def add_cli_args(self, parser, *, multi=False):
        parser.add_argument("--ticket", default=None,
                            action="append" if multi else "store")

    def resolve(self, args):
        ticket = json.loads(Path(args.ticket).read_text(encoding="utf-8"))
        text = f"# {ticket['title']}\n\n{ticket['body']}\n"
        return {"ticket.md": text}, f"ticket {ticket['id']}"


class Tickets:
    name = "tickets"

    def register(self, registry: DocumentLoaderRegistry):
        registry.add_document_loader(TicketLoader())
```

`resolve` returns the documents, by name, and a subject. The subject appears in
the live view and in the commit message.

To let the flag be repeated for several runs at once, the loader also needs
`fanout_entries`. [Backend plugins](plugin-api.md#document-loaders) describes
the full interface.
