# Marathi Forensic Audio Lab — Android PWA

This is a browser-installable web app, not an APK. It can be opened in Chrome on Android and added to the Home Screen.

## Included features
- Local Q and C audio selection using the Android browser file picker.
- SHA-256 hash calculation using Web Crypto.
- Browser-decoded duration, decoded sample rate and channel count where supported.
- Q/C playback and a simple waveform preview.
- Editable manual Q/C transcript fields.
- Manual clue-word search in transcript text with Unicode NFC normalization and character edit-distance score.
- Offline short-time RMS energy detection of speech-like regions in Q and C.
- Examiner-entered word intervals with local LPC spectral-envelope F1/F2/F3 estimates.
- Side-by-side descriptive F1/F2/F3 differences for the same examiner-labelled clue word in Q and C.
- Spectrographic analysis observations and word-level formant estimates included in case JSON and DOCX exports.
- Local DOCX worksheet generation without a third-party JavaScript library.
- CSV, JSON evidence manifest, case export and session audit log export.
- PWA service worker for caching the app shell.

## Explicitly not implemented
- Automatic offline Marathi ASR or automatic word-level timestamps/alignment.
- Speaker diarization.
- Phonetic normalization / Indic phoneme matching.
- Automatic full-recording phonetic/MFCC-DTW clue-word scanning.
- Audio segment extraction using clue-word timestamps.
- Complete validated chain-of-custody audit subsystem.

The clue search is text-only. It does not search the waveform. Similarity percentage is not acoustic similarity, voice identity probability, or forensic proof.

## Run locally
For initial testing, serve this folder over HTTPS or localhost. Web Crypto and PWA service workers require a secure context.
For Android use, deploy to a static HTTPS host such as GitHub Pages:
1. Create a GitHub repository.
2. Upload all files in this folder to the repository root.
3. Enable Settings > Pages > Deploy from branch, choose `main` and `/root`.
4. Open the resulting HTTPS Pages URL in Chrome on Android.
5. Visit once while online so the service worker caches the app shell.
6. Chrome menu > Add to Home screen / Install app.
7. Reopen from the home-screen icon. Previously cached app shell can open offline.

## Offline behavior and evidence privacy
- No remote APIs, analytics, login or network upload are used by this app.
- The service worker caches only the app shell, not audio evidence.
- Evidence files are selected from the device and read in browser memory for hashing and decoding. They are not automatically copied to server or stored in app cache.
- DOCX/CSV/JSON files are generated locally in the browser and downloaded to the device.
- Use Airplane mode after the first successful online installation to check offline operation.

## Browser constraints
- The app needs HTTPS for service worker and Web Crypto (GitHub Pages provides HTTPS).
- Supported audio codecs depend on the Android browser. Some FLAC/M4A variants may not decode.
- Decoding large recordings can consume significant RAM; test on the target phone.
- Browser APIs do not reliably expose original bit depth or all container metadata.
- The app does not modify selected original audio files.

## Forensic use warning
This is an early examination-support prototype, not a validated forensic instrument. Preserve original evidence separately, verify hashes independently, document examiner actions, and do not use text scores as acoustic or speaker-identification conclusions. Validate DOCX output in Microsoft Word before formal use.


## Voice spectrographic module — current build
1. Import Q and C audio in Evidence.
2. Open Voice spectrograph and run speech-region detection separately for Q and C.
3. Listen to the detected region and use it as a guide; it is not guaranteed to be a word.
4. Enter one word and its verified start/end time. Add one interval per word. Repeat for all words requiring examination.
5. Calculate LPC F1/F2/F3 estimates for all entered intervals.
6. Enter the same clue word in the Q/C comparison field to view measured values and absolute differences.
7. Export the DOCX / JSON case record.

### Technical and forensic limits
- The current offline build does not contain a Marathi ASR model. It cannot automatically identify every Marathi word or align word boundaries.
- The VAD is a simple RMS-energy detector. Quiet speech, background noise, music and overlapping speech can cause missed or false regions.
- F1/F2/F3 are approximate LPC spectral-envelope peak estimates. They depend on vowel context, speaker articulation, sample rate, recording channel, noise and interval selection.
- The comparison displays raw descriptive differences in Hz; it does not produce a validated speaker similarity score.
- No speaker identification, speaker diarization, source separation, or forensic conclusion is generated.
- Validate the algorithm against known test material and a validated phonetic analysis system before formal forensic use.
