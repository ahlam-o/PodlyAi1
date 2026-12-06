import base64
import json
import re
from pathlib import Path
from typing import Any, Optional
import httpx
from openai import OpenAI
from ..config import settings
from .discovery import search_music, search_podcasts


class AIConfigError(RuntimeError):
    """Raised when no AI/Whisper provider is configured."""


def _has_llm_key() -> bool:
    settings.reload()
    return bool(settings.OPENAI_API_KEY or settings.GROQ_API_KEY or settings.GEMINI_API_KEY)


def get_ai_status() -> dict[str, Any]:
    settings.reload()
    local_whisper_installed = False
    try:
        import faster_whisper  # noqa: F401
        local_whisper_installed = True
    except ImportError:
        local_whisper_installed = False

    whisper_provider = None
    if settings.PREFER_LOCAL_WHISPER and local_whisper_installed:
        whisper_provider = "local-faster-whisper"
    elif settings.OPENAI_API_KEY:
        whisper_provider = "openai-whisper"
    elif settings.GROQ_API_KEY:
        whisper_provider = "groq-whisper"
    elif settings.GEMINI_API_KEY:
        whisper_provider = "gemini-audio"
    elif local_whisper_installed:
        whisper_provider = "local-faster-whisper"

    llm_provider = "local-smart-engine"
    if settings.OPENAI_API_KEY:
        llm_provider = f"openai ({settings.OPENAI_LLM_MODEL})"
    elif settings.GROQ_API_KEY:
        llm_provider = f"groq ({settings.GROQ_LLM_MODEL})"
    elif settings.GEMINI_API_KEY:
        llm_provider = f"gemini ({settings.GEMINI_MODEL})"

    return {
        "whisper_configured": whisper_provider is not None,
        "whisper_provider": whisper_provider,
        "llm_configured": True,
        "llm_provider": llm_provider,
        "local_whisper_installed": local_whisper_installed,
    }


def _extract_json_block(text: str) -> Any:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if fence:
        text = fence.group(1).strip()
    return json.loads(text)


def transcribe_audio(audio_path: Path) -> list[dict[str, Any]]:
    """Transcribe audio with timestamps using Whisper (local, OpenAI, Groq, or Gemini)."""
    status = get_ai_status()
    provider = status["whisper_provider"]

    if not provider:
        raise AIConfigError(
            "No transcription provider is configured. Add OPENAI_API_KEY, GROQ_API_KEY, or GEMINI_API_KEY in backend/.env."
        )

    if provider == "local-faster-whisper":
        from faster_whisper import WhisperModel

        model = WhisperModel(settings.LOCAL_WHISPER_MODEL, device="cpu", compute_type="int8")
        segments_iter, _ = model.transcribe(str(audio_path), word_timestamps=False)
        return [
            {
                "start": round(float(seg.start), 2),
                "end": round(float(seg.end), 2),
                "text": seg.text.strip(),
            }
            for seg in segments_iter
            if seg.text.strip()
        ]

    if provider in ("openai-whisper", "groq-whisper"):
        if provider == "openai-whisper":
            client = OpenAI(api_key=settings.OPENAI_API_KEY)
            model_name = settings.OPENAI_WHISPER_MODEL
        else:
            client = OpenAI(
                api_key=settings.GROQ_API_KEY,
                base_url="https://api.groq.com/openai/v1",
            )
            model_name = settings.GROQ_WHISPER_MODEL

        with open(audio_path, "rb") as f:
            resp = client.audio.transcriptions.create(
                model=model_name,
                file=f,
                response_format="verbose_json",
                timestamp_granularities=["segment"],
            )

        segments = getattr(resp, "segments", None) or []
        results = []
        for seg in segments:
            s_start = seg.get("start") if isinstance(seg, dict) else getattr(seg, "start", 0.0)
            s_end = seg.get("end") if isinstance(seg, dict) else getattr(seg, "end", 0.0)
            s_text = seg.get("text") if isinstance(seg, dict) else getattr(seg, "text", "")
            if str(s_text).strip():
                results.append(
                    {
                        "start": round(float(s_start), 2),
                        "end": round(float(s_end), 2),
                        "text": str(s_text).strip(),
                    }
                )
        if not results and getattr(resp, "text", "").strip():
            results.append({"start": 0.0, "end": 10.0, "text": resp.text.strip()})
        return results

    # Gemini audio transcription fallback
    audio_bytes = audio_path.read_bytes()
    b64_audio = base64.b64encode(audio_bytes).decode("ascii")
    mime = "audio/mp3" if audio_path.suffix.lower() == ".mp3" else "audio/wav"
    prompt = (
        "Transcribe the attached podcast audio accurately with timestamps. "
        "Return ONLY valid JSON: an array of objects with keys 'start' (number in seconds), "
        "'end' (number in seconds), and 'text' (string). Break into natural sentence/phrase segments."
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{settings.GEMINI_MODEL}:generateContent?key={settings.GEMINI_API_KEY}"
    payload = {
        "contents": [
            {
                "parts": [
                    {"text": prompt},
                    {"inline_data": {"mime_type": mime, "data": b64_audio}},
                ]
            }
        ],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    with httpx.Client(timeout=180) as client:
        r = client.post(url, json=payload)
        r.raise_for_status()
        data = r.json()
    raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
    parsed = _extract_json_block(raw_text)
    return [
        {
            "start": round(float(seg["start"]), 2),
            "end": round(float(seg["end"]), 2),
            "text": str(seg["text"]).strip(),
        }
        for seg in parsed
        if str(seg.get("text", "")).strip()
    ]


def _call_llm_json(system_prompt: str, user_prompt: str) -> Any:
    settings.reload()
    if settings.OPENAI_API_KEY:
        client = OpenAI(api_key=settings.OPENAI_API_KEY)
        resp = client.chat.completions.create(
            model=settings.OPENAI_LLM_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            response_format={"type": "json_object"},
            temperature=0.4,
        )
        return _extract_json_block(resp.choices[0].message.content or "{}")

    if settings.GROQ_API_KEY:
        client = OpenAI(
            api_key=settings.GROQ_API_KEY,
            base_url="https://api.groq.com/openai/v1",
        )
        resp = client.chat.completions.create(
            model=settings.GROQ_LLM_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            response_format={"type": "json_object"},
            temperature=0.4,
        )
        return _extract_json_block(resp.choices[0].message.content or "{}")

    if settings.GEMINI_API_KEY:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{settings.GEMINI_MODEL}:generateContent?key={settings.GEMINI_API_KEY}"
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.4},
        }
        with httpx.Client(timeout=90) as client:
            r = client.post(url, json=payload)
            r.raise_for_status()
            data = r.json()
        raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
        return _extract_json_block(raw_text)

    raise AIConfigError(
        "No LLM API key is configured. Add OPENAI_API_KEY, GROQ_API_KEY, or GEMINI_API_KEY in backend/.env."
    )


