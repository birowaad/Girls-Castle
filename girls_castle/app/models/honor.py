from .base import db, utcnow


class Celebration(db.Model):
    """One moment on the wall of honour: a member earned a celebrated badge, kept her weekly goal for N weeks in a row,
    moved up to a higher title, or (later) won something inside a course.

    scope/program_id: "platform" for the whole castle, "course" with program_id for a course's own wall
    (e.g. kind="presentation" for the best presentation). Members who turn off "show me on the wall of honour"
    are hidden when the wall is read, so the choice also covers older moments."""
    __tablename__ = "celebrations"
    __table_args__ = (db.UniqueConstraint("user_id", "kind", "code", "program_id", name="uq_celebration"),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_celebrations_user", ondelete="CASCADE"),
                        nullable=False, index=True)
    kind = db.Column(db.String(20), nullable=False)        # badge | streak | rank | presentation | course_streak ...
    code = db.Column(db.String(40), nullable=False)        # badge code, weeks in a row, title code ...
    scope = db.Column(db.String(10), nullable=False, default="platform", server_default="platform")
    program_id = db.Column(db.Integer, db.ForeignKey("programs.id", name="fk_celebrations_program", ondelete="CASCADE"),
                           index=True)
    note = db.Column(db.String(200))                       # optional words from a trainer (course awards)
    is_hidden = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    user = db.relationship("User", lazy="joined")
    cheers = db.relationship("CelebrationCheer", cascade="all, delete-orphan", lazy="selectin")


class CelebrationCheer(db.Model):
    """A fellow member's congratulations (👏) on a celebration. One per member."""
    __tablename__ = "celebration_cheers"
    __table_args__ = (db.UniqueConstraint("celebration_id", "user_id", name="uq_celebration_cheer"),)
    id = db.Column(db.Integer, primary_key=True)
    celebration_id = db.Column(db.Integer, db.ForeignKey("celebrations.id", name="fk_cheers_celebration", ondelete="CASCADE"),
                               nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_cheers_user", ondelete="CASCADE"), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)


class HonorClap(db.Model):
    """A 👏 for a member in the groups of the wall of honour (app/honor_groups.py). Once a day for each member."""
    __tablename__ = "honor_claps"
    __table_args__ = (db.UniqueConstraint("sender_id", "receiver_id", "day", name="uq_honor_clap"),)
    id = db.Column(db.Integer, primary_key=True)
    sender_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_honor_claps_sender", ondelete="CASCADE"), nullable=False)
    receiver_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_honor_claps_receiver", ondelete="CASCADE"),
                            nullable=False, index=True)
    day = db.Column(db.Date, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
