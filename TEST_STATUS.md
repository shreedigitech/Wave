# Build validation status

- JavaScript syntax: run with `node --check app.js` and `node --check sw.js`.
- ZIP archive integrity: validated after packaging.
- Added local energy-based speech-region detection and LPC F1/F2/F3 estimates for examiner-entered word intervals.
- Added Q/C comparison of matching examiner-labelled clue words.
- Added JSON and DOCX report inclusion for speech-region and word-formant records.
- Not yet validated on a physical Android device, across diverse Marathi speech, noisy recordings, overlapping speakers, or reference phonetic datasets.
- No automatic offline Marathi ASR, automatic word alignment, diarization, source separation, or validated speaker comparison.
- This is a development aid, not a validated forensic instrument.
