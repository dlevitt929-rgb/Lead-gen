# Roadmap

In order of value. Everything listed as missing or experimental in FEATURES.md has a place here.

## 1. Prove it on real footage

- Edit real recordings: iPhone 15 Pro clips (HDR, Apple Log, ProRes, changing frame rate), street interviews with traffic and wind, South African accents. Every test so far used generated footage.
- Judge the story decisions with a person who edits documentaries, and tune the weights in `scoring.py` and the structure in `director.py`.
- Test hardware encoders on NVIDIA, Intel, AMD and Apple computers.
- Open EDL and XML exports in Premiere Pro and DaVinci Resolve.
- Measure speed and memory on an ordinary 8 GB laptop and with hours of footage.

## 2. Better AI, still local

- Stronger speaker separation with a dedicated voice model, so labels can be trusted.
- Vocal and music separation with a neural network.
- Finer background removal, especially hair.
- Smoother slow motion with a neural interpolation model.
- A better detector for number plates and for faces seen from the side.
- Translation into languages other than English.

## 3. Editing comfort

- Automatic L-cuts and reaction shots in interviews with several cameras.
- Longer, more varied composed music with a real song structure.
- More title templates and animated graphics.
- Alignment of captions to corrected text.

## 4. Distribution

- Signed installers, which remove the Windows and Mac security prompts. Certificates cost money, so this is your decision.
- An update button.
