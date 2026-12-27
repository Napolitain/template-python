# template-python

See [AGENTS.md](AGENTS.md) for the working, verification, performance and commit policies.
Project records: [decisions](docs/decisions.md), [architecture](docs/architecture.html) and
[security](docs/security.html). GitHub shows the HTML pages as source; open them from a checkout.

Minimal Python template: [uv](https://docs.astral.sh/uv/), [ruff](https://docs.astral.sh/ruff/), [ty](https://docs.astral.sh/ty/), [pytest](https://pytest.org), hooks via [prek](https://prek.j178.dev).

```sh
uv sync                              # create .venv with dev tools
prek install                         # install pre-commit + pre-push hooks
uv run pytest                        # run tests with coverage (terminal + coverage.xml)
prek run -a                          # pre-commit hooks
prek run -a --hook-stage pre-push    # pre-push hooks
```

- pre-commit: `ruff format`, `ruff check --fix` (unsafe fixes on, review the diff), `ty check --fix`
- pre-push: `ty check`, `pytest` with coverage gate

## Optional Linux permissions

Importing this library leaves the interpreter’s permissions unchanged. An
application that owns the process can opt in after required imports and before
starting workers. On x86-64 and AArch64 Linux the example asks Landlock to deny
new file access, execution and supported network operations. This includes later
imports that open files.

```python
from template.security import apply_restrictions

apply_restrictions()
```

Edit [the policy](src/template/security.py) for the application’s needs or omit
the call. Use `apply_restrictions(seccomp=True)` to also request a syscall
filter from the system’s `libseccomp.so.2`. No compiler is needed. Missing
support leaves the application running. Set `TEMPLATE_SECURITY_DIAGNOSTICS=1`
for status on stderr. Review [remaining access](docs/security.html#permissions).

Run the Linux checks in fresh interpreters. The second requires libseccomp.

```sh
uv run --frozen python tests/check_permissions.py
uv run --frozen python tests/check_permissions.py --seccomp
```

## Modern Python and idiomatic code

The template requires Python 3.15+; `.python-version` selects the 3.15 series and
Ruff targets `py315`. Python 3.15 is a stable release; see the
[official downloads](https://www.python.org/downloads/).

Ruff enables `UP` (modern Python), `SIM` (simplification), `PTH` (pathlib),
`C4` (comprehensions) and stable `FURB` (refurb) rules, alongside the existing
correctness, imports and complexity checks. These detect known patterns that can
use modern syntax, built-ins or standard-library APIs. Preview rules remain off.
See [Ruff's rule reference](https://docs.astral.sh/ruff/rules/) for individual rules.

The pre-commit hook applies available fixes, including unsafe fixes; review the
diff and rerun the hook after it changes files. Some suggestions require manual
changes, and linting does not find every possible standard-library replacement.

## Strict typing

ty has no rule against missing annotations and accepts untyped functions silently, so two
checks work together:

- Ruff's `ANN` rules require a type for every parameter and return value, in tests and tools
  too, and refuse `Any` (`ANN401`).
- `all = "error"` in `[tool.ty.rules]` turns on every ty rule, also those that are off by
  default. A new ty version can add rules, so expect new findings after an upgrade.

## Optional Nix shell

Installing the tools directly on NixOS (or another OS) remains supported. The
optional shell supports x86_64/aarch64 Linux and Apple Silicon macOS. With Nix
flakes enabled:

```sh
nix develop --command "$SHELL"       # keep your shell, aliases and prompt
# Or: nix develop                   # use Nix's default Bash shell
```

Then run the normal development commands in this README. Each template has its own
`flake.nix` and `flake.lock`, using `github:NixOS/nixpkgs/nixpkgs-unstable`.
To refresh to the latest unstable packages, run `nix flake update nixpkgs`,
then leave and re-enter the shell. Commit the updated lock file with your project.

The shell supplies Python 3.15 and uv, and disables uv's Python downloads so
`uv sync` uses the Nix interpreter. Project dependencies and checks remain in uv.

## Complexity

Ruff's `C901` check enforces a maximum McCabe cyclomatic complexity of 10 per
function, including tests and tools, in the existing pre-commit hook and CI.
Configure it in `[tool.ruff.lint.mccabe]` in `pyproject.toml`. Refactoring is manual.
Ruff does not provide a cognitive-complexity rule.

## Coverage

pytest-cov (branch coverage) runs with every `pytest`, and fails below 80% (`fail_under` in `[tool.coverage.report]`).

## Property-based testing

[Hypothesis](https://hypothesis.readthedocs.io) generates inputs and shrinks failures to a minimal case; see `tests/test_template.py`. It runs with `pytest`.

```python
@given(st.lists(st.integers()))
def test_sort_is_idempotent(xs: list[int]) -> None:
    assert sorted(sorted(xs)) == sorted(xs)
```

## Mutation testing

[mutmut](https://mutmut.readthedocs.io), on demand and weekly in CI (`.github/workflows/mutation.yml`); `tools/mutation.py` fails if any mutant survives (`mutmut run` itself always exits 0):

```sh
prek run --hook-stage manual mutmut --all-files
uv run mutmut browse    # inspect survivors
```

mutmut skips decorated functions (your code, not tests: `@given` tests are fine).

## Profile-guided optimization

There is no application-level instrumentation PGO, sampling/AutoFDO or Propeller
build mode for this pure-Python package. `uv build` builds a package distribution;
it does not compile the application's Python functions into a native executable
that can consume these profiles. pytest-cov data is not optimization training data.

CPython itself supports [PGO, LTO and optional BOLT when building the interpreter](https://docs.python.org/3.15/using/configure.html#performance-options).
Those optimize the interpreter and require a separate interpreter build/training
process; they are not flags to `uv` or this package. An interpreter selected by uv
or Nix may already be optimized, so verify how it was built before comparing it.
Native extensions or alternative ahead-of-time compilers require their own
validated workflow and are outside this template. Measure your actual application
with representative inputs, a fixed interpreter/dependency set and repeated runs.
