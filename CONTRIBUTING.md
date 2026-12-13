# Contributing

- **Read [AGENTS.md](AGENTS.md) first** - it is the instruction set for both
  human and agent contributors.
- Development is structured by **AI-DLC** - the lifecycle workflow in
  `.aidlc/aidlc-rules/aws-aidlc-rules/` with working docs in `aidlc-docs/`.
  The bundled document loader autodetects the current unit via
  `--aidlc-unit`, or loads any plan with `--plan`.
- OpenCode commands over the workflow: `/unit-status`, `/epic-status`,
  `/ticket-details`, `/update-subtask`, `/apply-aidlc-patches`, and more.
- Working extension samples (actions, tools, document loaders) ship as
  `tests/sample_ext.py`.
- The local development environment is documented in
  [docs/development.md](docs/development.md).

## License and contributions

Fabriek is licensed under the Apache License 2.0. Contributions are accepted
under the [Contributor License Agreement](CLA.md), which grants the project
owner a broad license to your contribution while you keep your copyright.

Every contribution must be your original work, or work you have the right to
submit. If your employer owns the rights to work you create, you need your
employer's permission before contributing.

Sign the CLA on your first pull request by commenting with the exact text:

```text
I have read the CLA and I sign it
```
