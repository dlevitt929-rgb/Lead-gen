# Features and their state

- **Tested**: covered by an automated test, or by a check described in [TEST_RESULTS.md](TEST_RESULTS.md), using generated footage.
- **Experimental**: works, but is approximate, or was only tested in part.
- **Not tested**: written, but could not be run during development.
- **Missing**: asked for, not built.

The tests used generated video: drawn faces, computer voices and moving patterns. Speech recognition was also tried on real voices. **No real camera recordings were used**, so expect surprises with your own footage.

## AI editing

| Feature | State |
|---|---|
| Edit from a written request: length, styles, platform, shape, music, captions, shorts | Tested |
| 18 combinable styles, your own weights, templates | Tested |
| Clip scores 0 to 100 with categories, reason, times, transcript and suggested use | Tested |
| Favourite, reject, lock, prioritise; near-duplicates and repeated takes left out | Tested |
| Story order: hook, development, peak, ending; no cuts inside sentences | Tested with known transcripts |
| Three versions; replace one section | Tested |
| B-roll over speech, J-cuts | Tested |
| L-cuts, automatic reaction shots | Missing in automatic edits. Both can be made by hand |
| Edits from interviews without a speech model, cut in pauses | Tested |
| Assistant with plan, apply and undo (27 commands) | Tested |
| Assistant with an Ollama language model | Not tested |
| Quality of story decisions on real interviews | Not tested |

## Editor

| Feature | State |
|---|---|
| Many tracks, move, trim, ripple, roll, slip, slide, razor, join, snapping, markers, lock, hide, mute, solo, linked sound | Tested |
| Copy, paste, paste settings, duplicate, compound clips | Tested |
| Undo and redo, autosave, backups, crash recovery | Tested |
| Multicam with sync by sound, angle switching | Tested |
| Keyframes with curves, speed, ramps, reverse, freeze | Tested |
| Playback with sound, J K L, frame steps, loop, full screen, background render cache | Tested, except full screen |
| Preview copies (proxies) | Tested |
| Changeable shortcuts, simple and advanced mode, resizable panels | Tested |

## Picture

| Feature | State |
|---|---|
| 30 effects, order, on/off, presets; masks; blend modes; adjustment layers | Tested |
| 17 transitions | Tested |
| Wheels, curves, single colours, LUT, 12 looks, 4 scopes, before/after | Tested |
| Auto correct, white balance, shot matching | Tested |
| Green screen | Tested |
| Background removal | Experimental: rough edges, especially hair |
| Stabilisation, object tracking | Tested on simple movement |
| Reframing that follows faces or the subject, split screen, speaker layouts | Tested. Speaker layouts are experimental |
| Smooth slow motion | Experimental: artefacts around fast movement |

## Sound

| Feature | State |
|---|---|
| Noise reduction, voice isolation, wind, equaliser, compressor, gate, de-esser, limiter, reverb, pitch | Tested by measurement, not by listeners |
| Loudness to a target, music ducking, mixer, fades | Tested |
| Sync with an external recorder | Tested |
| Silence and filler removal | Tested |
| Voice and music separation | Experimental: classic signal processing, clearly weaker than large AI models |
| Beat detection, cutting to the beat | Tested |
| Voice-over recording | Tested with a simulated microphone |
| Composed music in 9 moods, 6 sound effects | Tested. Simple instrumental beds, not produced songs |

## Words

| Feature | State |
|---|---|
| Edit video by deleting text, correct sentences, captions in 9 styles with word highlighting | Tested with known transcripts |
| SRT and VTT import and export | Tested |
| Speech recognition with Whisper | Tested with real English speech: 5 % word errors with the small model. **South African accents not tested**, Afrikaans poor |
| Translation to English | Experimental: works, but with mistakes. Check before quoting |
| Translation to other languages | Missing |
| Speaker labels | Experimental: one voice was sometimes split into two speakers |

## Content Factory and documentary

| Feature | State |
|---|---|
| Several different shorts, vertical reframing, titles, descriptions, hashtags, thumbnails with text | Tested |
| Queue of exports | Tested |
| Themes, film from a theme, consent status, private footage, warnings before export | Tested |
| Face blur with a list of found faces | Tested on drawn faces. Always review |
| Blur a drawn box, followed over time | Tested |
| Number plate blur | Experimental: many plates may be missed. Always review |
| Voice disguise | Tested that it changes the voice. It could be partly reversed |

## Files and performance

| Feature | State |
|---|---|
| Changing frame rate, rotation, HDR (HLG, PQ), Apple Log, HEVC, ProRes | Tested with generated files, not with real iPhone recordings |
| H.264, H.265, ProRes, ProRes 4444, VP9, transparency, GIF, WAV, MP3, AAC, FLAC | Tested |
| 720p to 4K and custom sizes, frame rate, quality, estimate, progress, cancel | Tested |
| Hardware encoding (NVIDIA, Intel, AMD, Apple) with fallback to the processor | Fallback tested. Hardware not tested |
| EDL and XML for other editors | Tested as files. Not opened in Premiere or Resolve |
| Finding moved files, cache limits, disk space checks, resuming analysis | Tested |
| Projects with 100 short clips | Tested |
| Projects with many hours of footage, running out of memory | Not tested |

## Installation

| Feature | State |
|---|---|
| Windows and Mac installers, shortcuts, one-file packages | Tested on clean Windows and macOS 15 computers. The packages are not signed, so the system shows a warning the first time |
| Model download manager, first-launch guide | Tested |
| Intel Macs | Missing: the AI components no longer support them |
| Automatic updates | Missing |