def select_highlights(
    transcript_segments: list[dict[str, Any]],
    duration: float,
    user_instruction: str = "",
    target_platform: str = "TikTok",
    count: int = 4,
) -> list[dict[str, Any]]:
    """Use an LLM to identify the top engaging podcast moments with complete ideas."""
    if not transcript_segments:
        raise ValueError("Transcript is empty; cannot select highlights.")

    formatted_transcript = "\n".join(
        f"[{seg['start']:.2f}s - {seg['end']:.2f}s] {seg['text']}"
        for seg in transcript_segments
    )

    system_prompt = (
        "You are Podly AI, an expert short-form podcast video editor and viral content strategist "
        "for TikTok, Instagram Reels, and YouTube Shorts. "
        "Analyze the timestamped transcript and detect the most interesting passages: "
        "compelling anecdotes, punchy quotes, genuine reactions, emotional or funny moments, "
        "and high-energy peaks, always keeping COMPLETE ideas without cutting sentences mid-thought. "
        "For each moment, also write 3 short captivating hooks, a platform-tailored title, "
        "a platform-tailored description, and 4-6 relevant hashtags. "
        "Return ONLY valid JSON with key 'clips' containing an array of objects."
    )

    user_prompt = f"""Podcast total duration: {duration:.2f} seconds.
Target platform: {target_platform}.
User preference/instruction: {user_instruction or 'Find the 4 most engaging moments (anecdotes, punchy quotes, reactions, or energy peaks).'}
Number of clips requested: {count}.

Transcript:
{formatted_transcript}

Return JSON format:
{{
  "clips": [
    {{
      "title": "Short punchy hook title (4-8 words)",
      "category": "Anecdote | Quote | Reaction | Energy Peak | Funny | Insightful",
      "hook_reason": "One concise sentence explaining why this moment is engaging.",
      "start_time": 12.5,
      "end_time": 42.0,
      "hooks": [
        "Short captivating hook 1",
        "Short captivating hook 2",
        "Short captivating hook 3"
      ],
      "social_title": "Platform-optimized title for {target_platform}",
      "social_description": "Engaging 1-2 sentence caption/description tailored for {target_platform}.",
      "hashtags": ["#podcast", "#shorts", "#clips", "#mindset"]
    }}
  ]
}}
Rules:
- Each clip should be between 12 and 60 seconds (or shorter if the whole podcast is short, minimum 5 seconds).
- Use exact timestamps aligned with the transcript segments so sentences are complete.
- Match the language of the transcript for titles, hooks, descriptions, and hashtags.
- Clips must not be identical; pick {count} distinct moments ordered by engagement."""

    if _has_llm_key():
        try:
            result = _call_llm_json(system_prompt, user_prompt)
            raw_clips = result.get("clips", [])[:count]
        except Exception:
            raw_clips = _select_highlights_local_raw(
                transcript_segments, duration, user_instruction, target_platform, count
            )
    else:
        raw_clips = _select_highlights_local_raw(
            transcript_segments, duration, user_instruction, target_platform, count
        )

    prepared = []
    for idx, item in enumerate(raw_clips, start=1):
        start_t = max(0.0, float(item.get("start_time", 0.0)))
        end_t = min(duration if duration > 0 else start_t + 30.0, float(item.get("end_time", start_t + 25.0)))
        if end_t <= start_t + 2.0:
            end_t = min(duration if duration > 0 else start_t + 15.0, start_t + 15.0)

        clip_captions = [
            {
                "start": round(max(0.0, seg["start"] - start_t), 2),
                "end": round(max(0.2, seg["end"] - start_t), 2),
                "text": seg["text"],
            }
            for seg in transcript_segments
            if seg["end"] > start_t and seg["start"] < end_t
        ]
        if not clip_captions:
            clip_captions = [{"start": 0.0, "end": round(end_t - start_t, 2), "text": item.get("title", "")}]

        raw_hooks = [str(h).strip() for h in (item.get("hooks") or []) if str(h).strip()][:3]
        raw_tags = [
            tag if str(tag).startswith("#") else f"#{tag}"
            for tag in (item.get("hashtags") or [])
            if str(tag).strip()
        ][:6]

        prepared.append(
            {
                "clip_index": idx,
                "title": str(item.get("title", f"Highlight {idx}")).strip(),
                "category": str(item.get("category", "Highlight")).strip(),
                "hook_reason": str(item.get("hook_reason", "")).strip(),
                "start_time": round(start_t, 2),
                "end_time": round(end_t, 2),
                "duration": round(end_t - start_t, 2),
                "captions": clip_captions,
                "hooks": raw_hooks,
                "social_title": str(item.get("social_title") or item.get("title") or "").strip(),
                "social_description": str(item.get("social_description") or item.get("hook_reason") or "").strip(),
                "hashtags": raw_tags,
            }
        )
    return prepared


