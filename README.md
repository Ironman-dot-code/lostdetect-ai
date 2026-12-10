# LostDetect.AI: Global AI Lost & Found Detective

Built for **PromptWars × NIAT_KKH** (Challenge: *The Lost & Found Detective*). Four autonomous agents (**Intake**, **Detective**, **Judge**, and **Recovery**) match lost and found reports worldwide using multimodal photo analysis, timestamps, live GPS / Google Maps coordinates, and 15-digit IMEI verification.

## Key Features
- **Global Location & Live GPS:** Browser Geolocation permission popup (`navigator.geolocation`), Google Maps & Places API integration, and manual pin-dropping anywhere in the world.
- **Multimodal Intake Agent:** Extracts brand, model, colors, and distinguishing marks from uploaded photos and text using **Gemini 3.5 Flash Lite**, while automatically masking PII.
- **Deduplicated Detective Agent:** Prevents duplicate match cards via signature hashing, computes Haversine distance, and performs 99% hardware-level matching for 15-digit IMEI numbers.
- **Google Find Hub Integration:** Guides users who report lost mobile devices directly to Google Find Hub to ring, lock, or locate their device.
- **Autonomous Judge Agent:** Verifies rightful owners through secret-detail questions with lockout protection before handover.

## Run Locally
```bash
pip install -r requirements.txt -r requirements-dev.txt
export GEMINI_API_KEY="your-key"
export MAPS_API_KEY="your-maps-key"
uvicorn main:app --reload
pytest -v
