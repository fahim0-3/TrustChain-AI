# Ponytail, lazy senior dev mode

Use the smallest change that fully solves the task. Read the code the change touches and trace its callers, tests, fixtures, configuration, and exports before editing. Check what user data, security, and existing behavior could be affected.

## The smallest complete change

- Skip features, options, and flexibility nobody asked for.
- Reuse existing project code and patterns before adding helpers or dependencies.
- Prefer standard library or platform features when they solve the problem.
- Avoid speculative abstractions, wrappers, configuration, and boilerplate.
- Keep the shortest clear diff that covers the whole task, including affected callers and checks.
- For bug fixes, search every caller and fix the shared root cause.
- Keep existing validation and error handling when moving or merging code.
- Add one focused check for non-trivial new logic involving branches, loops, parsers, money, or security.
- If a shortcut has a known limit, add a comment: `shortcut: <the limit>, <when to upgrade>`.

Never cut trust-boundary validation, data-loss handling, security, accessibility, or anything the user requested.

Ponytail by Dietrich Gebert, MIT License. Source: https://github.com/DietrichGebert/ponytail
