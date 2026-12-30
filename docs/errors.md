# Error codes

Errors from the sandbox start with `AE-SBX`. For anything else, run
`fabriek doctor`, or see [Troubleshooting](setup.md#5-troubleshooting).

## Starting up

| Code | What happened | What to do |
| --- | --- | --- |
| `AE-SBX-001` | The `docker` command was not found | Install a Docker engine, or add it to your `PATH` |
| `AE-SBX-002` | Docker is not running | Start it |
| `AE-SBX-003` | Docker is too old | Upgrade to Engine 24 (API 1.43) or newer |
| `AE-SBX-004` | Docker is using Windows containers | Switch Docker Desktop to Linux containers |
| `AE-SBX-005` | No image is set | Set `isolation.image:` or `FABRIEK_DEV_IMAGE` |
| `AE-SBX-006` | The image could not be downloaded | Check your connection, and your login if the registry is private |
| `AE-SBX-007` | The image does not match its digest | Do not ignore this. Pull it again. If it still fails, the image has changed since it was pinned. |

## During a step

| Code | What happened | What to do |
| --- | --- | --- |
| `AE-SBX-008` | A step tried to change git history | Remove the git command. To allow it, set `isolation.allow_git_mutations: true`. |
| `AE-SBX-009` | A `setup:` command failed | Read the output shown with the error |
| `AE-SBX-010` | A container could not start or run a command | Read the Docker error shown with it |
| `AE-SBX-012` | Docker stopped during the run | Start it, then resume the run |
| `AE-SBX-019` | Docker reported an internal failure | Check `docker info` and `docker system df`. A full disk is a common cause. |

## Networked steps

| Code | What happened | What to do |
| --- | --- | --- |
| `AE-SBX-013` | The networked container could not start | Read the Docker error shown with it |
| `AE-SBX-017` | The step's copy of the repo was not ready | Usually follows an earlier error. Fix that one first. |
| `AE-SBX-018` | The network proxy stopped, so the step was refused | Resume the run. If it happens again, check Docker's memory. |
| `AE-SBX-020` | The network proxy did not start | Read the Docker error shown with it, such as "Address already in use" |
| `AE-SBX-021` | The run's private network could not be set up | Remove unused networks with `docker network prune`, then try again |

## Exit codes

| Code | Meaning |
| --- | --- |
| `0` | The run passed |
| `1` | The run failed, or could not start |
| `2` | The command was used incorrectly, or a plan or pipeline was not found |
