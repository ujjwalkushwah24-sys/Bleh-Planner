"""Seed a demo user with 30 days of realistic history so Planner,
Dashboard and ML insights have something to show immediately.

    python seed_demo.py
"""
import random
import sys
from datetime import date, time, timedelta

from app.db import Base, engine, SessionLocal
from app.models import User, Task, Goal, Category, Status
from app.security import hash_password

random.seed(7)
Base.metadata.create_all(bind=engine)
db = SessionLocal()

DEMO_PASSWORD = "demo1234"
user = db.query(User).filter_by(email="demo@example.com").first()
if not user:
    user = User(name="Demo User", email="demo@example.com",
                hashed_password=hash_password(DEMO_PASSWORD))
    db.add(user)
    db.commit()
    db.refresh(user)
    print(f"created demo user id={user.id}")
elif not user.hashed_password:  # pre-auth demo rows had no password; now login is required
    user.hashed_password = hash_password(DEMO_PASSWORD)
    db.commit()
    print(f"set demo password on existing user id={user.id}")

# goals + long-term memory the chat will use for context
for g in ["Gain weight", "Learn Python deeply", "Improve Data Structures"]:
    if not db.query(Goal).filter_by(user_id=user.id, title=g).first():
        db.add(Goal(user_id=user.id, title=g, description="Demo goal"))
db.commit()

PLAN = [
    ("Python study", Category.study, time(18, 0), time(19, 30), 0.82),
    ("Chest workout", Category.workout, time(6, 0), time(7, 0), 0.65),
    ("DSA practice", Category.study, time(20, 0), time(20, 45), 0.45),   # evening slump
    ("Read notes", Category.study, time(7, 30), time(8, 0), 0.78),
]
today = date.today()
if db.query(Task).filter_by(user_id=user.id).first() is None:
    created = 0
    for i in range(30):
        d = today - timedelta(days=i)
        for title, cat, st, en, p in PLAN:
            done = random.random() < p
            status = Status.completed if done else (Status.partial if random.random() < 0.2 else Status.skipped)
            mins = (en.hour * 60 + en.minute - st.hour * 60 - st.minute) if status == Status.completed else 0
            db.add(Task(user_id=user.id, title=title, date=d, start_time=st, end_time=en,
                        category=cat, status=status, actual_minutes=mins,
                        description=f"{title} session on {d.isoformat()}"))
            created += 1
    # today stays pending so the app feels alive
    db.commit()
    print(f"seeded {created} tasks over the last 30 days")
else:
    print("demo data already present")

db.close()
print("Done. Login: demo@example.com / demo1234")
