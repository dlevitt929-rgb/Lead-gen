# Progress

State at the end of the first development session, December 2026. Read this first when continuing.

## Done

All six phases of the original plan have a working version: editor, AI Auto Edit, colour and sound, captions and text editing, Content Factory, and documentary and privacy tools. Installers, tests and documents exist. FEATURES.md lists the exact state of each part.

## Where to continue

1. Read TEST_RESULTS.md, especially **Not tested**.
2. Follow ROADMAP.md from the top. The most important next step is trying CUTIQ with real footage and fixing what that shows.
3. The setup and test commands are in CLAUDE.md.

## Decisions worth knowing

- **Plain JSX instead of TypeScript** in `app/`, so the unrelated project in the root of this repository does not check it.
- **`app/dist` is committed**, so people can install without Node.
- **Python environment created on the user's computer**, not packed into the installer. It keeps downloads small and avoids a frozen build that is hard to repair.
- **Rules plus small models instead of one large model** for story decisions. This runs on a laptop, gives reasons, and can be tested. An Ollama model only helps to understand requests.
- **Intel Macs dropped**, because `onnxruntime` and `mediapipe` no longer have packages for them.
- **The Mac build of FFmpeg has no Rubber Band**, so pitch changes there use resampling and stretching (`audio.shift`).

## Known weak points

- Scores and story choices have only been judged on synthetic speech. The middle of a long film is a row of similar statements without a strong build-up.
- The object detector knows 80 everyday things. B-roll is matched by those names, so abstract topics rarely find fitting pictures.
- Changing `media.py`, `audio.py`, `analyze.py` or `models.py` makes the tests analyse the footage again, which takes about 20 seconds.