def generate_clip_hooks(
    clip_title: str,
    captions: list[dict[str, Any]],
    target_platform: str = "TikTok",
) -> dict[str, Any]:
    """Generate 3 hooks, a platform-adapted title, description, and hashtags for a clip."""
    transcript_snippet = " ".join(str(c.get("text", "")).strip() for c in captions).strip()
    system_prompt = (
        "You are Podly AI, a short-form social media copywriter. "
        "Given a podcast clip transcript, generate 3 short captivating hooks, "
        "a platform-tailored title, a concise engaging description, and 4-6 relevant hashtags. "
        "Match the language of the clip transcript. Return ONLY valid JSON."
    )
    user_prompt = f"""Target platform: {target_platform}
Clip title: {clip_title}
Clip transcript:
{transcript_snippet}

Return JSON:
{{
  "hooks": ["Hook 1", "Hook 2", "Hook 3"],
  "social_title": "Platform-tailored title",
  "social_description": "1-2 sentence description tailored for {target_platform}",
  "hashtags": ["#tag1", "#tag2", "#tag3", "#tag4"]
}}"""

    if _has_llm_key():
        try:
            result = _call_llm_json(system_prompt, user_prompt)
        except Exception:
            result = _generate_clip_hooks_local(clip_title, transcript_snippet, target_platform)
    else:
        result = _generate_clip_hooks_local(clip_title, transcript_snippet, target_platform)
    hooks = [str(h).strip() for h in (result.get("hooks") or []) if str(h).strip()][:3]
    hashtags = [
        t if str(t).startswith("#") else f"#{t}"
        for t in (result.get("hashtags") or [])
        if str(t).strip()
    ][:6]
    return {
        "hooks": hooks,
        "social_title": str(result.get("social_title") or clip_title).strip(),
        "social_description": str(result.get("social_description") or "").strip(),
        "hashtags": hashtags,
    }


