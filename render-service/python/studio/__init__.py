# The studio's front door for a photo: photo_check (pure code, no network) says whether a photo is good enough to make a video
# from, vision_step (one Groq vision call, cached by image hash) says what the photo shows, and check runs both:
#   cd render-service/python && python -m studio.check <image>
# All thresholds, the model's name and the owner-facing messages are in config.json.
