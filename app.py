import os
import re
import boto3
import tempfile
import json
from flask import Flask, request, send_file, jsonify
from botocore.exceptions import BotoCoreError, ClientError
from datetime import datetime

app = Flask(__name__)

AWS_ACCESS_KEY = os.environ.get("AWS_ACCESS_KEY_ID")
AWS_SECRET_KEY = os.environ.get("AWS_SECRET_ACCESS_KEY")
AWS_REGION = os.environ.get("AWS_REGION", "ap-south-1")

VOICE_ID = "Kajal"
ENGINE = "neural"
LANGUAGE_CODE = "en-IN"
MAX_CHARS_PER_CHUNK = 2800
SCRIPT_STORE_PATH = "/tmp/latest_script.json"


def get_polly_client():
    return boto3.client(
        "polly",
        region_name=AWS_REGION,
        aws_access_key_id=AWS_ACCESS_KEY,
        aws_secret_access_key=AWS_SECRET_KEY
    )


def split_text(text, max_chars=MAX_CHARS_PER_CHUNK):
    sentences = re.split(r'(?<=[.!?])\s+', text)
    chunks, current = [], ""
    for sentence in sentences:
        if len(current) + len(sentence) < max_chars:
            current += " " + sentence
        else:
            if current:
                chunks.append(current.strip())
            current = sentence
    if current:
        chunks.append(current.strip())
    return chunks


def clean_script(text):
    text = re.sub(r'\[.*?\]', '', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


def synthesize(text):
    text = clean_script(text)
    client = get_polly_client()
    chunks = split_text(text)
    audio_parts = []
    for i, chunk in enumerate(chunks):
        print(f"Synthesizing chunk {i+1}/{len(chunks)}...")
        try:
            response = client.synthesize_speech(
                Text=chunk,
                OutputFormat="mp3",
                VoiceId=VOICE_ID,
                Engine=ENGINE,
                LanguageCode=LANGUAGE_CODE
            )
            audio_parts.append(response["AudioStream"].read())
        except (BotoCoreError, ClientError) as e:
            raise RuntimeError(f"Polly error on chunk {i+1}: {str(e)}")
    return b"".join(audio_parts)


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "voice": VOICE_ID})


@app.route("/save-script", methods=["POST"])
def save_script():
    data = request.get_json()
    if not data or "script" not in data:
        return jsonify({"error": "Missing script"}), 400
    payload = {
        "script": data["script"],
        "saved_at": datetime.utcnow().isoformat(),
        "date": datetime.utcnow().strftime("%Y-%m-%d")
    }
    with open(SCRIPT_STORE_PATH, "w") as f:
        json.dump(payload, f)
    print(f"Script saved at {payload['saved_at']}")
    return jsonify({"status": "saved", "date": payload["date"]})


@app.route("/get-script", methods=["GET"])
def get_script():
    if not os.path.exists(SCRIPT_STORE_PATH):
        return jsonify({"error": "No script found"}), 404
    with open(SCRIPT_STORE_PATH, "r") as f:
        payload = json.load(f)
    return jsonify(payload)


@app.route("/generate", methods=["POST"])
def generate():
    data = request.get_json()
    if not data or "script" not in data:
        return jsonify({"error": "Missing 'script' in request body"}), 400
    script = data["script"].strip()
    if not script:
        return jsonify({"error": "Script is empty"}), 400
    if len(script) > 15000:
        return jsonify({"error": "Script too long, max 15000 characters"}), 400
    try:
        audio_data = synthesize(script)
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 500
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".mp3")
    tmp.write(audio_data)
    tmp.close()
    return send_file(
        tmp.name,
        mimetype="audio/mpeg",
        as_attachment=True,
        download_name="episode.mp3"
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)