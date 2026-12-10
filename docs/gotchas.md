# Integration checks

Import the prototype once and update it in place. Duplicate prototypes can break type resolution. Derived questions must set `allornothing` to 0 because that field does not inherit from the prototype.

The template, harness and CodeRunner separator must agree. Keep one output block per test row even when a row fails. Grouped rows earn marks only when every input matches, with partial credit between rows.

Jobe clears the environment. The harness supplies its Qt library and plugin paths explicitly. Passing a command from an administrator's shell is not enough, use the Jobe REST verifier too.

Never use `ret` as a standalone exit. Provide a caller in the configured prologue or use the exit syscall. Keep expected outputs deterministic, without paths, timings or other machine-specific values.
