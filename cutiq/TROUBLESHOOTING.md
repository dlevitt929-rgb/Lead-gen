# Troubleshooting

## Installing

**Windows says it protected your PC.** Choose **More info > Run anyway**. CUTIQ is not signed with a paid certificate.

**The Mac will not open the installer.** Open **System Settings > Privacy & Security**, scroll down and choose **Open Anyway**. If the file opens as text instead, open Terminal, type `bash ` with a space, drag the file into the window and press Enter.

**A download fails.** Check your connection and run the installer again. It keeps finished parts. Company networks may block `github.com` or `pypi.org`.

**"This folder cannot be written to."** Move the `cutiq` folder to Documents. Avoid Program Files and folders that sync to the cloud.

**The engine was installed but does not start (Windows).** Install the [Microsoft Visual C++ Redistributable](https://aka.ms/vs/17/release/vc_redist.x64.exe), then run the installer again.

## Starting

**"The video engine is missing or needs an update."** Run the installer again.

**The window stays on "Starting CUTIQ".** Restart the computer. Some antivirus programs check the engine for a minute the first time.

**"The video engine keeps stopping."** Your project is saved. Restart CUTIQ and choose **Settings > Lightweight**. If one file causes it, remove that file from the project.

## Models

**A model will not download.** Speech models come from `huggingface.co`, basic models from `storage.googleapis.com`. Interrupted downloads continue where they stopped.

**Subtitles are wrong.** Use a larger Whisper model, and set the language and accent in Settings instead of Automatic. Clean up noisy sound first.

## Editing

**Playback is not smooth.** Choose **Settings > Lightweight**, use **Make preview copy** for large files (Media Library), or pause for a moment so the green line above the timeline can fill. Preview copies are never used for export.

**A clip is missing (red).** The file was moved or a drive is unplugged. Use **Find missing files** in the Media Library.

**Auto Edit is shorter than I asked.** Too little footage passed the quality checks. Add clips, lower **Minimum score**, or mark clips you want as favourites.

**Auto Edit ignores what people say.** No speech model is installed. See Settings > AI models.

**The microphone does not record.** Allow it in Windows **Settings > Privacy > Microphone** or Mac **System Settings > Privacy & Security > Microphone**.

## Space and recovery

**The disk is filling up.** Empty parts of the cache in **Settings > Storage**. CUTIQ creates them again when needed. Projects and originals are not touched.

**A project is damaged or I need an earlier version.** Home > three dots on the project > **Restore a backup…**.

**Where is my data?** Windows: `%LOCALAPPDATA%\CUTIQ`. Mac: `~/Library/Application Support/CUTIQ`.
