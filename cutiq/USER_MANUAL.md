# Using CUTIQ

On a Mac, use Cmd where this manual says Ctrl. **Simple** and **Advanced** at the bottom left of the main menu change how many controls you see. Advanced adds keyframes, curves, scopes, extra trimming tools and similar.

## Projects and footage

- **New project** asks for a name, shape and frame rate. All three can be changed later.
- Import with the button or drag files and folders into the window. CUTIQ reads MP4, MOV, MKV, WebM, AVI, MTS, common sound files, JPG, PNG and HEIC. It handles iPhone recordings with a changing frame rate, HDR and Apple Log.
- Analysis starts by itself. You can keep working, and **Tasks** at the top right shows progress. Interrupted analysis continues from finished parts.
- CUTIQ saves every five seconds and keeps the last 20 backups of each project. To restore one, use the three-dot menu on a project in **Home**.
- If files were moved, the **Media Library** shows a warning with a button to find them again.

## AI Auto Edit

1. Choose the clips. All of them are selected at first.
2. Describe the video. The line under the box shows what CUTIQ understood, such as length, style, topic, subtitles and shorts. Settings on the right override it.
3. **Generate edit** makes three versions: best overall, most engaging and most cinematic.
4. **Open in editor**. It is a normal timeline.

How it decides:

- Speech is chosen by sentence. CUTIQ looks for a strong opening, whole thoughts, variety and an ending. It does not cut inside sentences or join two statements into something nobody said.
- Every clip has a score from 0 to 100 with a reason. See **AI Auto Edit > Review scored clips** or **Scored moments** in the editor. There you can mark clips as favourite, lock, prioritise or reject; new edits follow your marks.
- The coloured strip above an AI timeline shows its sections. Click one to **Find a better version** of only that section.
- Scores are rules and measurements, not a prediction of success. CUTIQ does not guess anyone's emotions or health from their face. It only measures visible things, such as a smile or how sharp the picture is.

Private clips and clips with refused consent are never used.

## Editor

**Left:** media, titles, captions, effects, transitions, music, AI tools. **Right:** settings for the selected clip, and the assistant. **Bottom:** timeline. Drag the borders to resize the panels.

- Double-click media to add it at the end of the main track or at the playhead if there is room. Drag it to place it exactly.
- Drag a clip to move it and its edges to trim it. Linked sound follows.
- Tools: ripple trim closes the gap, rolling trim moves only the cut, slip changes which part is seen, slide moves a clip between its neighbours.
- **Delete** leaves a gap. **Shift+Delete** closes it.
- The diamond beside a control adds a keyframe at the playhead. Right-click it to choose the movement or draw a curve.
- Right-click clips for compound clips, multicam, freeze frame, split screen, detaching sound and more.
- **Multicam:** select recordings of the same event in the media panel and choose multicam. CUTIQ lines them up by sound. Then switch angles during playback.

### Main shortcuts

| | | | |
|---|---|---|---|
| Space | Play or pause | S | Split at playhead |
| J K L | Back, stop, forward | Q, W | Trim start or end to playhead |
| Left, Right | One frame | Ctrl+Z, Ctrl+Shift+Z | Undo, redo |
| Up, Down | Previous or next cut | Ctrl+G | Compound clip |
| I, O | In and out points | Shift+B | Compare with original colour |
| M | Marker | Shift+Z | Fit timeline |
| V B R N Y U | Select, razor, ripple, roll, slip, slide | Ctrl+E | Export |

All of them can be changed in **Settings > Shortcuts**.

## Assistant

Type a change in the **Assistant** tab, for example:

- *Remove awkward silences*
- *Make the music quieter when people speak*
- *Find every clip where someone talks about loneliness*
- *Make this video more cinematic*
- *Keep the opening but change the ending*

It shows a plan first. Nothing changes until you choose **Apply**, and **Undo** takes it back. The assistant can only use CUTIQ's own editing commands. It cannot run programs or touch files. If it does not understand, it says so and changes nothing.

## Words and captions

These need a speech model (Settings > AI models).

- **Captions > Edit by text** shows what is said. Click a word to go there. Drag over words and delete them to cut that part of the video.
- **Remove fillers** and **Remove silences** work on the whole timeline. The assistant also understands *Remove repeated clips*.
- **Create captions**, choose a style, then correct the text directly. Export as SRT or VTT, or burn them into the video at export.
- Choose the language and, for English, the South African accent in Settings. Whisper small or larger works better with accents.
- Speaker labels are approximate. Check them.

## Colour and sound

- **Colour:** auto correct, automatic white balance, match another clip, looks, LUT files, wheels, curves, single colours and scopes.
- **Sound:** clean-up, **Improve outdoor speech**, equaliser, compressor, pitch, fades. The mixer has levels per track.
- **Music:** composes original music on your computer in nine moods, so there are no copyright claims from a music library. You can also use your own files. **Mark the beats** adds markers you can snap to.
- **Voice-over** records from your microphone at the playhead.

## Content Factory

Makes several vertical shorts from the project's footage, each from a different passage. Every short has suggested titles, a description, hashtags and a thumbnail that you can edit. **Export all** queues them together.

## Documentary mode and privacy

In **Media Library > Documentary** you see the themes people talk about, can start a film from one, and keep a consent list.

- Set consent for each recording to given, pending or refused. Exporting with pending or refused consent shows a warning you must confirm.
- **Private footage** stays out of all automatic edits.
- **AI tools** can blur faces, number plates or a box you draw. Found faces are listed so you can leave someone unblurred. **Always watch the whole result**: detection can miss faces that are turned away, covered or small.
- **Disguise voice** changes pitch and tone. Someone determined could partly reverse it, and the way a person speaks can still be recognised. For people at real risk, replace the voice with an actor or subtitles.

## Export

Choose a preset or set size, frame rate, quality and format: H.264, H.265, ProRes, VP9, transparent video, GIF, or sound only. You see the estimated size, progress and time left. Cancelling leaves no half-finished file, and existing files are never overwritten. **EDL** and **XML** let you continue in another editor; they carry cuts and positions, not effects.

The preview and the export use the same renderer, so they match.