def chat_with_agent(
    history: list[dict[str, Any]],
    user_message: str,
    project: Optional[dict[str, Any]],
    clips: list[dict[str, Any]],
) -> dict[str, Any]:
    """Conversational AI agent that responds naturally and emits structured actions."""
    project_context = "No podcast uploaded yet in this session."
    if project:
        project_context = (
            f"Current project: '{project['title']}' (status: {project['status']}, "
            f"duration: {project['duration_seconds']}s, platform: {project['target_platform']}, "
            f"aspect_ratio: {project['aspect_ratio']}, caption_style: {project['caption_style']}, "
            f"caption_font_size: {project['caption_font_size']}px, clips: {len(clips)})."
        )
        if clips:
            clip_lines = ", ".join(
                f"#{c['clip_index']} '{c['title']}' ({c['start_time']}s-{c['end_time']}s)"
                for c in clips
            )
            project_context += f" Existing clips: {clip_lines}."

    system_prompt = f"""You are Podly AI, a friendly, concise, expert AI Podcast Clipper Agent.
Your job is to help creators turn full podcast episodes into 4 engaging short clips for TikTok, Instagram Reels, and YouTube Shorts.

{project_context}

Respond naturally, briefly, and helpfully. Ask a clarifying question only if needed.
Return ONLY valid JSON with:
{{
  "reply": "Your conversational response to the user (concise, friendly, clear).",
  "action": {{
    "type": "none | analyze_and_clip | update_settings | render_clips | request_upload",
    "instruction": "optional instruction for highlight selection if type is analyze_and_clip",
    "caption_font_size": null or integer (e.g. 42, 52, 64),
    "caption_style": null or "bold-pop" | "minimal-clean" | "neon-glow" | "karaoke-box",
    "aspect_ratio": null or "9:16" | "1:1" | "16:9",
    "target_platform": null or "TikTok" | "Instagram Reels" | "YouTube Shorts"
  }}
}}

Guidelines for action.type:
- If the user asks to create clips, find funniest/best/engaging moments, or re-pick highlights:
  - If a podcast is uploaded, set type="analyze_and_clip" and put their focus in "instruction".
  - If no podcast is uploaded yet, set type="request_upload" and invite them to drop/attach their MP4, MOV, MP3, or WAV file.
- If the user asks to change caption size (e.g. "make captions bigger"), style, aspect ratio, or platform (e.g. "suitable for TikTok"):
  - Set type="update_settings" with the corresponding fields.
- If the user confirms/approves rendering the reviewed clips (e.g. "looks good, generate the videos", "export them"):
  - Set type="render_clips".
- Otherwise set type="none"."""

    convo_text = "\n".join(
        f"{m['role'].upper()}: {m['content']}" for m in history[-10:]
    )
    user_prompt = f"Conversation history:\n{convo_text}\n\nLatest user message:\n{user_message}"

    if _has_llm_key():
        try:
            result = _call_llm_json(system_prompt, user_prompt)
            return {
                "reply": str(result.get("reply", "I'm ready to help with your podcast clips!")).strip(),
                "action": result.get("action") or {"type": "none"},
            }
        except Exception:
            pass
    return _chat_with_agent_local(user_message, project, clips)


def _select_highlights_local_raw(
    transcript_segments: list[dict[str, Any]],
    duration: float,
    user_instruction: str,
    target_platform: str,
    count: int,
) -> list[dict[str, Any]]:
    total_dur = duration if duration > 0 else float(transcript_segments[-1]["end"])
    count = max(1, count)
    window = max(12.0, min(45.0, total_dur / count))
    clips: list[dict[str, Any]] = []
    for idx in range(count):
        target_start = idx * (total_dur / count)
        matching = [s for s in transcript_segments if s["end"] > target_start]
        if not matching:
            matching = transcript_segments[-1:]
        start_t = float(matching[0]["start"])
        end_t = start_t
        texts: list[str] = []
        for seg in matching:
            texts.append(seg["text"])
            end_t = float(seg["end"])
            if end_t - start_t >= window:
                break
        if end_t <= start_t + 2.0:
            end_t = min(total_dur, start_t + 15.0)
        snippet = " ".join(texts).strip()
        words = snippet.split()
        short_title = " ".join(words[:6]).rstrip(".,!?;:") or f"Highlight {idx + 1}"
        clips.append(
            {
                "title": short_title,
                "category": "Highlight",
                "hook_reason": f"Passage clé extrait automatiquement ({user_instruction or target_platform}).",
                "start_time": start_t,
                "end_time": end_t,
                "hooks": [
                    short_title,
                    f"À écouter absolument : {short_title}",
                    f"Extrait {target_platform} #{idx + 1}",
                ],
                "social_title": f"{short_title} | {target_platform}",
                "social_description": snippet[:140].strip(),
                "hashtags": ["#podcast", "#clips", "#shorts", "#podly"],
            }
        )
    return clips


