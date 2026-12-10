# LostDetect.AI: The Lost & Found Detective
PromptWars x NIAT_KKH. Four agents (Intake, Detective, Judge, Handover) match lost and found reports using photo, text, time and campus location, then verify ownership with a secret question before handover.

## Run locally
    pip install -r requirements.txt -r requirements-dev.txt
    export GEMINI_API_KEY=your-key   # optional: without it a rule-based fallback runs
    uvicorn main:app --reload        # open http://localhost:8000
    pytest

## Deploy to Cloud Run
    gcloud run deploy lostdetect-ai --source . --region asia-south1 --allow-unauthenticated \
      --set-secrets GEMINI_API_KEY=gemini-key:latest

## Scoring map
- Code quality: typed Pydantic schemas, small single-purpose agent functions
- Security: key from env/Secret Manager, input validation, image checks, PII masking, CSP headers, claim lockout, contacts never exposed
- Efficiency: cheap time and distance filters run before any Gemini call
- Testing: `pytest` covers validation, PII, time/distance rules, claim flow
- Accessibility: labels, live regions, skip link, focus rings, reduced motion
- Alignment: images + descriptions + timestamps + locations, autonomous matching, ownership questions, notification, handover
- Google services: Gemini 2.5 Flash (multimodal), Cloud Run, Secret Manager
