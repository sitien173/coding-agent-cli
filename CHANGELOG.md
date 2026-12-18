# Changelog

## [0.4.0](https://github.com/sitien173/coding-agent-cli/compare/v0.3.0...v0.4.0) (2026-12-18)


### Features

* add an executor hook that runs launches outside a local child process ([#11](https://github.com/sitien173/coding-agent-cli/issues/11)) ([67a4d55](https://github.com/sitien173/coding-agent-cli/commit/67a4d55541e8e78945b3025633fddbf1e12a48b9))

## [0.3.0](https://github.com/sitien173/coding-agent-cli/compare/v0.2.3...v0.3.0) (2026-12-11)


### Features

* **drivers:** report context_used for the codex and agy drivers ([#9](https://github.com/sitien173/coding-agent-cli/issues/9)) ([f1d4d7f](https://github.com/sitien173/coding-agent-cli/commit/f1d4d7f30535acb3a2591cfe23259c84f6eb735a))

## [0.2.3](https://github.com/sitien173/coding-agent-cli/compare/v0.2.2...v0.2.3) (2026-11-22)


### Bug Fixes

* pair tool start and completion events in claude and agy drivers ([#4](https://github.com/sitien173/coding-agent-cli/issues/4)) ([c7e8d53](https://github.com/sitien173/coding-agent-cli/commit/c7e8d53f5fdaaa3df6673f500f15c4ee6f0ebacb))

## [0.2.2](https://github.com/sitien173/coding-agent-cli/compare/v0.2.1...v0.2.2) (2026-11-15)


### Bug Fixes

* **agy:** classify slash-command rejection as request_fatal ([3c8b94a](https://github.com/sitien173/coding-agent-cli/commit/3c8b94aa7bb0bbf4e7a43b28c172d2336e6c263d))
* **agy:** send the prompt on stdin to remove the 100 KiB limit ([e1ddf81](https://github.com/sitien173/coding-agent-cli/commit/e1ddf816267cb52543fed6c52495999148eaa52c))

## [0.2.1](https://github.com/sitien173/coding-agent-cli/compare/v0.2.0...v0.2.1) (2026-11-15)


### Bug Fixes

* **codex:** place options before the resume subcommand ([f401d23](https://github.com/sitien173/coding-agent-cli/commit/f401d2379c008f95a4a51268c1734b81f769ace3))

## [0.2.0](https://github.com/sitien173/coding-agent-cli/compare/v0.1.0...v0.2.0) (2026-11-14)


### ⚠ BREAKING CHANGES

* rebuild on public CliDriver API with recorded CLI fixtures

### Features

* rebuild on public CliDriver API with recorded CLI fixtures ([3a5de96](https://github.com/sitien173/coding-agent-cli/commit/3a5de960c13d4da99791d02f3ef28cfc61671713))


### Bug Fixes

* **scripts:** narrow recorder process-group kill so pyright passes on Windows ([b1dd2a0](https://github.com/sitien173/coding-agent-cli/commit/b1dd2a00d098220c316945091fc568f7dfb63da3))

## 0.1.0

First release. Extracted from the CLI-driver layer of Refract.

- `run`, `stream`, `run_sync`, and `check` entry points for running coding-agent CLIs from Python.
- Typed events with a strictly increasing `sequence`, ending with exactly one `RunCompleted`.
- A classified `Result` with `Outcome` and `Diagnostic`.
- Built-in drivers for `claude`, `pi`, `codex`, and `agy`, and a `DriverRegistry` for custom drivers.
- Process-tree cleanup on completion, cancel, timeout, and callback failure.
- No permission or approval flag is ever added; callers pass them through `args`.