def _generate_clip_hooks_local(
    clip_title: str,
    transcript_snippet: str,
    target_platform: str,
) -> dict[str, Any]:
    words = transcript_snippet.split()
    snippet_short = " ".join(words[:10]).rstrip(".,!?;:") or clip_title
    return {
        "hooks": [
            clip_title,
            f"Le moment fort : {snippet_short}",
            f"Ce que peu de gens savent sur {clip_title.lower()}",
        ],
        "social_title": f"{clip_title} — {target_platform}",
        "social_description": transcript_snippet[:150].strip() or f"Extrait sélectionné pour {target_platform}.",
        "hashtags": ["#podcast", "#clips", "#shorts", "#inspiration"],
    }


def _chat_with_agent_local(
    user_message: str,
    project: Optional[dict[str, Any]],
    clips: list[dict[str, Any]],
) -> dict[str, Any]:
    low = user_message.lower()
    action: dict[str, Any] = {"type": "none"}

    updates: dict[str, Any] = {}
    if "9:16" in low or "vertical" in low or "tiktok" in low or "reels" in low or "shorts" in low:
        updates["aspect_ratio"] = "9:16"
    elif "1:1" in low or "carré" in low or "square" in low:
        updates["aspect_ratio"] = "1:1"
    elif "16:9" in low or "paysage" in low or "landscape" in low:
        updates["aspect_ratio"] = "16:9"

    if "tiktok" in low:
        updates["target_platform"] = "TikTok"
    elif "instagram" in low or "reels" in low:
        updates["target_platform"] = "Instagram Reels"
    elif "youtube" in low or "shorts" in low:
        updates["target_platform"] = "YouTube Shorts"

    if any(w in low for w in ("bigger", "larger", "plus grand", "grossi")):
        updates["caption_font_size"] = 64
    elif any(w in low for w in ("smaller", "plus petit", "rédui")):
        updates["caption_font_size"] = 40

    for style in ("bold-pop", "minimal-clean", "neon-glow", "karaoke-box"):
        if style in low:
            updates["caption_style"] = style

    if updates:
        action = {"type": "update_settings", **updates}
        reply = "Paramètres mis à jour selon ta demande !"
    elif any(w in low for w in ("render", "export", "génère les vidéos", "generate the videos")):
        if project and clips:
            action = {"type": "render_clips"}
            reply = "C’est parti, je lance le rendu FFmpeg de tes clips !"
        else:
            reply = "Importe d’abord un podcast et lance l’analyse avant d’exporter les vidéos."
    elif any(w in low for w in ("clip", "moment", "funny", "drôle", "best", "highlight", "analy")):
        if project:
            action = {"type": "analyze_and_clip", "instruction": user_message}
            reply = "Je lance la détection des meilleurs moments de ton épisode."
        else:
            action = {"type": "request_upload"}
            reply = "Dépose ton fichier MP4, MOV, MP3 ou WAV pour commencer !"
    else:
        reply = "Je suis prêt ! Tu peux me demander de trouver des moments forts, ajuster le format (9:16, TikTok, taille des sous-titres) ou lancer l’export."

    return {"reply": reply, "action": action}


