# Architecture

```
Electron shell (app/electron)          starts and stops the engine, file dialogs, menu
   └─ React interface (app/src)        talks only to 127.0.0.1
        │ HTTP  /api/<name>            commands, frames, thumbnails, sound
        │ WebSocket /ws                project updates, job progress, playback frames
   Python engine (engine/cutiq_engine) everything else
```

The engine also works without Electron: `python -m cutiq_engine --ui ../app/dist --open`.

## Rules that must hold

1. **Source files are never opened for writing.** Projects store paths, and exports go to new names.
2. **One renderer.** Preview, thumbnails, scopes and export all call `Compositor.frame()`, and sound always goes through `Mixer.render()`. This is why the preview matches the export.
3. **Every change is an op.** `ops.apply()` validates and runs a list of named operations on a copy of the project. If one fails, nothing changes. Undo stores snapshots.
4. **The assistant only produces ops.** It has no access to files, programs or the network. An answer from a local language model is limited to the list of commands and validated in the same way.
5. **Nothing leaves the computer.** The server listens on 127.0.0.1, checks a random key for each launch and the Host header. The window blocks all other addresses. Only `models.py` downloads anything, when the user asks.
6. **No invented results.** If a model is missing, the feature says so or works from what was measured.

## Engine

| File | Contents |
|---|---|
| `model.py` | Project format and time calculations |
| `ops.py` | All editing operations |
| `store.py` | Atomic saving, backups, undo, crash detection |
| `media.py` | Probing, decoding, conformed sound, thumbnails, proxies, cache |
| `color.py`, `effects.py`, `transitions.py`, `text.py` | Picture processing |
| `compositor.py`, `preview.py` | Rendering frames; preview cache and playback stream |
| `audio.py`, `musicgen.py` | Mixer, sound effects, sync, beats, silences; composing music |
| `models.py`, `analyze.py` | Model downloads and use; analysis results cached for each file |
| `scoring.py` | Candidates and their 0 to 100 scores with reasons |
| `director.py` | Story structure, versions, shorts, section replacement, titles |
| `brief.py`, `assistant.py`, `llm.py` | Understanding requests; optional Ollama |
| `export.py`, `render_worker.py` | Parallel rendering, encoding, checks before sharing |
| `subtitles.py` | SRT, VTT, EDL, XML |
| `jobs.py`, `service.py`, `server.py` | Background jobs, API functions, web server |

### Time

Timeline positions and lengths are whole frames. The start point inside a source (`in`) is in seconds, so footage with another or changing frame rate stays exact. Keyframe times are seconds from the start of the clip.

Track 0 is the lowest picture layer. The interface shows picture tracks from top to bottom, then sound.

### Analysis and scoring

Sound (loudness, clipping, speech regions, sound events), transcript, and picture (shots, sharpness, exposure, stability, movement, faces, objects, similarity vectors) are stored separately for each file fingerprint, so an interrupted analysis continues where it stopped.

`scoring.candidates()` turns sentences into passages and shots into moments. It scores each category, weights the categories by style, subtracts points for technical faults and links repeated takes. `director.plan()` chooses a hook, develops the themes, looks for a peak and an ending, and fills gaps with B-roll. Without a transcript, `director.passages()` uses the pauses between speech regions.

These are explainable rules around small models. They are not a trained editor, and quality has only been judged on generated footage so far.

## Interface

`core.js` holds the connection and one Zustand store. The project in the store is always the engine's latest version; components never change it directly but call `op()`, or `live()` for sliders. `player.js` runs sound as the master clock and requests frames to match it.

Components must be defined at the top level of a file. A component defined inside another is rebuilt on every update, and controls then lose the mouse during a drag.

## Installation

The launchers fetch a pinned `uv`, which runs `installer/install.py`. This creates `.venv` from `requirements.lock` with hash checks, unpacks Electron into `.runtime`, and makes a shortcut. The packaged version (`app/electron-builder.yml`) contains `uv` and does the engine step at first launch (`prepare()` in `main.cjs`).
