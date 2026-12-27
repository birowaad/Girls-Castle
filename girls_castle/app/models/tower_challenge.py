"""A monthly speaking challenge between students, such as «تحدي برج يناير» (app/tower_challenge.py has the rules).

One TowerChallenge = one card the team adds to members. Inside it there are two level tracks (TRACKS); each member
sits in one track (TowerSeat) and sees only the topic cards of that track (TowerCard).
"""
from ..extensions import db
from .base import TimestampMixin, BilingualMixin

TRACKS = ["A2-B1", "B1-B2"]
CARD_KINDS = ["day", "week"]


class TowerChallenge(TimestampMixin, BilingualMixin, db.Model):
    __tablename__ = "tower_challenges"
    id = db.Column(db.Integer, primary_key=True)
    title_ar = db.Column(db.String(120), nullable=False)
    title_en = db.Column(db.String(120), nullable=False)
    starts_on = db.Column(db.Date, nullable=False)
    weeks = db.Column(db.Integer, nullable=False, default=3)
    weekdays = db.Column(db.String(20), nullable=False, default="2,3,6")      # Monday = 0; the default is Sun, Wed, Thu
    local_time = db.Column(db.String(5), nullable=False, default="20:00")     # Sudan time
    duration_minutes = db.Column(db.Integer, nullable=False, default=25)
    capacity = db.Column(db.Integer, nullable=False, default=12)              # seats in each track
    min_per_week = db.Column(db.Integer, nullable=False, default=2)           # sessions a week that keep her seat
    is_published = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_tower_challenges_creator", ondelete="SET NULL"))
    cards = db.relationship("TowerCard", back_populates="challenge", cascade="all, delete-orphan", order_by="TowerCard.id")
    seats = db.relationship("TowerSeat", back_populates="challenge", cascade="all, delete-orphan", order_by="TowerSeat.id")

    def weekday_list(self):
        return sorted({int(d) for d in (self.weekdays or "").split(",") if d.strip().isdigit()})

    def seats_in(self, track):
        return [s for s in self.seats if s.track == track]


class TowerCard(TimestampMixin, BilingualMixin, db.Model):
    """A topic card. kind "day" = the card of one session: `number` is the session's place in the challenge (1, 2, 3...),
    and its date follows from the challenge's days. kind "week" = an extra card the team adds: `number` is the week, and
    track NULL shows it to both levels."""
    __tablename__ = "tower_cards"
    id = db.Column(db.Integer, primary_key=True)
    challenge_id = db.Column(db.Integer, db.ForeignKey("tower_challenges.id", name="fk_tower_cards_challenge", ondelete="CASCADE"),
                             nullable=False, index=True)
    kind = db.Column(db.String(8), nullable=False, default="day")
    track = db.Column(db.String(8))
    number = db.Column(db.Integer, nullable=False)
    title_ar = db.Column(db.String(160), nullable=False, default="")
    title_en = db.Column(db.String(160), nullable=False, default="")
    questions = db.Column(db.Text)      # one question per line, in English
    words = db.Column(db.Text)          # one per line: "phrase = المعنى"
    practice_ar = db.Column(db.Text)    # what to do in the room, and at home before it
    practice_en = db.Column(db.Text)
    starts_at = db.Column(db.DateTime)  # UTC; only when the team moved this one session to another time
    challenge = db.relationship("TowerChallenge", back_populates="cards")
    event = db.relationship("Event", back_populates="tower_card", uselist=False)

    def question_list(self):
        return [q.strip() for q in (self.questions or "").splitlines() if q.strip()]

    def word_list(self):
        """[(phrase, meaning)]; the meaning is empty when the line has no "="."""
        out = []
        for line in (self.words or "").splitlines():
            en, _, ar = line.partition("=")
            if en.strip():
                out.append((en.strip(), ar.strip()))
        return out

    @property
    def is_blank(self):
        return not (self.title_ar or self.title_en) or not self.question_list()


class TowerSeat(TimestampMixin, db.Model):
    """A member the team added to the challenge, in one track."""
    __tablename__ = "tower_seats"
    __table_args__ = (db.UniqueConstraint("challenge_id", "user_id", name="uq_tower_seat"),)
    id = db.Column(db.Integer, primary_key=True)
    challenge_id = db.Column(db.Integer, db.ForeignKey("tower_challenges.id", name="fk_tower_seats_challenge", ondelete="CASCADE"),
                             nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_tower_seats_user", ondelete="CASCADE"),
                        nullable=False, index=True)
    track = db.Column(db.String(8), nullable=False)
    told = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())   # she was told about it
    challenge = db.relationship("TowerChallenge", back_populates="seats")
    user = db.relationship("User")
