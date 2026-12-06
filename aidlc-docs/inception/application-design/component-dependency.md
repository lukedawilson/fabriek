# Unit 14 Component Dependency - Public Backend Plugin API

**Status:** GENERATED - AWAITING APPROVAL (2026-12-06)

## Allowed dependencies

| From | May import | Must not import |
|---|---|---|
| `fabriek.plugin` | Standard library only | `fabriek.core`, `fabriek.engine`, `fabriek.backends`, `fabriek.viz`, `fabriek.reporting` |
| Plugin packages | `fabriek.plugin` and their own dependencies | `fabriek.core`, `fabriek.engine`, `fabriek.backends` |
| `fabriek.core` | `fabriek.plugin` public types | `fabriek.engine`, `fabriek.backends`, `fabriek.viz` |
| `fabriek.engine` | `fabriek.core`, `fabriek.plugin` | A concrete backend outside `compose.py` and `cli.py` |
| `fabriek.backends.docker` | `fabriek.core`, `fabriek.plugin` | `fabriek.engine`, `fabriek.viz` |
| `fabriek.plugins.local` | `fabriek.plugin` | `fabriek.core`, `fabriek.engine` |
| `tests.plugin_contract` | `fabriek.plugin` and test tools | Production internals as a shortcut |

## Rules

1. The public plugin package is self-contained. It must not import Fabriek internals.
2. Plugins import only `fabriek.plugin`. The loader audits static imports and literal dynamic imports.
3. Core may import public plugin types. Plugins never import core.
4. Engine composition and CLI are the only engine modules that may import a concrete backend.
5. Docker and the bundled local plugin implement the same public provider and session protocols.
6. The conformance seam accepts any provider; it does not import a concrete backend.
7. Contract tests fail the release if the public import surface, signatures, value fields, error taxonomy, version constants, or serialization shape changes unexpectedly.

## Dependency direction

```text
plugin packages -> fabriek.plugin
fabriek.core -> fabriek.plugin
fabriek.engine -> fabriek.core, fabriek.plugin
fabriek.engine.compose/cli -> concrete backends
fabriek.backends.docker -> fabriek.core, fabriek.plugin
fabriek.plugins.local -> fabriek.plugin
```

The arrows point from dependent to dependency. No arrow points from `fabriek.plugin` back into Fabriek.
