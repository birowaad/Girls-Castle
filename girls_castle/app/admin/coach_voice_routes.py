"""Admin: who hears the coach's server voice (app/coach/voice.py), which voice, and what answers the members."""
from flask import abort, flash, jsonify, redirect, render_template, request, url_for

from ..coach import engine, voice
from ..decorators import role_required
from ..extensions import db
from ..forms import ConfirmForm
from ..i18n import translate as t
from ..models import SUPER_ADMIN, ADMIN
from .routes import bp, _confirm


@bp.route("/coach-voice", methods=["GET", "POST"])
@role_required(SUPER_ADMIN, ADMIN)
def coach_voice():
    if request.method == "POST":
        _confirm()
        voice.save(request.form.get("mode"), request.form.get("voice"))
        db.session.commit()
        flash(t("flash.saved"), "success")
        return redirect(url_for("admin.coach_voice"))
    return render_template("admin/coach_voice.html", modes=voice.MODES, mode=voice.mode(), voices=voice.VOICES,
                           voice=voice.voice_name(), up=voice.healthy(), confirm=ConfirmForm(),
                           models=[m for _, m in engine.providers()])


@bp.route("/coach-voice/sample/<name>.mp3")
@role_required(SUPER_ADMIN, ADMIN)
def coach_voice_sample(name):
    if name not in voice.VOICES:
        abort(404)
    try:
        return voice.sound(voice.speak(voice.SAMPLE, name))
    except voice.VoiceError:
        return jsonify({"error": "voice"}), 503