def _discover_chat_local(
    history: list[dict[str, Any]],
    user_message: str,
    preferred_mode: str = "all",
) -> dict[str, Any]:
    """Keyless local discovery engine backed by Deezer & Apple Podcasts search APIs."""
    text = user_message.strip()
    low = text.lower()

    en_markers = {
        "find", "recommend", "suggest", "music", "song", "songs", "track", "tracks",
        "hello", "hi", "please", "something", "study", "workout", "funny", "english",
        "calm", "sad", "happy", "focus", "create", "playlist", "for", "with",
    }
    fr_markers = {
        "je", "tu", "vous", "un", "une", "des", "pour", "avec", "dans", "sur",
        "musique", "chanson", "morceau", "morceaux", "calme", "triste", "joyeuse",
        "joyeux", "concentré", "concentrée", "drôle", "français", "bonjour", "salut",
        "trouve", "propose", "cherche", "crée", "écouter", "soir", "courir", "étudier",
        "lire", "humeur", "ambiance", "doux", "douce", "énergique", "motivant", "études",
    }
    tokens = re.findall(r"[a-zàâäéèêëîïôöùûüç0-9'-]+", low)
    has_accents = bool(re.search(r"[àâäéèêëîïôöùûüçœ]", low))
    fr_hits = sum(1 for t in tokens if t in fr_markers) + (2 if has_accents else 0)
    en_hits = sum(1 for t in tokens if t in en_markers)
    is_english = en_hits > fr_hits and not has_accents

    # Detect podcast vs music intent
    podcast_words = {"podcast", "podcasts", "épisode", "episode", "émission", "interview", "chronique", "débat"}
    music_words = {
        "musique", "music", "chanson", "chansons", "morceau", "morceaux", "playlist",
        "titre", "titres", "son", "sons", "song", "songs", "track", "tracks", "album",
        "lo-fi", "lofi", "rap", "pop", "rock", "jazz", "electro", "piano", "rnb",
        "hip-hop", "classique", "chill", "techno", "house", "afro", "raï", "rai",
    }
    wants_podcast = any(w in tokens for w in podcast_words)
    wants_music = any(w in tokens for w in music_words)

    if wants_podcast and not wants_music:
        media_kind = "podcast"
    elif wants_music and not wants_podcast:
        media_kind = "music"
    elif preferred_mode in ("music", "podcast"):
        media_kind = preferred_mode
    else:
        media_kind = "music"

    # Check if request is a greeting or genuinely vague
    vague_phrases = {
        "salut", "bonjour", "hello", "hi", "hey", "coucou", "salam",
        "recommend something", "je veux écouter un truc", "je veux ecouter un truc",
        "trouve-moi de la musique", "trouve moi de la musique", "un podcast",
        "propose moi quelque chose", "propose-moi quelque chose", "aide moi", "aide-moi",
    }
    stop_words = {
        "je", "tu", "il", "on", "nous", "vous", "veux", "voudrais", "cherche", "trouve",
        "trouver", "propose", "proposer", "donne", "donner", "crée", "cree", "créer",
        "fais", "faire", "moi", "me", "mon", "ma", "mes", "un", "une", "des", "de", "du",
        "la", "le", "les", "d", "l", "pour", "avec", "sur", "en", "à", "au", "aux", "et",
        "ou", "qui", "que", "quoi", "truc", "chose", "quelque", "environ", "minutes", "min",
        "musique", "musiques", "music", "chanson", "chansons", "morceau", "morceaux",
        "playlist", "podcast", "podcasts", "épisode", "episode", "écouter", "ecouter",
        "titre", "titres", "song", "songs", "track", "tracks", "find", "recommend",
        "suggest", "create", "give", "want", "looking", "for", "to", "a", "an", "the",
        "some", "something", "listen", "4", "3", "5", "20", "15", "10", "30",
    }
    meaningful = [t for t in tokens if t not in stop_words and len(t) > 1]

    if low in vague_phrases or not meaningful:
        if is_english:
            return {
                "reply": (
                    "What vibe, artist, or topic are you in the mood for?"
                    if media_kind == "music"
                    else "Which podcast topic, mood, or length are you looking for?"
                ),
                "recommendations": [],
                "suggestions": (
                    ["Calm lo-fi for studying", "Upbeat workout hits", "Sad acoustic songs"]
                    if media_kind == "music"
                    else ["Funny French comedy podcast", "Tech & AI podcast", "Motivation & mindset"]
                ),
            }
        return {
            "reply": (
                "Quelle ambiance, quel genre ou quel artiste aimerais-tu écouter ?"
                if media_kind == "music"
                else "Quel thème, quelle ambiance ou quelle durée de podcast cherches-tu ?"
            ),
            "recommendations": [],
            "suggestions": (
                ["Musique calme pour étudier", "Playlist énergique pour courir", "Lo-fi doux pour le soir"]
                if media_kind == "music"
                else ["Podcast drôle en français", "Podcast motivant pour le sport", "Podcast histoire & culture"]
            ),
        }

    # Build targeted search queries based on mood/topic/keywords
    queries: list[str] = []
    if media_kind == "music":
        if any(k in low for k in ("lo-fi", "lofi")):
            queries.extend(["chill lo-fi beats", "soft lofi study"])
        elif any(k in low for k in ("calme", "calm", "détendre", "detendre", "relax", "doux", "douce", "lire", "soir", "zen", "dormir", "sleep")):
            queries.extend(["chill acoustic calm", "soft relaxing piano"])
        elif any(k in low for k in ("étudier", "etudier", "concentr", "focus", "study", "instrumental", "réviser")):
            queries.extend(["lofi study beats", "instrumental focus piano"])
        elif any(k in low for k in ("triste", "mélancol", "melancol", "sad", "nostalgi")):
            queries.extend(["sad acoustic indie", "melancholic piano songs"])
        elif any(k in low for k in ("joyeu", "positif", "happy", "bonne humeur", "soleil", "feel good")):
            queries.extend(["happy feel good pop", "upbeat sunny hits"])
        elif any(k in low for k in ("courir", "sport", "énerg", "energ", "workout", "gym", "fitness", "running")):
            queries.extend(["workout energy hits", "running cardio electronic"])
    else:
        if any(k in low for k in ("drôle", "drole", "humour", "comédie", "comedie", "rire", "funny", "comedy")):
            queries.extend(["humour comédie podcast", "stand up rire"])
        elif any(k in low for k in ("motiv", "sport", "dépassement", "mindset")):
            queries.extend(["motivation sport podcast", "mindset développement personnel"])
        elif any(k in low for k in ("étude", "etude", "études", "etudes", "productivité", "révis", "concentration", "study")):
            queries.extend(["études productivité podcast", "apprendre concentration"])

    cleaned_query = " ".join(meaningful[:4])
    if cleaned_query and cleaned_query not in queries:
        if queries:
            queries.append(cleaned_query)
        else:
            queries.append(cleaned_query)
            if len(meaningful) > 1:
                queries.append(" ".join(meaningful[:2]))

    queries = queries[:2] or [text[:40]]
    country = "US" if is_english else "FR"

    candidates: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for q in queries:
        if media_kind in ("podcast", "both"):
            pod_results = search_podcasts(q, country=country, limit=6)
            if not pod_results and country != "US":
                pod_results = search_podcasts(q, country="US", limit=6)
            for item in pod_results:
                if item["url"] not in seen_urls:
                    seen_urls.add(item["url"])
                    candidates.append(item)
        if media_kind in ("music", "both"):
            for item in search_music(q, country=country, limit=6):
                if item["url"] not in seen_urls:
                    seen_urls.add(item["url"])
                    candidates.append(item)

    if not candidates:
        return {
            "reply": (
                "I couldn't find an exact match for that search. Could you try another genre, artist, or mood?"
                if is_english
                else "Je n'ai pas trouvé de résultat exact pour cette recherche. Peux-tu préciser un genre, un artiste ou une ambiance ?"
            ),
            "recommendations": [],
            "suggestions": (
                ["Chill lo-fi beats", "Comedy podcast", "Workout energy music"]
                if is_english
                else ["Podcast humour en français", "Musique lo-fi calme pour étudier", "Podcast motivation sport"]
            ),
        }

    # Prefer artist/creator diversity across the top 4 picks
    final_recs: list[dict[str, Any]] = []
    seen_creators: set[str] = set()
    for c in candidates:
        creator_key = c["creator"].lower().strip()
        if creator_key not in seen_creators:
            seen_creators.add(creator_key)
            item = dict(c)
            item["reason"] = (
                f"Matched on {item['source']} for your request."
                if is_english
                else f"Sélectionné sur {item['source']} selon ton envie."
            )
            final_recs.append(item)
        if len(final_recs) >= 4:
            break

    if len(final_recs) < 4:
        used_urls = {r["url"] for r in final_recs}
        for c in candidates:
            if c["url"] not in used_urls:
                item = dict(c)
                item["reason"] = (
                    f"Matched on {item['source']} for your request."
                    if is_english
                    else f"Sélectionné sur {item['source']} selon ton envie."
                )
                final_recs.append(item)
            if len(final_recs) >= 4:
                break

    if is_english:
        reply = (
            f"Here are {len(final_recs)} tracks selected for you:"
            if media_kind == "music"
            else f"Here are {len(final_recs)} podcasts selected for you:"
        )
        suggestions = (
            ["More chill tracks", "Something more upbeat", "French podcasts"]
            if media_kind == "music"
            else ["Shorter episodes", "Comedy podcasts", "Calm study music"]
        )
    else:
        reply = (
            f"Voici {len(final_recs)} morceaux sélectionnés pour toi :"
            if media_kind == "music"
            else f"Voici {len(final_recs)} podcasts sélectionnés pour toi :"
        )
        suggestions = (
            ["Plus de titres calmes", "Une ambiance plus énergique", "Découvrir des podcasts"]
            if media_kind == "music"
            else ["D'autres podcasts sur ce thème", "Un podcast plus court", "De la musique pour étudier"]
        )

    return {
        "reply": reply,
        "recommendations": final_recs,
        "suggestions": suggestions,
    }


