# AI Voice Studio Setup Guide (Male → Mature Indian Female Voice Conversion)

The AI Voice Studio uses **Retrieval-based Voice Conversion (RVC v2)** in an **isolated Python 3.10–3.12 virtual environment** (`.venv_rvc`) so your main Python 3.14 `.venv` remains completely untouched and stable.

## 1. Install Isolated RVC Environment (One-Time)

1. Install Python 3.11 (64-bit) alongside Python 3.14 if not already installed:
   ```powershell
   winget install Python.Python.3.11
   ```
2. Run the setup script:
   ```powershell
   .\scripts\setup_rvc_env.bat
   ```
3. Verify in the **AI Voice Studio** tab that `Isolated RVC Environment` shows **Ready**.

## 2. Import a Licensed Mature Indian Female Voice Model

No unauthorized voice models are bundled with this project. To use AI Voice Conversion, import any properly licensed **RVC v2** model:

- **Required format**:
  - `assets/voice_models/<model_name>/model.pth` *(RVC v2 PyTorch checkpoint, 40k/48k)*
  - `assets/voice_models/<model_name>/model.index` *(optional FAISS index for accent/timbre clarity)*
  - `assets/voice_models/<model_name>/meta.json` *(optional metadata: `{"display_name": "...", "license": "...", "default_pitch": 10}`)*
- You can import `.pth` + `.index` directly from the **Import RVC Voice Model** panel in the UI.

## 3. Recommended Settings for Male → Mature Indian Female

- **Pitch Shift (Semitones)**: `+9` to `+11` (avoid `+12`+ which can sound overly high-pitched or childish)
- **F0 Method**: `rmvpe` (cleanest pitch tracking on GTX 1650 4 GB VRAM)
- **Index Rate**: `0.55 – 0.75`
- **Protect Voiceless Consonants**: `0.33` (keeps Hindi/English consonants crisp)
