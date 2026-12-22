# Test results

Last updated 22 December 2026. Nothing here is estimated: every number comes from a run.

**The most important limit:** the video in all tests was generated (drawn faces, moving patterns, computer voices). Only speech recognition was also tried with recordings of real people. No real camera footage has been tested.

## Automatic tests

| Where | Engine tests | Interface checks | Desktop app |
|---|---|---|---|
| Linux (development computer) | 232 pass | 74 of 74 | 7 of 7 |
| Windows (GitHub Actions, windows-latest) | 232 pass | 74 of 74 | 7 of 7, twice |
| macOS 15, Apple Silicon (GitHub Actions) | 232 pass | 74 of 74 | 7 of 7, twice |

- **Engine tests** cover import, timeline commands, effects, colour, sound, analysis, story choices, privacy tools, saving and export. Exported files are checked with FFprobe and by decoding their frames. Six combinations are skipped on purpose because another test covers them.
- **Interface checks** click, drag and type in the real interface with the real engine behind it.
- **Desktop app** installs CUTIQ, opens it, imports a video through the file dialog, stops the engine to see it recover, confirms that the window cannot reach the internet, and closes it. On Windows and Mac this is done for both the double-click installer and the packaged installer.

## The full request: 100 clips, one sentence

> Create a powerful three-minute cinematic documentary using the most meaningful moments, clean up the audio, add subtle background music, colour correct everything, add professional subtitles and create three additional Instagram Reels.

100 generated clips: 30 different people talking (computer voices, about 5 minutes of footage in all) and 70 scenes, some of them deliberately blurred, dark or shaky. Speech model: Whisper small. Computer: 4 processor cores, 16 GB memory, no graphics card.

| Step | Result |
|---|---|
| Import | 100 clips in 10 seconds |
| Analysis, transcripts, three versions and three Reels | 3 min 58 s the first time. 26 s when the analysis already exists |
| Film | 164 seconds of the 180 requested, from 44 different clips, 49 captions, music |
| Reels | 27.9, 29.2 and 29.9 seconds, vertical, each from 7 or 8 clips, no statement used twice |
| Export of the film | 5 min 13 s, checked: 4,930 frames as expected, sound at -18 LUFS |
| Export of each Reel | about 50 seconds |

What the story did well: it opened with "I lost my job in March, and I told nobody for two months" and closed with "I hope that somebody watching this feels a little less alone tonight". It left out the lines about shop hours, a phone battery and a road closure without being told to.

What was less good: the film was 16 seconds short, and the middle is a row of statements of similar strength, without a strong build-up. Expect to rearrange the middle by hand.

With an earlier set of 100 clips that repeated the same few sentences, the film was only 75 seconds long and only one Reel was possible. CUTIQ says so instead of filling the time with repeats.

## Speech recognition

Word error rate: the share of words that were wrong, missing or added. Lower is better.

| Recordings | Model | Words | Errors |
|---|---|---|---|
| Real people reading English (FLEURS, American) | small | 293 | 5.1 % |
| Real people reading English (FLEURS, American) | base | 644 | 10.9 % |
| Computer voices | small | 148 | 1.4 % |
| Real people reading Afrikaans (FLEURS) | small | 93 | 56 % |

- Word times were typically 0.1 seconds from the known time. One word in ten was more than 0.24 seconds off.
- Speed was 2 to 4 times faster than real time while four tests shared the processor.
- **South African English was not measured.** No suitable recordings were available. Try the small model first and move to medium if you see many mistakes.
- **Afrikaans** transcripts were poor with the small model. Larger models were not tried.
- **Translation to English** works. Afrikaans gave usable but sometimes wrong sentences, so check every line before you quote someone.

## Bugs that testing found and that were fixed

- Translation to English failed for every file.
- Playback froze when the sound output was missing or slow to start.
- An export could wait for ever on Windows after an unexpected error.
- Export processes waited for each other. Exporting is now about 40 % faster.
- Reels used only one recording each, which gave 5-second videos from folders of short clips. They now combine several.
- Reels could part a question from its answer.
- Deleting an overlay and closing the gap cut the main footage underneath.
- Subtitles in vertical videos could cover the speaker's mouth.
- The first analysis on a new computer indexed every font, which made the assistant seem stuck on a Mac.
- On Mac, changing the pitch or disguising a voice gave silence.

## Not tested

- Real camera recordings, including iPhone 15 Pro HDR, Apple Log and ProRes. The same formats were tested with generated files.
- Traffic and wind noise from real streets. Noise reduction was only measured on generated noise.
- Whether the story decisions suit real interviews.
- Hardware encoding and NVIDIA acceleration. Falling back to the processor is tested.
- The assistant with an Ollama language model.
- Whisper medium and large-v3.
- Opening exported EDL and XML files in Premiere or Resolve.
- Full-screen preview, and voice-over with a real microphone.
- Many hours of footage in one project, and running out of memory.