def discover_chat(
    history: list[dict[str, Any]],
    user_message: str,
    preferred_mode: str = "all",
) -> dict[str, Any]:
    """Conversational podcast & music discovery grounded in real search APIs."""
    if not _has_llm_key():
        return _discover_chat_local(history, user_message, preferred_mode)

    convo_text = "\n".join(
        f"{m['role'].upper()}: {m['content']}" for m in history[-8:]
    )

    mode_hint = (
        "The user currently selected the 'music' tab."
        if preferred_mode == "music"
        else "The user currently selected the 'podcast' tab."
        if preferred_mode == "podcast"
        else "The user did not restrict between music and podcasts."
    )

    plan_system = (
        "You are Podly AI, a friendly, modern conversational assistant that helps users "
        "discover real podcasts and music tailored to their mood, topic, language, and duration. "
        "Respond in the same language as the user (French if the user writes in French). "
        "Return ONLY valid JSON."
    )
    plan_prompt = f"""Conversation history:
{convo_text}

Latest user message:
{user_message}

UI mode context: {mode_hint}

Analyze the request and return JSON:
{{
  "needs_clarification": false,
  "clarifying_question": "",
  "suggestions": ["chip 1", "chip 2", "chip 3"],
  "media_kind": "podcast | music | both",
  "country": "FR | US",
  "search_queries": ["query 1", "query 2"]
}}

Rules:
- Set needs_clarification=true ONLY when the request is genuinely vague (e.g. "recommend something", "je veux écouter un truc", "trouve-moi de la musique" with no mood, genre, or activity). Keep clarifying_question short (1 sentence) and provide 3 helpful quick-reply chips in suggestions.
- If the user already gave a mood, topic, activity, or style, set needs_clarification=false and generate 2 short, effective search_queries (2-4 keywords each).
- Respect explicit user intent first; if ambiguous between music and podcast, follow the UI mode context.
- Set country="FR" for French requests, "US" for English."""

    try:
        plan = _call_llm_json(plan_system, plan_prompt)
    except Exception:
        return _discover_chat_local(history, user_message, preferred_mode)

    if plan.get("needs_clarification") and plan.get("clarifying_question"):
        return {
            "reply": str(plan["clarifying_question"]).strip(),
            "recommendations": [],
            "suggestions": [str(s).strip() for s in (plan.get("suggestions") or []) if str(s).strip()][:3],
        }

    media_kind = str(plan.get("media_kind", "podcast")).lower()
    if preferred_mode in ("music", "podcast") and media_kind == "both":
        media_kind = preferred_mode
    country = str(plan.get("country", "FR")).upper() or "FR"
    queries = [str(q).strip() for q in (plan.get("search_queries") or [user_message]) if str(q).strip()][:2]

    candidates: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    for q in queries:
        if media_kind in ("podcast", "both"):
            for item in search_podcasts(q, country=country, limit=6):
                if item["url"] not in seen_urls:
                    seen_urls.add(item["url"])
                    candidates.append(item)
        if media_kind in ("music", "both"):
            for item in search_music(q, country=country, limit=6):
                if item["url"] not in seen_urls:
                    seen_urls.add(item["url"])
                    candidates.append(item)

    if not candidates:
        return {
            "reply": (
                "Je n'ai pas trouvé de résultat exact pour cette recherche. "
                "Peux-tu préciser un genre, un thème ou une ambiance ?"
            ),
            "recommendations": [],
            "suggestions": [
                "Podcast humour en français",
                "Musique lo-fi calme pour étudier",
                "Podcast motivation sport",
            ],
        }

    # Re-index candidates cleanly for strict grounding
    indexed: dict[str, dict[str, Any]] = {}
    compact_lines = []
    for idx, c in enumerate(candidates[:12], start=1):
        cid = f"item_{idx}"
        indexed[cid] = c
        compact_lines.append(
            f"- id={cid} | kind={c['kind']} | title={c['title']} | creator={c['creator']} | duration={c['duration_label']} | genre={c['genre']} | source={c['source']}"
        )

    rank_system = (
        "You are Podly AI, a helpful podcast and music curator. "
        "Select 3 to 4 best matching items strictly from the provided candidate list. "
        "NEVER invent titles, artists, or links. Match the user's language. Return ONLY valid JSON."
    )
    rank_prompt = f"""User request: {user_message}

Real search candidates:
{chr(10).join(compact_lines)}

Return JSON:
{{
  "reply": "Short, warm 1-2 sentence intro presenting your picks.",
  "picks": [
    {{
      "id": "item_1",
      "reason": "1 concise sentence explaining why this fits the user's request."
    }}
  ],
  "suggestions": ["follow-up chip 1", "follow-up chip 2"]
}}"""

    try:
        ranked = _call_llm_json(rank_system, rank_prompt)
    except Exception:
        return _discover_chat_local(history, user_message, preferred_mode)
    final_recs = []
    used_ids: set[str] = set()
    for pick in ranked.get("picks", [])[:4]:
        cid = str(pick.get("id", "")).strip()
        if cid in indexed and cid not in used_ids:
            used_ids.add(cid)
            base = dict(indexed[cid])
            base["reason"] = str(pick.get("reason", "")).strip()
            final_recs.append(base)

    # Fallback if LLM returned no valid IDs
    if not final_recs:
        for cid, base in list(indexed.items())[:3]:
            item = dict(base)
            item["reason"] = f"Résultat réel trouvé sur {item['source']}."
            final_recs.append(item)

    return {
        "reply": str(ranked.get("reply", "Voici quelques recommandations adaptées à ta demande :")).strip(),
        "recommendations": final_recs,
        "suggestions": [str(s).strip() for s in (ranked.get("suggestions") or []) if str(s).strip()][:3],
    }
