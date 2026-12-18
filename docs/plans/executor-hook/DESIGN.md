# Executor Hook Design

**Status:** Confirmed 2026-12-18
**Consultation:** skipped - this is the library part of the Refract design `refract/docs/plans/remote-target-execution/DESIGN.md`, consulted by advise job d4abf366 and approved by the user.

## Purpose

Let a caller run a driver's launch somewhere other than a local child process, such as a remote host over SSH, while the library still builds argv and parses and classifies the event stream.

## Users and Success Criteria

Users: Refract, which adds remote targets.

1. `run()` and `check()` accept an optional `executor`. Without it, behavior is unchanged.
2. With an executor, the library never resolves, stats, or spawns the CLI locally. The executor resolves the executable name and runs the launch.
3. argv[0] is the exact string the executor's `which` returned, on every client OS.
4. The executor receives argv, stdin, env, cwd, the local temp directory that `launch()` wrote, read-back paths, timeouts, and the line limit. It returns the transport outcome and the read-back bytes.
5. Event parsing, classification, and results are identical for the same lines from a local transport and from an executor.

## Constraints, Invariants, and Non-Goals

- Public API stays backward compatible. The new names are exported from `coding_agent_cli`.
- With an executor, `CliDriver._post_exit_read_back` is skipped, so Codex optional context telemetry from rollout files is absent. Documented.
- With an executor, `check()` does not use the local `(path, mtime)` cache. The caller caches.
- Non-goal: an SSH executor in the library. Refract owns it.

## Chosen Approach

A `typing.Protocol` named `Executor` with `which` and `run`. `run` gets an `ExecSpec` and returns an `ExecOutcome`, which is the current `TransportOutcome` made public plus `read_back`. The local path through `run_transport` is unchanged when no executor is given.

Rejected: an argv-prefix option on `Request` (cannot carry temp files, read-back, or remote cancellation); exposing `run_transport` for monkeypatching (not an API).

## Architecture and Data Flow

`api.run(req, executor=...)` -> `CliDriver.run` -> `executor.which(name, env)` -> `launch(req, exe, tmp)` with a local temp dir -> `executor.run(spec, on_line, cancel=..., on_spawn=...)` -> lines go to the parser as today -> `ExecOutcome.read_back` feeds `parser.finish`.

## Errors and Edge Cases

- `which` returns None: `MISSING_CLI`, as for a local miss.
- An executor that raises: classified as a spawn failure with the exception text.

## Migration

n/a. Additive API.

## Testing

A fake executor in tests records the spec and replays fixture lines. Tests prove argv[0], stdin, env, cwd, tmp, read-back, and identical results against the local path for each driver fixture.

## Risks and Open Questions

1. Drivers that convert `exe` with `Path` would mangle a POSIX path on a Windows client. The phase checks each driver.
