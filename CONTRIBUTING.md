# Contributing

Start with the [design and evidence](docs/WHITEPAPER.md) and [open milestones](ROADMAP.md). The current experiments target a personal machine with one Windows installation and several mutually trusted Linux installations. Reproductions, negative tests and precise measurements are welcome.

1. Work as an ordinary Linux user. Keep all guest code in isolated disposable VMs. Read [SECURITY.md](SECURITY.md) before reporting potential corruption or unauthorized access.
2. Include a regression test for behavior changes. Run `./check.sh` with Python 3.12 and a C11 compiler. Run `./check.sh --lean` with Lean 4.16.0 when changing a model. State each model's assumptions and the correspondence with code.
3. Add new public source paths to `release.py`. Run `python3 -B verify_release.py`. Review all changed files for personal data, binary media and secrets. Ignore patterns and automated scanning are incomplete.
4. Record the fixture and a redacted result for boot changes. Separate simulated and physical evidence. Use [the qualification protocol](qualification/README.md) for independent reports.
5. Describe failure behavior, rollback and any untested cases in the pull request. Contributions use the project's MIT license. Supply only material you have permission to share.
