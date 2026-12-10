# Development

Initialize recursive submodules before building. Ripes is pinned by its gitlink, including the CLI extensions used by the harness. The native build recipe and corresponding-source requirements are in `autograder/release/`.

For a disposable Moodle stack, build the two development images from `autograder/`.

```sh
docker build -f container/Dockerfile.ripes -t riscv-ripes-cli:8e5c6aa .
docker build -f container/Dockerfile.jobe -t riscv-jobe:8e5c6aa .
cd moodle
docker compose up -d
```

Wait for `moodle-bootstrap` to finish, then open `http://localhost:8088`. The compose file has development credentials and must stay on a trusted local machine. It is not a production deployment guide. Import `prototype_riscv_ripes.xml`, then `demo_questions.xml` into a disposable bank.

Regenerate the XML after changing the harness, template or synthetic examples.

```sh
python3 autograder/moodle/build_prototype.py
python3 autograder/moodle/build_questions.py
```

Run `test_diagnostics.py` and `test_checkpoints.py` inside the Jobe image with the repository mounted at `/repo`. The full CI workflow also builds a native package, installs it on clean Ubuntu 22.04 and 24.04, checks rollback and verifies the actual Jobe REST sandbox. Every fixture used by public CI is synthetic.

`check_publication.py` rejects unexpected assessment paths, identifier patterns, credential patterns and a prototype that differs from its source. This is a guard against accidents. Review every contribution for personal data and assessment content as well.
