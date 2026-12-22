# CUTIQ: notes for development sessions

Read PROGRESS.md first: it says where work stopped. ARCHITECTURE.md has the rules that must not be broken.

CUTIQ lives entirely in this folder. The rest of the repository is an unrelated Next.js app; do not change it. The interface is plain JavaScript (JSX), because the root `tsconfig.json` would otherwise check it.

## Commands

```sh
# engine
cd engine && uv venv ../.venv --python 3.12 && uv pip install -p ../.venv -r requirements.lock pytest pytest-xdist
../.venv/bin/python -m pytest -q -n 3 --dist loadfile tests       # needs ffprobe and espeak-ng
../.venv/bin/python -m cutiq_engine --ui ../app/dist --open        # run in a browser

# interface
cd app && npm install && npx vite build                            # app/dist is committed: users have no Node
CUTIQ_PYTHON=$PWD/../.venv/bin/python node tests/ui.cjs [timeline|inspector|words|pages|auto]   # needs playwright
node tests/shell.cjs <electron executable> .                       # the desktop app
npx electron .                                                     # run it
```

`CUTIQ_TEST_CACHE` keeps generated footage and analysis between runs. `CUTIQ_DATA` moves projects, settings and models.

After changing Python requirements: `uv pip compile --universal --python-version 3.12 --generate-hashes requirements.txt -o requirements.lock`, then check that every platform still has ready-made packages (Windows x64, macOS 15 arm64, Linux x64).

## Rules

- Never write to imported files. Never let the assistant run anything except ops.
- No placeholder features: an enabled control must work, and progress must be real.
- A feature is "tested" in FEATURES.md only if an automated test or a check described in TEST_RESULTS.md covers it.
- Do not infer emotions or health from faces, and do not promise virality.
- Rebuild `app/dist` and commit it with every interface change.
- Test footage is generated. Do not add recordings of real people.
