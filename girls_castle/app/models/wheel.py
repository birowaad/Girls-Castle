"""The question wheel (app/wheel/service.py has the rules): topics with graded questions, the schedule the team sets, and
the questions that came up in each room."""
from ..extensions import db
from .base import TimestampMixin, BilingualMixin, utcnow


class QuestionTopic(TimestampMixin, BilingualMixin, db.Model):
    __tablename__ = "question_topics"
    id = db.Column(db.Integer, primary_key=True)
    slug = db.Column(db.String(40), unique=True)        # a ready topic (app/wheel/bank.py); NULL = made by the team
    name_ar = db.Column(db.String(120), nullable=False)
    name_en = db.Column(db.String(120), nullable=False)
    questions = db.relationship("WheelQuestion", back_populates="topic", cascade="all, delete-orphan", order_by="WheelQuestion.id")
    slots = db.relationship("TopicSlot", back_populates="topic", cascade="all, delete-orphan")

    def count(self, level):
        return sum(q.level == level for q in self.questions)


class WheelQuestion(TimestampMixin, db.Model):
    __tablename__ = "wheel_questions"
    id = db.Column(db.Integer, primary_key=True)
    topic_id = db.Column(db.Integer, db.ForeignKey("question_topics.id", name="fk_wheel_questions_topic", ondelete="CASCADE"),
                         nullable=False, index=True)
    kind = db.Column(db.String(12), nullable=False)     # the part of the wheel: bank.KINDS
    level = db.Column(db.String(8), nullable=False)     # easy | medium | hard
    text_en = db.Column(db.String(300), nullable=False)
    text_ar = db.Column(db.String(300), nullable=False, default="")
    topic = db.relationship("QuestionTopic", back_populates="questions")


class TopicSlot(TimestampMixin, db.Model):
    """From this day (Sudan date) the topic is the castle's topic, until the next slot starts."""
    __tablename__ = "topic_slots"
    id = db.Column(db.Integer, primary_key=True)
    starts_on = db.Column(db.Date, nullable=False, unique=True)
    topic_id = db.Column(db.Integer, db.ForeignKey("question_topics.id", name="fk_topic_slots_topic", ondelete="CASCADE"), nullable=False)
    topic = db.relationship("QuestionTopic", back_populates="slots")


class RoomSpin(db.Model):
    """One turn of the wheel in a room: the same question for everyone in it."""
    __tablename__ = "room_spins"
    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey("practice_rooms.id", name="fk_room_spins_room", ondelete="CASCADE"),
                        nullable=False, index=True)
    question_id = db.Column(db.Integer, db.ForeignKey("wheel_questions.id", name="fk_room_spins_question", ondelete="CASCADE"),
                            nullable=False)
    # whose turn it is to answer; a question she changed for another one does not count as her turn
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_room_spins_user", ondelete="CASCADE"), index=True)
    swapped = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    question = db.relationship("WheelQuestion")
    user = db.relationship("User")
