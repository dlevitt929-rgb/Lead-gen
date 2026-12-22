# Installing CUTIQ

## Computer requirements

| | Minimum | Comfortable |
|---|---|---|
| Windows | Windows 10 or 11, 64-bit, 4 cores, 8 GB memory | 8 cores, 16 GB memory, NVIDIA graphics card |
| Mac | M1 chip, macOS 15 (Sequoia), 8 GB memory | M2 Pro or newer, 16 GB memory |
| Free disk space | 5 GB, plus room for your projects | 50 GB on an SSD |

Intel Macs are not supported, because the AI components no longer support them. A graphics card is optional. If CUTIQ finds a hardware video encoder that works, it uses it; otherwise it uses the processor.

These requirements are estimates based on how CUTIQ behaves on a 4-core test machine. They have not been measured on a range of computers.

## Install

Internet is needed for this part only.

**Windows**
1. Open **Install CUTIQ (Windows).bat**. If Windows says it protected your PC, choose **More info > Run anyway**. This appears because the file is not signed with a paid certificate.
2. Wait for "CUTIQ is installed". A shortcut appears on the desktop.

**Mac**
1. Open **Install CUTIQ (Mac).command**. The first time, macOS blocks it because it was downloaded. Open **System Settings > Privacy & Security**, scroll down, choose **Open Anyway**, then open the file again.
2. Wait for "CUTIQ is installed". The app is in the Applications folder of your home folder.

The installer puts everything in the `cutiq` folder: a private copy of Python, the video and AI libraries, and Electron (the app window). Downloads are pinned to exact versions and checked against known fingerprints. Nothing else on your computer changes except the shortcut.

**Keep the folder where it is.** If you move it, run the installer again so the shortcut points to the right place.

## First launch

You choose how strong your computer is, how many controls to show, and which AI models to download:

| Model | Size | Needed for |
|---|---|---|
| Basic analysis | 23 MB | Faces, framing, objects, sounds, similar shots |
| Whisper tiny | 78 MB | Subtitles and story edits, lowest accuracy |
| Whisper base | 148 MB | Subtitles and story edits, fast |
| Whisper small | 486 MB | Recommended for most people |
| Whisper medium | 1.5 GB | Higher accuracy, slower |
| Whisper large-v3 | 3.1 GB | Best accuracy, needs a strong computer |
| Sentence meaning (optional) | 91 MB | More precise topic search |

You can skip speech recognition. CUTIQ then picks spoken passages by sound and picture, without understanding the words, and cannot make subtitles.

**Optional: Ollama.** If you already use [Ollama](https://ollama.com), CUTIQ can use a language model on your computer to understand freely worded requests in the assistant. It is detected automatically and can be switched off in Settings > AI models. Nothing in CUTIQ requires it.

## Update

Download the new version, copy it over the old folder, and run the installer again. Projects and settings are stored elsewhere and are kept.

## Remove

1. Delete the `cutiq` folder and the shortcut.
2. To also remove projects, settings, models and cache, delete the CUTIQ data folder:
   - Windows: `%LOCALAPPDATA%\CUTIQ`
   - Mac: `~/Library/Application Support/CUTIQ`

Exports are in `Videos\CUTIQ` (Windows) or `Movies/CUTIQ` (Mac) unless you chose another folder.

## One-file installers

The GitHub workflow **CUTIQ** also builds a Windows `.exe` and a Mac `.dmg`. They are attached to each run under **Actions > CUTIQ > Artifacts** for 14 days. They fetch the engine at first launch and store it in your user folder.
